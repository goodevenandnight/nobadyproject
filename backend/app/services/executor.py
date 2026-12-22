"""执行器接口：所有工具都在一次性容器里跑（default），local 仅供开发与测试。

安全边界（与 docs/architecture-v1.0.md D5 对齐）：
- --rm / --read-only / --network none / --cap-drop ALL / no-new-privileges
- 非 root（使用 worker 自身 uid）、cpus/memory/pids 限额、wall-clock 超时
- 只挂载 job 目录：输入 ro、输出 rw
"""

import asyncio
import logging
import os
import signal
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.config import get_settings
from app.services.manifest import ManifestError, ToolManifest, render_command

logger = logging.getLogger(__name__)

CONTAINER_INPUT_ROOT = "/work/in"
CONTAINER_OUTPUT_DIR = "/work/out"
LOG_TAIL_CHARS = 8000

CancelCheck = Callable[[], Awaitable[bool]]


class ToolExecutionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class ExecutionResult:
    exit_code: int
    stdout: str
    stderr: str
    duration_seconds: float
    timed_out: bool = False
    canceled: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.canceled

    def logs(self) -> tuple[str, str]:
        return _tail(self.stdout), _tail(self.stderr)


@dataclass
class ExecutionRequest:
    manifest: ToolManifest
    params: dict[str, object]
    job_dir: Path
    input_path: Path
    timeout_seconds: int
    cancel_check: CancelCheck


class Executor(Protocol):
    async def run(self, request: ExecutionRequest) -> ExecutionResult: ...


def _tail(text: str, limit: int = LOG_TAIL_CHARS) -> str:
    return text if len(text) <= limit else "…" + text[-limit:]


async def _terminate(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        with suppress(ProcessLookupError):
            proc.kill()


async def _supervise(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout_seconds: int,
    cancel_check: CancelCheck,
    on_canceled: Callable[[], Awaitable[None]] | None = None,
) -> ExecutionResult:
    """启动子进程并做 wall-clock 超时 / 取消监视，避免管道写满导致死锁。"""
    started = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    assert proc.stdout is not None and proc.stderr is not None
    out_task = asyncio.create_task(proc.stdout.read())
    err_task = asyncio.create_task(proc.stderr.read())
    wait_task = asyncio.create_task(proc.wait())

    timed_out = False
    canceled = False
    deadline = started + timeout_seconds
    try:
        while True:
            try:
                await asyncio.wait_for(asyncio.shield(wait_task), timeout=0.25)
                break
            except TimeoutError:
                if await cancel_check():
                    canceled = True
                elif time.monotonic() >= deadline:
                    timed_out = True
                if not (canceled or timed_out):
                    continue
                if on_canceled is not None:
                    await on_canceled()
                await _terminate(proc)
                await wait_task
                break
    finally:
        if proc.returncode is None:
            await _terminate(proc)
            await wait_task

    stdout = (await out_task).decode("utf-8", errors="replace")
    stderr = (await err_task).decode("utf-8", errors="replace")
    return ExecutionResult(
        exit_code=proc.returncode if proc.returncode is not None else -1,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=round(time.monotonic() - started, 3),
        timed_out=timed_out,
        canceled=canceled,
    )


def _docker_memory(value: str) -> str:
    normalized = value.strip().lower().replace("ib", "i")
    if normalized.endswith("mi"):
        return normalized[:-2] + "m"
    if normalized.endswith("gi"):
        return normalized[:-2] + "g"
    if normalized.endswith("ki"):
        return normalized[:-2] + "k"
    return value.strip().lower()


class DockerExecutor:
    def __init__(self, docker_bin: str) -> None:
        self._docker = docker_bin

    def build_command(self, request: ExecutionRequest) -> list[str]:
        manifest = request.manifest
        if manifest.network != "none":
            # 白名单出口 runner 在 P4 落地；P0 对未实现策略 fail-closed
            raise ToolExecutionError(
                "network_policy_unsupported",
                f"工具 {manifest.name} 声明了 network={manifest.network}，P0 仅支持 network=none",
            )
        command = render_command(manifest.entrypoint, params=request.params)
        input_mount = f"{request.input_path}:{CONTAINER_INPUT_ROOT}/{manifest.inputs[0].name}:ro"
        output_mount = f"{request.job_dir / 'out'}:{CONTAINER_OUTPUT_DIR}:rw"
        memory = _docker_memory(manifest.resources.memory)
        return [
            self._docker,
            "run",
            "--rm",
            "--cidfile",
            str(request.job_dir / "container.cid"),
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--cpus",
            str(manifest.resources.cpu),
            "--memory",
            memory,
            "--memory-swap",
            memory,
            "--pids-limit",
            str(manifest.resources.pids),
            "--volume",
            input_mount,
            "--volume",
            output_mount,
            "--workdir",
            "/work",
            "-e",
            "HOME=/tmp",
            manifest.image,
            *command,
        ]

    async def run(self, request: ExecutionRequest) -> ExecutionResult:
        settings = get_settings()
        cmd = self.build_command(request)
        logger.info("docker 执行: %s", " ".join(cmd))

        async def _kill_container() -> None:
            cid_file = request.job_dir / "container.cid"
            try:
                cid = cid_file.read_text("utf-8").strip()
            except OSError:
                return
            if not cid:
                return
            try:
                killer = await asyncio.create_subprocess_exec(
                    self._docker,
                    "kill",
                    cid,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await killer.wait()
            except OSError as exc:
                logger.warning("kill 容器失败: %s", exc)

        try:
            return await _supervise(
                cmd,
                cwd=request.job_dir,
                env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(request.job_dir)},
                timeout_seconds=request.timeout_seconds,
                cancel_check=request.cancel_check,
                on_canceled=_kill_container,
            )
        except FileNotFoundError as exc:
            raise ToolExecutionError(
                "executor_unavailable",
                f"未找到 docker 可执行文件（{settings.docker_bin}）：{exc}",
            ) from exc


class LocalExecutor:
    """仅限可信输入的本机开发/测试执行，不做容器隔离。"""

    async def run(self, request: ExecutionRequest) -> ExecutionResult:
        manifest = request.manifest
        if not manifest.dev.entrypoint:
            raise ToolExecutionError(
                "local_executor_unsupported",
                f"工具 {manifest.name} 未提供 dev.entrypoint，无法用 local 执行器运行",
            )
        extra = {
            "in_dir": str(request.job_dir / "in"),
            "input_path": str(request.input_path),
            "filename": request.input_path.name,
            "out_dir": str(request.job_dir / "out"),
            "runners_dir": str(get_settings().runners_dir),
        }
        try:
            cmd = render_command(manifest.dev.entrypoint, params=request.params, extra=extra)
        except ManifestError as exc:
            raise ToolExecutionError("manifest_invalid", str(exc)) from exc
        logger.warning("local 执行器启动（无容器隔离）: %s", " ".join(cmd))
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(request.job_dir),
            "LANG": "C.UTF-8",
        }
        return await _supervise(
            cmd,
            cwd=request.job_dir,
            env=env,
            timeout_seconds=request.timeout_seconds,
            cancel_check=request.cancel_check,
        )


def get_executor() -> Executor:
    settings = get_settings()
    if settings.executor == "local":
        return LocalExecutor()
    return DockerExecutor(settings.docker_bin)
