"""runners/firmware 提取器单测：合成样本，不依赖 Docker/外部固件工具。"""

from __future__ import annotations

import bz2
import importlib.util
import lzma
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

from tests.firmware_samples import (
    cpio_newc,
    initramfs_gzip,
    mbr_image,
    tar_gz,
    zip_archive,
    zip_with_symlink,
)

RUNNER_PATH = Path(__file__).resolve().parents[2] / "runners" / "firmware" / "extract.py"


def _load_runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("firmware_extract", RUNNER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


runner = _load_runner()


def _extract(tmp_path: Path, name: str, content: bytes, **limits: object) -> tuple[Path, dict]:
    source = tmp_path / name
    source.write_bytes(content)
    output = tmp_path / "out"
    report = runner.FirmwareExtractor(source, output, runner.Limits(**limits)).run()
    return output, report


def test_detect_common_formats(tmp_path: Path) -> None:
    cases = {
        "a.gz": ("gzip", b"\x1f\x8b\x08\x00" + b"\x00" * 16),
        "a.bz2": ("bzip2", bz2.compress(b"hello")),
        "a.xz": ("xz", lzma.compress(b"hello")),
        "a.lzma": ("lzma", lzma.compress(b"hello", format=lzma.FORMAT_ALONE)),
        "a.zip": ("zip", zip_archive([("a.txt", b"a")])),
        "a.cpio": ("cpio-newc", cpio_newc([("a.txt", b"a", 0o100644)])),
        "a.squashfs": ("squashfs", b"hsqs" + b"\x00" * 100),
        "a.dtb": ("dtb", b"\xd0\x0d\xfe\xed" + b"\x00" * 100),
        "a.img": ("mbr", mbr_image([(0x83, 1, 4)])),
        "a.bin": ("raw", b"not a known firmware"),
    }
    for name, (expected, content) in cases.items():
        path = tmp_path / name
        path.write_bytes(content)
        assert runner.detect_format(path).fmt == expected, name

    ext = tmp_path / "a.ext"
    ext.write_bytes(b"\x00" * 1080 + b"\x53\xef" + b"\x00" * 100)
    assert runner.detect_format(ext).fmt == "ext"


def test_extract_initramfs_gzip(tmp_path: Path) -> None:
    output, report = _extract(tmp_path, "initramfs.cpio.gz", initramfs_gzip())

    assert report["status"] == "succeeded", report
    assert report["input"]["format"] == "gzip"
    paths = {node["path"] for node in report["tree"]}
    assert "initramfs.cpio.d/rootfs/etc/passwd" in paths
    assert "initramfs.cpio.d/rootfs/bin/busybox" in paths
    assert {item.name for item in output.iterdir()} == {
        "report.json",
        "summary.txt",
        "extracted.zip",
    }
    with zipfile.ZipFile(output / "extracted.zip") as archive:
        names = set(archive.namelist())
    assert "initramfs.cpio.d/rootfs/etc/passwd" in names
    assert "initramfs.cpio.d/rootfs/bin/busybox" in names
    assert "固件提取报告" in (output / "summary.txt").read_text("utf-8")


def test_extract_nested_archive(tmp_path: Path) -> None:
    content = tar_gz(
        [
            ("pkg", None, 0o040755),
            ("pkg/readme.txt", b"hello firmware\n", 0o100644),
            ("pkg/scripts", None, 0o040755),
            ("pkg/scripts/run.sh", b"#!/bin/sh\necho hi\n", 0o100755),
        ]
    )
    output, report = _extract(tmp_path, "firmware.tar.gz", content)

    assert report["status"] == "succeeded", report
    with zipfile.ZipFile(output / "extracted.zip") as archive:
        names = set(archive.namelist())
    assert "firmware.tar.d/pkg/readme.txt" in names
    assert "firmware.tar.d/pkg/scripts/run.sh" in names


def test_path_traversal_is_skipped(tmp_path: Path) -> None:
    content = zip_archive(
        [
            ("../../evil.txt", b"pwned"),
            ("/etc/passwd", b"absolute"),
            ("safe/ok.txt", b"ok"),
        ]
    )
    output, report = _extract(tmp_path, "evil.zip", content)

    assert report["status"] == "partial"
    codes = {warning["code"] for warning in report["warnings"]}
    assert "unsafe_path" in codes
    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "etc").exists()
    with zipfile.ZipFile(output / "extracted.zip") as archive:
        names = archive.namelist()
    assert names == ["evil.zip.d/safe/ok.txt"]


def test_zip_symlink_is_skipped(tmp_path: Path) -> None:
    output, report = _extract(tmp_path, "links.zip", zip_with_symlink("link", "/etc/passwd"))

    assert report["status"] == "partial"
    assert any(warning["code"] == "symlink_skipped" for warning in report["warnings"])
    with zipfile.ZipFile(output / "extracted.zip") as archive:
        assert archive.namelist() == []


def test_zip_bomb_hits_byte_budget(tmp_path: Path) -> None:
    content = zip_archive([("big.txt", b"A" * (2 * 1024 * 1024))])
    output, report = _extract(
        tmp_path,
        "bomb.zip",
        content,
        max_bytes=1024 * 1024,
        package_bytes=1024 * 1024,
    )

    assert report["status"] == "partial"
    assert report["stats"]["files"] == 0
    assert any(warning["code"] == "budget_exceeded" for warning in report["warnings"])
    with zipfile.ZipFile(output / "extracted.zip") as archive:
        assert archive.namelist() == []


def test_max_files_budget(tmp_path: Path) -> None:
    content = zip_archive([(f"f{index}.txt", b"x") for index in range(5)])
    _output, report = _extract(tmp_path, "many.zip", content, max_files=3)

    assert report["status"] == "partial"
    assert report["stats"]["packaged_files"] == 3
    assert any(warning["code"] == "budget_exceeded" for warning in report["warnings"])


def test_depth_limit(tmp_path: Path) -> None:
    content = tar_gz([("pkg", None, 0o040755), ("pkg/file.txt", b"data", 0o100644)])
    output, report = _extract(tmp_path, "nested.tar.gz", content, depth=1)

    assert report["status"] == "partial"
    assert any(warning["code"] == "depth_limit" for warning in report["warnings"])
    with zipfile.ZipFile(output / "extracted.zip") as archive:
        assert "nested.tar.d/pkg/file.txt" not in archive.namelist()


def test_corrupt_root_archive_fails(tmp_path: Path) -> None:
    source = tmp_path / "corrupt.gz"
    source.write_bytes(b"\x1f\x8b\x08\x00" + b"\x00" * 32)

    with pytest.raises(runner.FirmwareError, match="解压失败"):
        runner.FirmwareExtractor(source, tmp_path / "out", runner.Limits()).run()


def test_mbr_partition_detection(tmp_path: Path) -> None:
    _output, report = _extract(tmp_path, "disk.img", mbr_image([(0x83, 1, 4), (0x0C, 5, 3)]))

    assert report["status"] == "succeeded", report
    assert report["stats"]["partitions"] == 2
    assert [part["type"] for part in report["partitions"]] == ["Linux", "FAT32 (LBA)"]
    assert {node["path"] for node in report["tree"]} >= {
        "disk.img.part1",
        "disk.img.part2",
    }


def test_include_partitions_packages_slices(tmp_path: Path) -> None:
    output, report = _extract(
        tmp_path,
        "disk.img",
        mbr_image([(0x83, 1, 4)]),
        include_partitions=True,
    )

    assert report["partitions"][0]["size"] == 2048
    with zipfile.ZipFile(output / "extracted.zip") as archive:
        assert "disk.img.part1" in archive.namelist()


def test_squashfs_without_backend_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner.shutil, "which", lambda _name: None)
    _output, report = _extract(tmp_path, "rootfs.squashfs", b"hsqs" + b"\x00" * 2048)

    assert report["status"] == "partial"
    assert any(warning["code"] == "skipped" for warning in report["warnings"])
