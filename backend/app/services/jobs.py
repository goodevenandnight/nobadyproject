"""任务领域服务：创建、查询、取消、执行（worker 侧编排）。"""

import asyncio
import hashlib
import logging
import mimetypes
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.errors import ConflictError, NotFoundError, PayloadTooLargeError
from app.models import (
    Blob,
    EventLevel,
    ExtTool,
    Job,
    JobArtifact,
    JobEvent,
    JobInput,
    JobStatus,
)
from app.services import audit
from app.services.events import EventBus
from app.services.executor import (
    ExecutionRequest,
    Executor,
    ToolExecutionError,
    get_executor,
)
from app.services.manifest import ToolManifest
from app.services.storage import StorageProvider

logger = logging.getLogger(__name__)

MAX_ERROR_MESSAGE = 2000


def utcnow() -> datetime:
    return datetime.now(UTC)


async def get_manifest(session: AsyncSession, name: str) -> ToolManifest:
    row = (await session.execute(select(ExtTool).where(ExtTool.name == name))).scalar_one_or_none()
    if row is None or not row.enabled:
        raise NotFoundError("tool_not_found", f"工具不存在或未启用: {name}")
    return ToolManifest.model_validate(row.manifest)


async def get_or_create_blob(
    session: AsyncSession,
    storage: StorageProvider,
    data: bytes,
    *,
    key_hint: str,
    mime: str,
) -> Blob:
    """内容寻址：相同 sha256 只落一份对象与一行 blob。"""
    sha = hashlib.sha256(data).hexdigest()
    existing = (await session.execute(select(Blob).where(Blob.sha256 == sha))).scalar_one_or_none()
    if existing is not None:
        return existing
    await storage.put(key_hint, data, mime)
    blob = Blob(sha256=sha, size=len(data), mime=mime, storage_key=key_hint)
    session.add(blob)
    await session.flush()
    return blob


async def create_job(
    session: AsyncSession,
    *,
    manifest: ToolManifest,
    params: dict[str, Any],
    filename: str,
    content: bytes,
    content_type: str,
    actor: str,
    storage: StorageProvider,
    bus: EventBus,
    max_upload_bytes: int,
) -> Job:
    limit = manifest.max_input_bytes(max_upload_bytes)
    if len(content) > limit:
        raise PayloadTooLargeError(
            f"文件超过该工具上限（{limit} 字节）", details={"size": len(content), "limit": limit}
        )

    safe_name = Path(filename).name[:255] or "upload.bin"
    mime = content_type or mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
    sha = hashlib.sha256(content).hexdigest()
    blob = await get_or_create_blob(session, storage, content, key_hint=f"inputs/{sha}", mime=mime)

    job = Job(
        tool_name=manifest.name,
        module="tool" if manifest.category == "toolbox" else "ext",
        params=params,
        status=JobStatus.QUEUED,
    )
    session.add(job)
    await session.flush()
    session.add(
        JobInput(job_id=job.id, blob_id=blob.id, role=manifest.inputs[0].name, filename=safe_name)
    )
    session.add(
        JobEvent(
            job_id=job.id,
            level=EventLevel.INFO,
            message="任务已入队，等待 worker 领取",
            data={"tool": manifest.name, "filename": safe_name, "size": len(content)},
        )
    )
    audit.record(
        session,
        actor=actor,
        action="job.created",
        target_type="job",
        target_id=str(job.id),
        detail={"tool": manifest.name, "size": len(content)},
    )
    await session.commit()
    await bus.publish(job.id)
    return job


async def list_jobs(
    session: AsyncSession,
    *,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[Job], int]:
    filters = []
    if status:
        filters.append(Job.status == status)
    stmt = select(Job).order_by(Job.created_at.desc()).limit(limit).offset(offset)
    count_stmt = select(func.count()).select_from(Job)
    if filters:
        stmt = stmt.where(*filters)
        count_stmt = count_stmt.where(*filters)
    jobs = list((await session.execute(stmt)).scalars().all())
    total = (await session.execute(count_stmt)).scalar_one()
    return jobs, int(total)


async def get_job(session: AsyncSession, job_id: uuid.UUID) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError("job_not_found", f"任务不存在: {job_id}")
    return job


async def job_inputs(session: AsyncSession, job_id: uuid.UUID) -> list[tuple[JobInput, Blob]]:
    rows = await session.execute(
        select(JobInput, Blob)
        .join(Blob, JobInput.blob_id == Blob.id)
        .where(JobInput.job_id == job_id)
        .order_by(JobInput.role)
    )
    return [(row[0], row[1]) for row in rows.all()]


async def job_artifacts(session: AsyncSession, job_id: uuid.UUID) -> list[tuple[JobArtifact, Blob]]:
    rows = await session.execute(
        select(JobArtifact, Blob)
        .join(Blob, JobArtifact.blob_id == Blob.id)
        .where(JobArtifact.job_id == job_id)
        .order_by(JobArtifact.name)
    )
    return [(row[0], row[1]) for row in rows.all()]


async def cancel_job(session: AsyncSession, job_id: uuid.UUID, actor: str, bus: EventBus) -> Job:
    job = await get_job(session, job_id)
    if job.status in JobStatus.terminal():
        raise ConflictError("job_not_cancelable", f"任务已结束（{job.status}），无法取消")
    if job.status == JobStatus.QUEUED:
        job.status = JobStatus.CANCELED
        job.finished_at = utcnow()
        message = "任务已被用户取消（尚未开始执行）"
    else:
        job.cancel_requested = True
        message = "已请求取消，worker 将终止容器"
    session.add(JobEvent(job_id=job.id, level=EventLevel.WARNING, message=message))
    audit.record(
        session, actor=actor, action="job.canceled", target_type="job", target_id=str(job.id)
    )
    await session.commit()
    await bus.publish(job.id)
    return job


async def claim_next_job(session: AsyncSession, worker_id: str) -> Job | None:
    stmt = select(Job).where(Job.status == JobStatus.QUEUED).order_by(Job.created_at).limit(1)
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    job = (await session.execute(stmt)).scalar_one_or_none()
    if job is None:
        return None
    job.status = JobStatus.RUNNING
    job.started_at = utcnow()
    job.worker_id = worker_id
    session.add(
        JobEvent(job_id=job.id, level=EventLevel.INFO, message=f"worker[{worker_id}] 已领取任务")
    )
    await session.commit()
    return job


@dataclass
class _ExecutionContext:
    manifest: ToolManifest
    params: dict[str, Any]
    input_key: str
    input_role: str
    filename: str


async def _load_context(session: AsyncSession, job: Job) -> _ExecutionContext:
    tool = (
        await session.execute(select(ExtTool).where(ExtTool.name == job.tool_name))
    ).scalar_one_or_none()
    if tool is None or not tool.enabled:
        raise ToolExecutionError("tool_missing", f"工具 {job.tool_name} 不存在或已停用")
    manifest = ToolManifest.model_validate(tool.manifest)

    rows = await job_inputs(session, job.id)
    if not rows:
        raise ToolExecutionError("input_missing", "任务缺少输入文件")
    job_input, blob = rows[0]
    return _ExecutionContext(
        manifest=manifest,
        params=job.params,
        input_key=blob.storage_key,
        input_role=job_input.role,
        filename=job_input.filename,
    )


def _append_event(
    session: AsyncSession,
    job_id: uuid.UUID,
    level: EventLevel,
    message: str,
    data: dict[str, Any] | None = None,
) -> None:
    session.add(JobEvent(job_id=job_id, level=level, message=message, data=data))


async def _finalize_failure(
    session: AsyncSession,
    job: Job,
    *,
    status: str,
    code: str,
    message: str,
    bus: EventBus,
) -> None:
    job.status = status
    job.error_code = code
    job.error_message = message[:MAX_ERROR_MESSAGE]
    job.finished_at = utcnow()
    _append_event(session, job.id, EventLevel.ERROR, f"任务失败：{message}", {"code": code})
    audit.record(
        session,
        actor="system:worker",
        action="job.failed",
        target_type="job",
        target_id=str(job.id),
        detail={"code": code},
    )
    await session.commit()
    await bus.publish(job.id)


def _prepare_dirs(job_dir: Path, input_name: str, role: str) -> Path:
    (job_dir / "in" / role).mkdir(parents=True, exist_ok=True)
    (job_dir / "out").mkdir(parents=True, exist_ok=True)
    return job_dir / "in" / role / input_name


async def _collect_artifacts(
    session: AsyncSession,
    storage: StorageProvider,
    job_id: uuid.UUID,
    output_dir: Path,
) -> list[JobArtifact]:
    settings = get_settings()
    out_root = output_dir.resolve()
    created: list[JobArtifact] = []
    total_bytes = 0

    for path in sorted(output_dir.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        resolved = path.resolve()
        if out_root not in resolved.parents:
            logger.warning("跳过越界产物路径: %s", resolved)
            continue
        size = path.stat().st_size
        total_bytes += size
        if len(created) >= settings.max_artifact_count or total_bytes > settings.max_artifact_bytes:
            raise ToolExecutionError("artifact_limit", "产物超过数量或体积上限，任务产物未入库")
        rel = str(path.relative_to(output_dir))
        data = await asyncio.to_thread(path.read_bytes)
        mime = mimetypes.guess_type(rel)[0] or "application/octet-stream"
        blob = await get_or_create_blob(
            session, storage, data, key_hint=f"artifacts/{job_id}/{rel}", mime=mime
        )
        artifact = JobArtifact(job_id=job_id, blob_id=blob.id, name=rel, kind="file")
        session.add(artifact)
        created.append(artifact)

    await session.flush()
    return created


async def execute_job(
    job_id: uuid.UUID,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageProvider,
    bus: EventBus,
    executor: Executor | None = None,
) -> None:
    """完整的单任务执行流程；任何异常都必须落成任务终态，不能卡在 running。"""
    settings = get_settings()
    executor = executor or get_executor()
    job_dir = settings.job_root / str(job_id)

    async with session_factory() as session:
        job = await session.get(Job, job_id)
        if job is None:
            return
        try:
            context = await _load_context(session, job)
        except ToolExecutionError as exc:
            await _finalize_failure(
                session, job, status=JobStatus.FAILED, code=exc.code, message=str(exc), bus=bus
            )
            return

        input_path = _prepare_dirs(job_dir, context.filename, context.input_role)
        _append_event(
            session,
            job.id,
            EventLevel.INFO,
            f"开始执行工具 {context.manifest.name}（镜像 {context.manifest.image}）",
            {"timeout": context.manifest.resources.timeout},
        )
        await session.commit()
        await bus.publish(job.id)

    try:
        input_data = await storage.get(context.input_key)
        await asyncio.to_thread(input_path.write_bytes, input_data)
    except OSError as exc:
        async with session_factory() as session:
            job = await session.get(Job, job_id)
            if job is not None:
                await _finalize_failure(
                    session,
                    job,
                    status=JobStatus.FAILED,
                    code="storage_error",
                    message=str(exc),
                    bus=bus,
                )
        await _cleanup(job_dir)
        return

    async def _cancel_check() -> bool:
        async with session_factory() as check_session:
            flag = await check_session.scalar(select(Job.cancel_requested).where(Job.id == job_id))
        return bool(flag)

    try:
        result = await executor.run(
            ExecutionRequest(
                manifest=context.manifest,
                params=context.params,
                job_dir=job_dir,
                input_path=input_path,
                timeout_seconds=context.manifest.resources.timeout,
                cancel_check=_cancel_check,
            )
        )
    except ToolExecutionError as exc:
        async with session_factory() as session:
            job = await session.get(Job, job_id)
            if job is not None:
                await _finalize_failure(
                    session, job, status=JobStatus.FAILED, code=exc.code, message=str(exc), bus=bus
                )
        await _cleanup(job_dir)
        return
    except Exception as exc:  # 兜底：执行器自身异常也不能让任务悬空
        logger.exception("执行任务 %s 时发生未预期异常", job_id)
        async with session_factory() as session:
            job = await session.get(Job, job_id)
            if job is not None:
                await _finalize_failure(
                    session,
                    job,
                    status=JobStatus.FAILED,
                    code="executor_error",
                    message=str(exc) or "执行器异常",
                    bus=bus,
                )
        await _cleanup(job_dir)
        return

    stdout_tail, stderr_tail = result.logs()

    async with session_factory() as session:
        job = await session.get(Job, job_id)
        if job is None:
            await _cleanup(job_dir)
            return

        _append_event(
            session,
            job.id,
            EventLevel.INFO,
            f"进程退出：code={result.exit_code}，耗时 {result.duration_seconds}s",
            {
                "exit_code": result.exit_code,
                "duration": result.duration_seconds,
                "timed_out": result.timed_out,
                "canceled": result.canceled,
            },
        )
        if stdout_tail.strip():
            _append_event(session, job.id, EventLevel.INFO, f"stdout:\n{stdout_tail}")
        if stderr_tail.strip():
            level = EventLevel.ERROR if result.exit_code != 0 else EventLevel.WARNING
            _append_event(session, job.id, level, f"stderr:\n{stderr_tail}")

        if result.canceled or job.cancel_requested:
            job.status = JobStatus.CANCELED
            job.finished_at = utcnow()
            _append_event(session, job.id, EventLevel.WARNING, "任务已取消")
        elif result.timed_out:
            job.status = JobStatus.TIMEOUT
            job.error_code = "timeout"
            job.error_message = f"超过 {context.manifest.resources.timeout}s 未结束，已强制终止"
            job.finished_at = utcnow()
            _append_event(session, job.id, EventLevel.ERROR, job.error_message)
        elif result.exit_code != 0:
            job.status = JobStatus.FAILED
            job.error_code = "tool_failed"
            job.error_message = (stderr_tail or stdout_tail or "工具返回非零退出码")[
                :MAX_ERROR_MESSAGE
            ]
            job.finished_at = utcnow()
        else:
            try:
                artifacts = await _collect_artifacts(session, storage, job.id, job_dir / "out")
            except ToolExecutionError as exc:
                await _finalize_failure(
                    session, job, status=JobStatus.FAILED, code=exc.code, message=str(exc), bus=bus
                )
                await _cleanup(job_dir)
                return
            job.status = JobStatus.SUCCEEDED
            job.finished_at = utcnow()
            _append_event(
                session,
                job.id,
                EventLevel.INFO,
                f"任务完成，产出 {len(artifacts)} 个文件",
                {"artifacts": [artifact.name for artifact in artifacts]},
            )

        audit.record(
            session,
            actor="system:worker",
            action=f"job.{job.status}",
            target_type="job",
            target_id=str(job.id),
            detail={"exit_code": result.exit_code, "duration": result.duration_seconds},
        )
        await session.commit()
        await bus.publish(job.id)

    await _cleanup(job_dir)


async def _cleanup(job_dir: Path) -> None:
    if get_settings().keep_job_dirs:
        return
    await asyncio.to_thread(shutil.rmtree, job_dir, True)


async def wait_for_terminal(
    session_factory: async_sessionmaker[AsyncSession],
    job_id: uuid.UUID,
    timeout_seconds: float = 30.0,
) -> Job | None:
    """测试与脚本用：轮询等待任务终态。"""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        async with session_factory() as session:
            job = await session.get(Job, job_id)
            if job is None:
                return None
            if job.status in JobStatus.terminal():
                return job
        await asyncio.sleep(0.1)
    return None
