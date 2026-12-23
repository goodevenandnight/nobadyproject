#!/usr/bin/env python3
"""固件提取 runner：格式/分区识别、递归解包、结构化报告与可下载提取包。

设计目标（与 docs/p3-design.md、architecture-v1.0.md D5 对齐）：

- 只读输入、只写输出目录；不访问网络、不连接数据库。
- 所有解包都经过同一套预算：递归深度、文件数、解压总字节、提取包字节。
- 归档成员路径先规范化再落盘：拒绝绝对路径、``..``、控制字符、符号链接与设备文件。
- 产物固定为 ``report.json``、``summary.txt``、``extracted.zip`` 三个文件；大目录不会
  逐文件进入平台对象存储，而是打包成一个受体积上限约束的 zip。
- 识别失败、后端缺失、预算触顶等“尽力而为”的情况写入报告；只有输入为空、根归档
  损坏等无法继续的情况才以非零退出码失败。

用法::

    firmware-extract --input /work/in/src --output /work/out \
        --depth 4 --max-files 2000 --max-bytes 134217728 \
        --package-bytes 67108864 --include-partitions false
"""

from __future__ import annotations

import argparse
import bz2
import gzip
import hashlib
import json
import lzma
import os
import posixpath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

TOOL_NAME = "firmware-extract"
RUNNER_VERSION = "0.3.0"
REPORT_SCHEMA_VERSION = 1

CHUNK_SIZE = 1024 * 1024
MAX_INPUT_BYTES = 128 * 1024 * 1024
MAX_DEPTH = 8
MAX_FILES = 10000
MAX_BYTES = 512 * 1024 * 1024
MAX_PACKAGE_BYTES = 256 * 1024 * 1024
MAX_PARTITION_BYTES = 64 * 1024 * 1024
MAX_NODES = 30000
MAX_WARNINGS = 200
MAX_SUMMARY_LINES = 4000
COMMAND_TIMEOUT_SECONDS = 180

MB = 1024 * 1024


class FirmwareError(RuntimeError):
    """无法继续的提取错误（CLI 以非零退出码返回明确信息）。"""


class BudgetExceeded(FirmwareError):
    """解包预算触顶；停止继续解包但保留已完成结果。"""


class ExtractionSkipped(FirmwareError):
    """当前环境缺少后端或有意跳过，不属于失败。"""


@dataclass(frozen=True)
class Detection:
    fmt: str
    description: str
    category: str  # compression / archive / filesystem / partition / firmware / executable
    container: bool = False


@dataclass
class Limits:
    depth: int = 4
    max_files: int = 2000
    max_bytes: int = 128 * MB
    package_bytes: int = 64 * MB
    include_partitions: bool = False


@dataclass
class Budget:
    limits: Limits
    files: int = 0
    bytes: int = 0

    def start_file(self) -> None:
        if self.files + 1 > self.limits.max_files:
            raise BudgetExceeded(f"解包文件数超过上限（{self.limits.max_files}）")
        self.files += 1

    def add_bytes(self, amount: int) -> None:
        if amount < 0:
            raise FirmwareError("内部错误：负字节数")
        if self.bytes + amount > self.limits.max_bytes:
            raise BudgetExceeded(
                f"解压总字节超过上限（{self.limits.max_bytes} 字节），已停止继续解包"
            )
        self.bytes += amount

    def remaining(self) -> int:
        return max(self.limits.max_bytes - self.bytes, 0)


def _read_head(path: Path, size: int = 8192) -> bytes:
    with path.open("rb") as handle:
        return handle.read(size)


def detect_bytes(head: bytes) -> Detection:
    """按 magic 识别常见固件容器/压缩/文件系统；只读前 8 KiB。"""
    if not head:
        return Detection("empty", "空文件", "unknown")

    if head.startswith(b"\x1f\x8b"):
        return Detection("gzip", "gzip 压缩流", "compression", True)
    if head.startswith(b"BZh"):
        return Detection("bzip2", "bzip2 压缩流", "compression", True)
    if head.startswith(b"\xfd7zXZ\x00"):
        return Detection("xz", "xz 压缩流", "compression", True)
    if head.startswith(b"\x5d\x00\x00"):
        return Detection("lzma", "LZMA 压缩流", "compression", True)
    if head.startswith(b"\x28\xb5\x2f\xfd"):
        return Detection("zstd", "Zstandard 压缩流", "compression", True)
    if head.startswith(b"\x04\x22\x4d\x18"):
        return Detection("lz4", "LZ4 帧", "compression", True)

    if (
        head.startswith(b"PK\x03\x04")
        or head.startswith(b"PK\x05\x06")
        or head.startswith(b"PK\x07\x08")
    ):
        return Detection("zip", "ZIP 归档", "archive", True)
    if head.startswith(b"7z\xbc\xaf\x27\x1c"):
        return Detection("7z", "7-Zip 归档", "archive", True)
    if head.startswith(b"Rar!\x1a\x07"):
        return Detection("rar", "RAR 归档", "archive", True)
    if head.startswith(b"070701"):
        return Detection("cpio-newc", "CPIO newc 归档", "archive", True)
    if head.startswith(b"070702"):
        return Detection("cpio-crc", "CPIO crc 归档", "archive", True)
    if head.startswith(b"070707"):
        return Detection("cpio-odc", "CPIO odc 归档", "archive", True)
    if len(head) >= 262 and head[257:262] == b"ustar":
        return Detection("tar", "tar 归档", "archive", True)

    if head.startswith(b"hsqs") or head.startswith(b"sqsh"):
        return Detection("squashfs", "SquashFS 文件系统", "filesystem", True)
    if head.startswith(b"\x45\x3d\xcd\x28") or head.startswith(b"\x28\xcd\x3d\x45"):
        return Detection("cramfs", "CramFS 文件系统", "filesystem", True)
    if len(head) >= 1082 and head[1080:1082] == b"\x53\xef":
        return Detection("ext", "ext2/3/4 文件系统", "filesystem", True)
    if head.startswith(b"UBI#"):
        return Detection("ubi", "UBI 镜像", "filesystem", True)
    if head.startswith(b"\x31\x18\x10\x06"):
        return Detection("ubifs", "UBIFS 文件系统", "filesystem", True)
    if head.startswith(b"\x85\x19") or head.startswith(b"\x19\x85"):
        return Detection("jffs2", "JFFS2 文件系统", "filesystem", True)

    if head.startswith(b"\xd0\x0d\xfe\xed"):
        return Detection("dtb", "设备树 Blob (DTB)", "firmware")
    if head.startswith(b"\x27\x05\x19\x56"):
        return Detection("uimage", "U-Boot legacy uImage", "firmware")
    if head.startswith(b"TRX0") or head.startswith(b"HDR0"):
        return Detection("trx", "TRX 固件容器", "firmware")
    if head.startswith(b"\x3a\xff\x26\xed"):
        return Detection("android-sparse", "Android sparse image", "firmware")
    if head.startswith(b"\x7fELF"):
        return Detection("elf", "ELF 可执行文件", "executable")

    if len(head) >= 520 and head[512:520] == b"EFI PART":
        return Detection("gpt", "GPT 分区表", "partition", True)
    if len(head) >= 512 and head[510:512] == b"\x55\xaa" and _has_mbr_entry(head):
        return Detection("mbr", "MBR 分区表", "partition", True)

    return Detection("raw", "未识别的二进制数据", "unknown")


def _has_mbr_entry(head: bytes) -> bool:
    for index in range(4):
        offset = 446 + index * 16
        if offset + 16 > len(head):
            return False
        sectors = struct.unpack_from("<I", head, offset + 12)[0]
        if sectors:
            return True
    return False


def detect_format(path: Path) -> Detection:
    return detect_bytes(_read_head(path))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


_UNSAFE_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")


def sanitize_member_path(name: str) -> str | None:
    """把归档成员名规范化为相对路径；绝对路径/``..``/控制字符返回 None。"""
    if not name:
        return None
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or _WINDOWS_DRIVE.match(normalized):
        return None
    parts: list[str] = []
    for part in normalized.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            return None
        cleaned = _UNSAFE_CHARS.sub("_", part).strip()
        if not cleaned:
            continue
        parts.append(cleaned[:200])
    if not parts:
        return None
    return "/".join(parts)


def sanitize_basename(name: str) -> str:
    base = Path(name.replace("\\", "/")).name
    cleaned = _UNSAFE_CHARS.sub("_", base).strip()
    return cleaned[:200] or "firmware.bin"


def _hex(value: int) -> str:
    return f"0x{value:02x}"


MBR_TYPES = {
    0x05: "Extended",
    0x07: "NTFS/exFAT",
    0x0B: "FAT32",
    0x0C: "FAT32 (LBA)",
    0x0E: "FAT16 (LBA)",
    0x0F: "Extended (LBA)",
    0x82: "Linux swap",
    0x83: "Linux",
    0x8E: "Linux LVM",
    0xEE: "GPT protective",
}

GPT_TYPES = {
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b": "EFI System",
    "0fc63daf-8483-4772-8e79-3d69d8477de4": "Linux filesystem",
    "0657fd6d-a4ab-43c4-84e5-0933c84b4f4f": "Linux swap",
    "e6d6d379-f507-44c2-a23c-238f2a3df928": "Linux LVM",
    "a19d880f-05fc-4d3b-a006-743f0f84911e": "Linux RAID",
}


def _guid_text(raw: bytes) -> str:
    try:
        return str(uuid.UUID(bytes_le=raw))
    except ValueError:
        return ""


def parse_partitions(path: Path) -> tuple[str | None, list[dict]]:
    """解析 GPT/MBR 分区表；返回 (scheme, partitions)。"""
    file_size = path.stat().st_size
    with path.open("rb") as handle:
        header = handle.read(1024)

    if len(header) >= 1024 and header[512:520] == b"EFI PART":
        parts = _parse_gpt(path, header, file_size)
        if parts:
            return "gpt", parts
    if len(header) >= 512 and header[510:512] == b"\x55\xaa":
        return "mbr", _parse_mbr(header, file_size)
    return None, []


def _parse_mbr(header: bytes, file_size: int) -> list[dict]:
    parts: list[dict] = []
    for index in range(4):
        offset = 446 + index * 16
        status, part_type = header[offset], header[offset + 4]
        lba = struct.unpack_from("<I", header, offset + 8)[0]
        sectors = struct.unpack_from("<I", header, offset + 12)[0]
        if not sectors:
            continue
        start = lba * 512
        if start >= file_size:
            continue
        size = min(sectors * 512, file_size - start)
        parts.append(
            {
                "index": index + 1,
                "scheme": "mbr",
                "offset": start,
                "size": size,
                "type": MBR_TYPES.get(part_type, _hex(part_type)),
                "type_code": _hex(part_type),
                "name": None,
                "bootable": status == 0x80,
                "detected_format": None,
            }
        )
    return parts


def _parse_gpt(path: Path, header: bytes, file_size: int) -> list[dict]:
    try:
        entry_lba = struct.unpack_from("<Q", header, 512 + 72)[0]
        count = struct.unpack_from("<I", header, 512 + 80)[0]
        entry_size = struct.unpack_from("<I", header, 512 + 84)[0]
    except struct.error:
        return []
    if not (128 <= entry_size <= 4096) or not (0 < count <= 256):
        return []
    total = count * entry_size
    if total > 64 * 1024:
        return []
    offset = entry_lba * 512
    if offset + total > file_size:
        return []
    with path.open("rb") as handle:
        handle.seek(offset)
        table = handle.read(total)
    if len(table) != total:
        return []

    parts: list[dict] = []
    for index in range(count):
        raw = table[index * entry_size : (index + 1) * entry_size]
        if len(raw) < 128 or raw[:16] == b"\x00" * 16:
            continue
        first_lba = struct.unpack_from("<Q", raw, 32)[0]
        last_lba = struct.unpack_from("<Q", raw, 40)[0]
        if last_lba < first_lba:
            continue
        start = first_lba * 512
        if start >= file_size:
            continue
        size = min((last_lba - first_lba + 1) * 512, file_size - start)
        type_guid = _guid_text(raw[:16])
        name = raw[56:128].decode("utf-16-le", errors="ignore").split("\x00", 1)[0].strip()
        parts.append(
            {
                "index": index + 1,
                "scheme": "gpt",
                "offset": start,
                "size": size,
                "type": GPT_TYPES.get(type_guid, type_guid or "unknown"),
                "type_code": type_guid,
                "name": name or None,
                "bootable": False,
                "detected_format": None,
            }
        )
    return parts


class FirmwareExtractor:
    def __init__(self, input_path: Path, output_dir: Path, limits: Limits) -> None:
        self.input_path = input_path
        self.output_dir = output_dir
        self.limits = limits
        self.work_dir = output_dir / ".firmware-work"
        self.tree_dir = self.work_dir / "tree"
        self.staging_dir = self.work_dir / "staging"
        self.root_name = sanitize_basename(input_path.name)
        self.root_detection = Detection("raw", "未识别", "unknown")
        self.nodes: dict[str, dict] = {}
        self.partitions: list[dict] = []
        self.warnings: list[dict] = []
        self.omitted: list[dict] = []
        self.budget = Budget(limits)
        self.budget_exceeded = False
        self.packaged_files = 0
        self.packaged_bytes = 0
        self.started = time.monotonic()

    # -- public -----------------------------------------------------------
    def run(self) -> dict:
        if not self.input_path.is_file():
            raise FirmwareError(f"输入不是文件: {self.input_path}")
        size = self.input_path.stat().st_size
        if size == 0:
            raise FirmwareError("输入文件为空")
        if size > MAX_INPUT_BYTES:
            raise FirmwareError(f"输入超过 runner 上限（{MAX_INPUT_BYTES} 字节），请使用更小的固件")

        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.tree_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._analyze(self.input_path, self.root_name, 0)
            self._write_package()
            report = self._build_report(size)
            self._write_json(self.output_dir / "report.json", report)
            self._write_summary(report)
            return report
        finally:
            shutil.rmtree(self.work_dir, ignore_errors=True)

    # -- analysis ---------------------------------------------------------
    def _analyze(self, path: Path, node_path: str, depth: int) -> None:
        if self.budget_exceeded:
            return
        try:
            size = path.stat().st_size
        except OSError as exc:
            self._warn("stat_failed", str(exc), node_path)
            return

        detection = detect_format(path)
        if depth == 0:
            self.root_detection = detection
        node = self._add_node(
            node_path,
            kind="file",
            size=size,
            fmt=detection.fmt,
            description=detection.description,
            status="detected",
            depth=depth,
            container=detection.container,
        )
        if not detection.container:
            node["status"] = "detected"
            return
        if depth >= self.limits.depth:
            node["status"] = "depth_limited"
            self._warn(
                "depth_limit",
                f"达到递归深度上限（{self.limits.depth}），未继续解包",
                node_path,
            )
            return

        handler = self._handler_for(detection.fmt)
        if handler is None:
            node["status"] = "detected"
            self._warn("no_extractor", f"{detection.description} 暂无内置提取器", node_path)
            return

        print(f"[extract] {node_path}: {detection.fmt} ({detection.description})", flush=True)
        try:
            produced = handler(path, node_path, depth)
        except BudgetExceeded as exc:
            node["status"] = "budget_exceeded"
            node["note"] = str(exc)
            self.budget_exceeded = True
            self._warn("budget_exceeded", str(exc), node_path)
        except ExtractionSkipped as exc:
            node["status"] = "skipped"
            node["note"] = str(exc)
            self._warn("skipped", str(exc), node_path)
        except FirmwareError as exc:
            node["status"] = "error"
            node["note"] = str(exc)
            if depth == 0:
                raise
            self._warn("extract_error", str(exc), node_path)
        except OSError as exc:
            node["status"] = "error"
            node["note"] = str(exc)
            if depth == 0:
                raise FirmwareError(str(exc)) from exc
            self._warn("extract_error", str(exc), node_path)
        else:
            if node["status"] not in {"budget_exceeded", "error"}:
                node["status"] = "extracted" if produced else "detected"

    def _handler_for(self, fmt: str) -> Callable[[Path, str, int], int] | None:
        return {
            "gzip": lambda p, n, d: self._extract_stream(p, n, d, gzip.open, ".gz"),
            "bzip2": lambda p, n, d: self._extract_stream(p, n, d, bz2.open, ".bz2"),
            "xz": lambda p, n, d: self._extract_stream(p, n, d, lzma.open, ".xz"),
            "lzma": lambda p, n, d: self._extract_stream(p, n, d, lzma.open, ".lzma"),
            "zstd": lambda p, n, d: self._extract_command_stream(p, n, d, ("zstd", "-d", "-c")),
            "lz4": lambda p, n, d: self._extract_command_stream(p, n, d, ("lz4", "-d", "-c")),
            "zip": self._extract_zip,
            "tar": self._extract_tar,
            "cpio-newc": self._extract_cpio,
            "cpio-crc": self._extract_cpio,
            "squashfs": lambda p, n, d: self._extract_external(
                p, n, d, "unsquashfs", ["-no-progress", "-d", "{dest}", "{input}"]
            ),
            "cramfs": lambda p, n, d: self._extract_external(
                p, n, d, "cramfsck", ["-x", "{dest}", "{input}"]
            ),
            "jffs2": lambda p, n, d: self._extract_external(
                p, n, d, "jefferson", ["-d", "{dest}", "{input}"]
            ),
            "ubi": lambda p, n, d: self._extract_external(
                p, n, d, "ubireader_extract_files", ["-o", "{dest}", "{input}"]
            ),
            "ubifs": lambda p, n, d: self._extract_external(
                p, n, d, "ubireader_extract_files", ["-o", "{dest}", "{input}"]
            ),
            "ext": self._extract_ext,
            "dtb": self._extract_dtb,
            "7z": self._extract_7z,
            "mbr": self._extract_partitions,
            "gpt": self._extract_partitions,
        }.get(fmt)

    # -- node/report helpers ---------------------------------------------
    def _add_node(
        self,
        path: str,
        *,
        kind: str,
        size: int,
        fmt: str,
        description: str,
        status: str,
        depth: int,
        container: bool = False,
        note: str | None = None,
    ) -> dict:
        existing = self.nodes.get(path)
        if existing is not None:
            existing.update(
                {
                    "kind": kind,
                    "size": size,
                    "format": fmt,
                    "description": description,
                    "status": status,
                    "depth": depth,
                    "container": container,
                }
            )
            if note:
                existing["note"] = note
            return existing
        node = {
            "path": path,
            "parent": _parent_path(path),
            "kind": kind,
            "size": size,
            "format": fmt,
            "description": description,
            "status": status,
            "depth": depth,
            "container": container,
            "note": note,
        }
        if len(self.nodes) < MAX_NODES:
            self.nodes[path] = node
        return node

    def _warn(self, code: str, message: str, path: str | None = None) -> None:
        if len(self.warnings) >= MAX_WARNINGS:
            return
        self.warnings.append({"code": code, "message": message, "path": path})
        print(f"[warn] {code}: {message}" + (f" ({path})" if path else ""), flush=True)

    def _tree_path(self, rel: str) -> Path:
        root = self.tree_dir.resolve()
        candidate = (self.tree_dir / rel).resolve()
        if candidate != root and root not in candidate.parents:
            raise FirmwareError(f"产物路径越界: {rel}")
        return candidate

    def _ensure_children_dir(self, node_path: str, depth: int) -> str:
        """容器内容放在 ``<容器路径>.d/``，避免与容器文件本身冲突。"""
        children = _children_dir(node_path)
        self._add_node(
            children,
            kind="directory",
            size=0,
            fmt="directory",
            description="提取目录",
            status="extracted",
            depth=depth,
        )
        self._tree_path(children).mkdir(parents=True, exist_ok=True)
        return children

    def _write_stream(
        self,
        source: BinaryIO,
        rel: str,
        expected_size: int | None,
        depth: int,
        *,
        allow_empty: bool = False,
    ) -> Path:
        dest = self._tree_path(rel)
        if dest.exists():
            raise FirmwareError(f"归档内路径重复，已跳过: {rel}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.budget.start_file()
        if expected_size is not None:
            self.budget.add_bytes(expected_size)

        written = 0
        try:
            with dest.open("wb") as target:
                while chunk := source.read(CHUNK_SIZE):
                    written += len(chunk)
                    if expected_size is None:
                        self.budget.add_bytes(len(chunk))
                    elif written > expected_size:
                        raise FirmwareError(f"归档成员实际大小超过声明值: {rel}")
                    target.write(chunk)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        if written == 0 and not allow_empty:
            dest.unlink(missing_ok=True)
            raise FirmwareError(f"归档成员为空: {rel}")
        if expected_size is not None and written != expected_size:
            dest.unlink(missing_ok=True)
            raise FirmwareError(f"归档成员被截断: {rel}")
        print(f"[file] {rel} ({written} bytes, depth={depth})", flush=True)
        return dest

    # -- compression ------------------------------------------------------
    def _decompressed_path(self, node_path: str, suffix: str) -> str:
        candidate = PurePosixPath(node_path)
        if candidate.suffix.lower() in {".gz", ".gzip", ".bz2", ".xz", ".lzma", ".zst", ".lz4"}:
            return str(candidate.with_suffix(""))
        return f"{node_path}.out"

    def _extract_stream(
        self,
        path: Path,
        node_path: str,
        depth: int,
        opener: Callable[[Path, str], BinaryIO],
        suffix: str,
    ) -> int:
        child = self._decompressed_path(node_path, suffix)
        try:
            with opener(path, "rb") as source:
                dest = self._write_stream(source, child, None, depth + 1)
        except (OSError, EOFError, lzma.LZMAError, zlib.error) as exc:
            raise FirmwareError(f"解压失败（{path.name}）: {exc}") from exc
        self._analyze(dest, child, depth + 1)
        return 1

    def _extract_command_stream(
        self,
        path: Path,
        node_path: str,
        depth: int,
        command: tuple[str, ...],
    ) -> int:
        binary = shutil.which(command[0])
        if binary is None:
            raise ExtractionSkipped(f"缺少外部解压命令 {command[0]}，已跳过")
        child = self._decompressed_path(node_path, command[0])
        dest = self._tree_path(child)
        if dest.exists():
            raise FirmwareError(f"解压输出路径重复: {child}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.budget.start_file()
        written = 0
        proc: subprocess.Popen[bytes] | None = None
        with tempfile.TemporaryFile() as stderr_file:
            try:
                proc = subprocess.Popen(
                    [binary, *command[1:], str(path)],
                    stdout=subprocess.PIPE,
                    stderr=stderr_file,
                )
                assert proc.stdout is not None
                with dest.open("wb") as target:
                    while chunk := proc.stdout.read(CHUNK_SIZE):
                        written += len(chunk)
                        self.budget.add_bytes(len(chunk))
                        target.write(chunk)
                code = proc.wait(timeout=COMMAND_TIMEOUT_SECONDS)
                stderr_file.seek(0)
                stderr = stderr_file.read().decode("utf-8", errors="replace")
            except BudgetExceeded:
                if proc is not None:
                    proc.kill()
                    proc.wait()
                dest.unlink(missing_ok=True)
                raise
            except (OSError, subprocess.TimeoutExpired) as exc:
                if proc is not None:
                    proc.kill()
                    proc.wait()
                dest.unlink(missing_ok=True)
                raise FirmwareError(f"解压命令失败（{command[0]}）: {exc}") from exc
        if code != 0:
            dest.unlink(missing_ok=True)
            raise FirmwareError(f"{command[0]} 退出码 {code}: {stderr[-500:]}")
        if written == 0:
            dest.unlink(missing_ok=True)
            raise FirmwareError(f"{command[0]} 未输出数据")
        print(f"[file] {child} ({written} bytes, depth={depth + 1})", flush=True)
        self._analyze(dest, child, depth + 1)
        return 1

    # -- archives ---------------------------------------------------------
    def _extract_tar(self, path: Path, node_path: str, depth: int) -> int:
        produced = 0
        children = self._ensure_children_dir(node_path, depth)
        try:
            with tarfile.open(path, "r:*") as archive:
                for member in archive:
                    if self.budget_exceeded:
                        break
                    rel = sanitize_member_path(member.name)
                    if rel is None:
                        self._warn("unsafe_path", "归档成员路径不安全，已跳过", member.name)
                        continue
                    full = posixpath.join(children, rel)
                    if member.isdir():
                        self._add_node(
                            full,
                            kind="directory",
                            size=0,
                            fmt="directory",
                            description="目录",
                            status="extracted",
                            depth=depth + 1,
                        )
                        self._tree_path(full).mkdir(parents=True, exist_ok=True)
                        continue
                    if member.issym() or member.islnk():
                        self._warn("symlink_skipped", "跳过符号链接/硬链接", full)
                        continue
                    if not member.isfile():
                        self._warn("special_file_skipped", "跳过设备/FIFO 等特殊文件", full)
                        continue
                    source = archive.extractfile(member)
                    if source is None:
                        self._warn("unreadable_member", "无法读取归档成员", full)
                        continue
                    with source:
                        dest = self._write_stream(
                            source, full, member.size, depth + 1, allow_empty=True
                        )
                    self._analyze(dest, full, depth + 1)
                    produced += 1
        except (tarfile.TarError, OSError) as exc:
            raise FirmwareError(f"tar 归档解析失败: {exc}") from exc
        return produced

    def _extract_zip(self, path: Path, node_path: str, depth: int) -> int:
        produced = 0
        children = self._ensure_children_dir(node_path, depth)
        try:
            with zipfile.ZipFile(path) as archive:
                for info in archive.infolist():
                    if self.budget_exceeded:
                        break
                    rel = sanitize_member_path(info.filename)
                    if rel is None:
                        self._warn("unsafe_path", "归档成员路径不安全，已跳过", info.filename)
                        continue
                    full = posixpath.join(children, rel)
                    mode = info.external_attr >> 16
                    if info.is_dir():
                        self._add_node(
                            full,
                            kind="directory",
                            size=0,
                            fmt="directory",
                            description="目录",
                            status="extracted",
                            depth=depth + 1,
                        )
                        self._tree_path(full).mkdir(parents=True, exist_ok=True)
                        continue
                    if stat.S_ISLNK(mode):
                        self._warn("symlink_skipped", "跳过符号链接", full)
                        continue
                    if info.flag_bits & 0x1:
                        raise FirmwareError("加密 ZIP 暂不支持")
                    with archive.open(info) as source:
                        dest = self._write_stream(
                            source, full, info.file_size, depth + 1, allow_empty=True
                        )
                    self._analyze(dest, full, depth + 1)
                    produced += 1
        except (zipfile.BadZipFile, OSError) as exc:
            raise FirmwareError(f"ZIP 归档解析失败: {exc}") from exc
        return produced

    def _extract_cpio(self, path: Path, node_path: str, depth: int) -> int:
        produced = 0
        with path.open("rb") as handle:
            magic = handle.read(6)
            handle.seek(0)
            if magic in {b"070701", b"070702"}:
                produced = self._extract_cpio_newc(handle, path, node_path, depth)
            else:
                raise ExtractionSkipped("CPIO odc 格式暂未实现，已跳过")
        return produced

    def _extract_cpio_newc(self, handle: BinaryIO, path: Path, node_path: str, depth: int) -> int:
        produced = 0
        children = self._ensure_children_dir(node_path, depth)
        file_size = path.stat().st_size
        offset = 0
        while offset + 110 <= file_size:
            if self.budget_exceeded:
                break
            handle.seek(offset)
            header = handle.read(110)
            if len(header) != 110 or header[:6] not in {b"070701", b"070702"}:
                raise FirmwareError(f"CPIO 头部损坏（偏移 {offset}）")
            try:
                mode = int(header[14:22], 16)
                namesize = int(header[94:102], 16)
                filesize = int(header[54:62], 16)
            except ValueError as exc:
                raise FirmwareError(f"CPIO 头部字段非法（偏移 {offset}）") from exc
            if not (0 < namesize <= 4096) or filesize < 0:
                raise FirmwareError(f"CPIO 成员长度非法（偏移 {offset}）")
            raw_name = handle.read(namesize)
            if len(raw_name) != namesize:
                raise FirmwareError("CPIO 成员名被截断")
            name = raw_name.rstrip(b"\x00").decode("utf-8", errors="replace")
            header_total = 110 + namesize
            name_pad = (4 - (header_total % 4)) % 4
            data_offset = offset + header_total + name_pad
            data_pad = (4 - (filesize % 4)) % 4
            next_offset = data_offset + filesize + data_pad
            if next_offset > file_size:
                raise FirmwareError(f"CPIO 成员数据被截断: {name}")
            offset = next_offset

            if name == "TRAILER!!!":
                break
            rel = sanitize_member_path(name)
            if rel is None:
                self._warn("unsafe_path", "CPIO 成员路径不安全，已跳过", name)
                continue
            full = posixpath.join(children, rel)
            if stat.S_ISDIR(mode):
                self._add_node(
                    full,
                    kind="directory",
                    size=0,
                    fmt="directory",
                    description="目录",
                    status="extracted",
                    depth=depth + 1,
                )
                self._tree_path(full).mkdir(parents=True, exist_ok=True)
                continue
            if stat.S_ISLNK(mode):
                self._warn("symlink_skipped", "跳过 CPIO 符号链接", full)
                continue
            if not stat.S_ISREG(mode):
                self._warn("special_file_skipped", "跳过 CPIO 特殊文件", full)
                continue
            handle.seek(data_offset)
            limited = _LimitedReader(handle, filesize)
            dest = self._write_stream(limited, full, filesize, depth + 1, allow_empty=True)
            self._analyze(dest, full, depth + 1)
            produced += 1
        return produced

    # -- external backends ------------------------------------------------
    def _extract_external(
        self,
        path: Path,
        node_path: str,
        depth: int,
        binary_name: str,
        template: list[str],
    ) -> int:
        binary = shutil.which(binary_name)
        if binary is None:
            raise ExtractionSkipped(f"缺少外部提取命令 {binary_name}，已跳过")
        temp = Path(tempfile.mkdtemp(dir=self.staging_dir, prefix="ext-"))
        args = [part.format(dest=str(temp), input=str(path)) for part in template]
        try:
            self._run_command([binary, *args])
            return self._ingest_directory(temp, node_path, depth + 1)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def _extract_ext(self, path: Path, node_path: str, depth: int) -> int:
        if path.stat().st_size > 32 * MB:
            raise ExtractionSkipped("ext 镜像超过 32 MiB，跳过 debugfs 提取以避免磁盘放大")
        binary = shutil.which("debugfs")
        if binary is None:
            raise ExtractionSkipped("缺少 debugfs，无法提取 ext 文件系统")
        temp = Path(tempfile.mkdtemp(dir=self.staging_dir, prefix="ext-"))
        try:
            self._run_command([binary, "-R", f"rdump / {temp}", str(path)])
            return self._ingest_directory(temp, node_path, depth + 1)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def _extract_dtb(self, path: Path, node_path: str, depth: int) -> int:
        binary = shutil.which("dtc")
        if binary is None:
            raise ExtractionSkipped("缺少 dtc，无法反编译设备树")
        target_rel = f"{node_path}.dts"
        dest = self._tree_path(target_rel)
        if dest.exists():
            raise FirmwareError(f"产物路径重复: {target_rel}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        self._run_command([binary, "-I", "dtb", "-O", "dts", "-o", str(dest), str(path)])
        size = dest.stat().st_size
        try:
            self.budget.start_file()
            self.budget.add_bytes(size)
        except BudgetExceeded:
            dest.unlink(missing_ok=True)
            raise
        print(f"[file] {target_rel} ({size} bytes, depth={depth + 1})", flush=True)
        self._analyze(dest, target_rel, depth + 1)
        return 1

    def _extract_7z(self, path: Path, node_path: str, depth: int) -> int:
        binary = _find_7z()
        if binary is None:
            raise ExtractionSkipped("缺少 7z，无法提取 7-Zip/RAR 归档")
        entries = self._list_7z(binary, path)
        if not entries:
            raise ExtractionSkipped("7z 未列出任何成员，已跳过")
        remaining = self.budget.remaining()
        total = 0
        for entry in entries:
            rel = sanitize_member_path(entry["path"])
            if rel is None:
                self._warn("unsafe_path", "7z 成员路径不安全，已跳过整个归档", entry["path"])
                return 0
            if entry.get("symlink"):
                self._warn("symlink_skipped", "7z 归档含符号链接，已跳过整个归档", entry["path"])
                return 0
            if entry["size"] > remaining:
                raise BudgetExceeded(f"7z 解压后大小超过上限（{self.limits.max_bytes} 字节）")
            total += entry["size"]
            if total > remaining:
                raise BudgetExceeded(f"7z 解压后大小超过上限（{self.limits.max_bytes} 字节）")

        temp = Path(tempfile.mkdtemp(dir=self.staging_dir, prefix="7z-"))
        try:
            self._run_command([binary, "x", "-y", f"-o{temp}", "--", str(path)])
            return self._ingest_directory(temp, node_path, depth + 1)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def _list_7z(self, binary: str, path: Path) -> list[dict]:
        proc = subprocess.run(
            [binary, "l", "-slt", "--", str(path)],
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
            check=False,
        )
        if proc.returncode != 0:
            raise FirmwareError(f"7z 列表失败（退出码 {proc.returncode}）")
        entries: list[dict] = []
        current: dict | None = None
        started = False
        for line in proc.stdout.splitlines():
            if line.startswith("----------"):
                started = True
                continue
            if not started:
                continue
            if line.startswith("Path = "):
                if current and current.get("path"):
                    entries.append(current)
                current = {"path": line[7:], "size": 0, "symlink": False}
            elif current is not None and line.startswith("Size = "):
                try:
                    current["size"] = int(line[7:].strip())
                except ValueError:
                    current["size"] = 0
            elif current is not None and line.startswith("Attributes = "):
                attributes = line[13:].strip().lower()
                current["symlink"] = "l" in attributes
        if current and current.get("path"):
            entries.append(current)
        # 第一条通常是归档本身，过滤掉与输入同名的条目
        return [entry for entry in entries if Path(entry["path"]).name != path.name]

    def _ingest_directory(self, source_root: Path, node_path: str, depth: int) -> int:
        produced = 0
        children = self._ensure_children_dir(node_path, depth)
        root = source_root.resolve()
        for directory, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(
                name for name in dirnames if not (Path(directory) / name).is_symlink()
            )
            for name in dirnames:
                relative = (Path(directory) / name).relative_to(root).as_posix()
                self._add_node(
                    posixpath.join(children, relative),
                    kind="directory",
                    size=0,
                    fmt="directory",
                    description="目录",
                    status="extracted",
                    depth=depth,
                )
            for name in sorted(filenames):
                if self.budget_exceeded:
                    return produced
                source = Path(directory) / name
                if source.is_symlink() or not source.is_file():
                    continue
                resolved = source.resolve()
                if root not in resolved.parents:
                    self._warn("unsafe_path", "外部提取器产出越界路径，已跳过", str(source))
                    continue
                rel = resolved.relative_to(root).as_posix()
                full = posixpath.join(children, rel)
                dest = self._tree_path(full)
                if dest.exists():
                    self._warn("duplicate_path", "外部提取器产出重名文件，已跳过", full)
                    continue
                size = source.stat().st_size
                self.budget.start_file()
                self.budget.add_bytes(size)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(dest))
                print(f"[file] {full} ({size} bytes, depth={depth})", flush=True)
                self._analyze(dest, full, depth)
                produced += 1
        return produced

    def _run_command(self, command: list[str]) -> None:
        print(f"+ {' '.join(command)}", flush=True)
        try:
            proc = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=COMMAND_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise FirmwareError(f"外部命令超时（{command[0]}）") from exc
        except OSError as exc:
            raise ExtractionSkipped(f"无法启动外部命令 {command[0]}: {exc}") from exc
        if proc.stdout.strip():
            print(proc.stdout.strip()[-4000:], flush=True)
        if proc.stderr.strip():
            print(proc.stderr.strip()[-4000:], file=sys.stderr, flush=True)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-800:]
            raise FirmwareError(f"外部命令失败（{command[0]}，退出码 {proc.returncode}）: {detail}")

    # -- partitions -------------------------------------------------------
    def _extract_partitions(self, path: Path, node_path: str, depth: int) -> int:
        scheme, partitions = parse_partitions(path)
        if not partitions:
            raise FirmwareError("未解析到有效分区")
        self.partitions = partitions
        print(f"[partition] {scheme}: {len(partitions)} 个分区", flush=True)
        for partition in partitions:
            if self.budget_exceeded:
                break
            part_path = f"{node_path}.part{partition['index']}"
            size = int(partition["size"])
            offset = int(partition["offset"])
            if size <= 0:
                continue
            if size <= MAX_PARTITION_BYTES:
                head = _read_slice(path, offset, min(size, 8192))
                detection = detect_bytes(head)
                partition["detected_format"] = detection.fmt
                if self.limits.include_partitions:
                    dest = self._write_slice(path, offset, size, part_path)
                    self._analyze(dest, part_path, depth + 1)
                else:
                    self._add_node(
                        part_path,
                        kind="partition",
                        size=size,
                        fmt=detection.fmt,
                        description=detection.description,
                        status="detected",
                        depth=depth + 1,
                        container=detection.container,
                    )
                    if detection.container and depth + 1 < self.limits.depth:
                        temp = self._carve_to_temp(path, offset, size)
                        try:
                            self._analyze(temp, part_path, depth + 1)
                        finally:
                            temp.unlink(missing_ok=True)
                        node = self.nodes.get(part_path)
                        if node is not None:
                            node["kind"] = "partition"
                            node["note"] = "分区镜像未打入提取包（include_partitions=false）"
            else:
                head = _read_slice(path, offset, 8192)
                detection = detect_bytes(head)
                partition["detected_format"] = detection.fmt
                self._add_node(
                    part_path,
                    kind="partition",
                    size=size,
                    fmt=detection.fmt,
                    description=detection.description,
                    status="skipped",
                    depth=depth + 1,
                    container=detection.container,
                    note=f"分区超过 {MAX_PARTITION_BYTES} 字节，未展开",
                )
                self._warn(
                    "partition_too_large",
                    f"分区超过 {MAX_PARTITION_BYTES} 字节，仅识别未展开",
                    part_path,
                )
        return len(partitions)

    def _write_slice(self, path: Path, offset: int, size: int, rel: str) -> Path:
        dest = self._tree_path(rel)
        if dest.exists():
            raise FirmwareError(f"分区产物路径重复: {rel}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.budget.start_file()
        self.budget.add_bytes(size)
        with path.open("rb") as source, dest.open("wb") as target:
            source.seek(offset)
            remaining = size
            while remaining > 0:
                chunk = source.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    break
                target.write(chunk)
                remaining -= len(chunk)
        if remaining:
            dest.unlink(missing_ok=True)
            raise FirmwareError(f"分区数据被截断: {rel}")
        print(f"[partition] 已提取 {rel} ({size} bytes)", flush=True)
        return dest

    def _carve_to_temp(self, path: Path, offset: int, size: int) -> Path:
        handle, name = tempfile.mkstemp(dir=self.staging_dir, prefix="part-", suffix=".bin")
        os.close(handle)
        temp = Path(name)
        with path.open("rb") as source, temp.open("wb") as target:
            source.seek(offset)
            remaining = size
            while remaining > 0:
                chunk = source.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    break
                target.write(chunk)
                remaining -= len(chunk)
        if remaining:
            temp.unlink(missing_ok=True)
            raise FirmwareError("分区数据被截断")
        return temp

    # -- package/report ---------------------------------------------------
    def _write_package(self) -> None:
        candidates: list[tuple[bool, str, Path, int]] = []
        for item in self.tree_dir.rglob("*"):
            if item.is_symlink() or not item.is_file():
                continue
            rel = item.relative_to(self.tree_dir).as_posix()
            node = self.nodes.get(rel)
            container = bool(node and node.get("container"))
            candidates.append((container, rel, item, item.stat().st_size))
        candidates.sort(key=lambda item: (item[0], item[1]))

        package_path = self.output_dir / "extracted.zip"
        with zipfile.ZipFile(
            package_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as archive:
            for _container, rel, file_path, size in candidates:
                if self.packaged_bytes + size > self.limits.package_bytes:
                    self.omitted.append({"path": rel, "size": size, "reason": "package_budget"})
                    continue
                info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                with file_path.open("rb") as source, archive.open(info, "w") as target:
                    shutil.copyfileobj(source, target, length=CHUNK_SIZE)
                self.packaged_files += 1
                self.packaged_bytes += size
        print(
            f"[package] extracted.zip: {self.packaged_files} 个文件，"
            f"{self.packaged_bytes} 字节，省略 {len(self.omitted)} 个",
            flush=True,
        )
        if self.omitted:
            self._warn(
                "package_budget",
                f"提取包体积达到上限（{self.limits.package_bytes} 字节），"
                f"{len(self.omitted)} 个文件未打入 zip",
            )

    def _build_report(self, input_size: int) -> dict:
        nodes = sorted(self.nodes.values(), key=lambda item: item["path"])
        extracted_files = [node for node in nodes if node["kind"] == "file" and node["depth"] > 0]
        directories = [node for node in nodes if node["kind"] == "directory"]
        status = "succeeded"
        if self.warnings or self.omitted or self.budget_exceeded:
            status = "partial"
        if self.root_detection.fmt in {"empty", "raw"}:
            status = "partial"
            self._warn(
                "unknown_format",
                f"未识别输入格式（{self.root_detection.fmt}），仅保存基础报告",
                self.root_name,
            )
            nodes = sorted(self.nodes.values(), key=lambda item: item["path"])

        return {
            "schema_version": REPORT_SCHEMA_VERSION,
            "tool": TOOL_NAME,
            "runner_version": RUNNER_VERSION,
            "status": status,
            "input": {
                "filename": self.root_name,
                "size": input_size,
                "sha256": sha256_file(self.input_path),
                "format": self.root_detection.fmt,
                "description": self.root_detection.description,
            },
            "engine": {
                "name": "builtin",
                "external_tools": {
                    name: shutil.which(name) is not None
                    for name in (
                        "unsquashfs",
                        "debugfs",
                        "cramfsck",
                        "jefferson",
                        "ubireader_extract_files",
                        "dtc",
                        "7z",
                        "7zz",
                        "7za",
                        "zstd",
                        "lz4",
                    )
                },
            },
            "limits": {
                "depth": self.limits.depth,
                "max_files": self.limits.max_files,
                "max_bytes": self.limits.max_bytes,
                "package_bytes": self.limits.package_bytes,
                "include_partitions": self.limits.include_partitions,
            },
            "stats": {
                "nodes": len(nodes),
                "files": len(extracted_files),
                "directories": len(directories),
                "partitions": len(self.partitions),
                "extracted_bytes": sum(node["size"] for node in extracted_files),
                "packaged_files": self.packaged_files,
                "packaged_bytes": self.packaged_bytes,
                "warnings": len(self.warnings),
                "omitted": len(self.omitted),
            },
            "partitions": self.partitions,
            "tree": [_public_node(node) for node in nodes],
            "warnings": self.warnings,
            "omitted": self.omitted,
            "duration_ms": int((time.monotonic() - self.started) * 1000),
        }

    def _write_json(self, path: Path, payload: dict) -> None:
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "utf-8")
        temp.replace(path)

    def _write_summary(self, report: dict) -> None:
        lines = [
            "固件提取报告",
            f"输入: {report['input']['filename']} ({report['input']['size']} 字节)",
            f"识别: {report['input']['format']} · {report['input']['description']}",
            f"状态: {report['status']} · 引擎: {report['engine']['name']} {RUNNER_VERSION}",
            f"限制: 深度={report['limits']['depth']} 文件数={report['limits']['max_files']} "
            f"总字节={report['limits']['max_bytes']} 包字节={report['limits']['package_bytes']}",
            f"统计: 文件={report['stats']['files']} 目录={report['stats']['directories']} "
            f"分区={report['stats']['partitions']} 打包={report['stats']['packaged_files']}",
        ]
        if report["partitions"]:
            lines.append("")
            lines.append("分区:")
            for part in report["partitions"]:
                lines.append(
                    f"  #{part['index']} {part['scheme']} offset={part['offset']} "
                    f"size={part['size']} type={part['type']} "
                    f"format={part.get('detected_format') or '-'}"
                )
        lines.append("")
        lines.append("文件树:")
        for node in report["tree"]:
            indent = "  " * min(int(node["depth"]), 12)
            if node["kind"] == "directory":
                marker = "[D]"
            elif node["kind"] == "partition":
                marker = "[P]"
            else:
                marker = "[F]"
            name = PurePosixPath(node["path"]).name or node["path"]
            detail = node["format"]
            if node["size"]:
                detail += f", {node['size']}B"
            if node["status"] not in {"extracted", "detected"}:
                detail += f", {node['status']}"
            lines.append(f"{indent}{marker} {name} ({detail})")
            if len(lines) >= MAX_SUMMARY_LINES:
                lines.append("…（文件树过长，已截断，完整信息见 report.json）")
                break
        if report["warnings"]:
            lines.append("")
            lines.append("警告:")
            for warning in report["warnings"]:
                lines.append(f"  - [{warning['code']}] {warning['message']}")
        (self.output_dir / "summary.txt").write_text("\n".join(lines) + "\n", "utf-8")


class _LimitedReader:
    """只允许读取固定长度的文件包装器，避免读取超出归档声明的大小。"""

    def __init__(self, handle: BinaryIO, limit: int) -> None:
        self._handle = handle
        self._remaining = limit

    def read(self, size: int = -1) -> bytes:
        if self._remaining <= 0:
            return b""
        if size < 0 or size > self._remaining:
            size = self._remaining
        data = self._handle.read(size)
        self._remaining -= len(data)
        return data


def _parent_path(path: str) -> str | None:
    parent = str(PurePosixPath(path).parent)
    return None if parent in {"", "."} else parent


def _children_dir(node_path: str) -> str:
    return f"{node_path}.d"


def _public_node(node: dict) -> dict:
    return {
        "path": node["path"],
        "parent": node["parent"],
        "kind": node["kind"],
        "size": node["size"],
        "format": node["format"],
        "description": node["description"],
        "status": node["status"],
        "depth": node["depth"],
        "container": node["container"],
        "note": node.get("note"),
    }


def _read_slice(path: Path, offset: int, size: int) -> bytes:
    with path.open("rb") as handle:
        handle.seek(offset)
        return handle.read(size)


def _find_7z() -> str | None:
    for name in ("7z", "7zz", "7za"):
        binary = shutil.which(name)
        if binary:
            return binary
    return None


def _bool_arg(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _validate_limits(limits: Limits) -> None:
    if not 1 <= limits.depth <= MAX_DEPTH:
        raise FirmwareError(f"depth 必须在 1..{MAX_DEPTH}")
    if not 1 <= limits.max_files <= MAX_FILES:
        raise FirmwareError(f"max_files 必须在 1..{MAX_FILES}")
    if not (1 * MB <= limits.max_bytes <= MAX_BYTES):
        raise FirmwareError(f"max_bytes 必须在 1MiB..{MAX_BYTES}")
    if not (1 * MB <= limits.package_bytes <= MAX_PACKAGE_BYTES):
        raise FirmwareError(f"package_bytes 必须在 1MiB..{MAX_PACKAGE_BYTES}")
    if limits.package_bytes > limits.max_bytes:
        raise FirmwareError("package_bytes 不能大于 max_bytes")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="固件格式/分区识别与递归提取（只读输入、无网络）")
    parser.add_argument("--input", required=True, help="输入固件文件")
    parser.add_argument("--output", required=True, help="输出目录")
    parser.add_argument("--depth", type=int, default=4, help="递归深度，默认 4")
    parser.add_argument("--max-files", type=int, default=2000, help="解包文件数上限")
    parser.add_argument("--max-bytes", type=int, default=128 * MB, help="解压总字节上限")
    parser.add_argument("--package-bytes", type=int, default=64 * MB, help="extracted.zip 内容上限")
    parser.add_argument(
        "--include-partitions",
        default="false",
        help="是否把分区镜像本身也打入提取包（true/false）",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    input_path = Path(args.input)
    output_dir = Path(args.output)
    limits = Limits(
        depth=args.depth,
        max_files=args.max_files,
        max_bytes=args.max_bytes,
        package_bytes=args.package_bytes,
        include_partitions=_bool_arg(args.include_partitions),
    )
    try:
        _validate_limits(limits)
        if not input_path.is_file():
            raise FirmwareError(f"输入不是文件: {input_path}")
        if input_path.stat().st_size == 0:
            raise FirmwareError("输入文件为空")
        output_dir.mkdir(parents=True, exist_ok=True)
        extractor = FirmwareExtractor(input_path, output_dir, limits)
        report = extractor.run()
    except FirmwareError as exc:
        print(f"错误: {exc}", file=sys.stderr, flush=True)
        return 3
    except OSError as exc:
        print(f"错误: 文件系统操作失败: {exc}", file=sys.stderr, flush=True)
        return 3
    except Exception as exc:  # 兜底：任何未预期异常都必须给出可读错误，而不是裸堆栈
        print(f"错误: 未预期异常: {exc}", file=sys.stderr, flush=True)
        return 3

    stats = report["stats"]
    print(
        f"[done] status={report['status']} format={report['input']['format']} "
        f"files={stats['files']} partitions={stats['partitions']} "
        f"packaged={stats['packaged_files']} warnings={stats['warnings']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
