"""P3 固件提取测试用的合成样本构造器（不依赖 mksquashfs/binwalk）。"""

from __future__ import annotations

import gzip
import io
import struct
import tarfile
import zipfile


def cpio_newc(entries: list[tuple[str, bytes, int]]) -> bytes:
    """构造 CPIO newc（initramfs 常见格式）；entries 为 (name, data, mode)。"""
    output = bytearray()
    inode = 1

    def add(name: str, data: bytes, mode: int) -> None:
        nonlocal inode
        encoded = name.encode() + b"\x00"
        fields = [
            0o070701,
            inode,
            mode,
            0,
            0,
            1,
            0,
            len(data),
            0,
            0,
            0,
            0,
            len(encoded),
            0,
        ]
        header = b"070701" + b"".join(f"{value:08X}".encode() for value in fields[1:])
        assert len(header) == 110
        output.extend(header)
        output.extend(encoded)
        output.extend(b"\x00" * ((4 - ((110 + len(encoded)) % 4)) % 4))
        output.extend(data)
        output.extend(b"\x00" * ((4 - (len(data) % 4)) % 4))
        inode += 1

    for name, data, mode in entries:
        add(name, data, mode)
    add("TRAILER!!!", b"", 0)
    return bytes(output)


def initramfs_gzip() -> bytes:
    return gzip.compress(
        cpio_newc(
            [
                ("rootfs", b"", 0o040755),
                ("rootfs/etc", b"", 0o040755),
                ("rootfs/etc/passwd", b"root:x:0:0:root:/root:/bin/sh\n", 0o100644),
                ("rootfs/bin", b"", 0o040755),
                ("rootfs/bin/busybox", b"\x7fELF\x02\x01\x01" + b"\x00" * 57, 0o100755),
            ]
        )
    )


def tar_gz(entries: list[tuple[str, bytes | None, int]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data, mode in entries:
            info = tarfile.TarInfo(name)
            info.mode = mode
            if data is None:
                info.type = tarfile.DIRTYPE
                info.size = 0
                archive.addfile(info)
            else:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def zip_archive(entries: list[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return buffer.getvalue()


def zip_with_symlink(name: str, target: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        info = zipfile.ZipInfo(name)
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        archive.writestr(info, target)
    return buffer.getvalue()


def mbr_image(partitions: list[tuple[int, int, int]]) -> bytes:
    """构造 MBR 镜像；partitions 为 (type, lba, sectors)。"""
    image = bytearray(8192)
    image[510:512] = b"\x55\xaa"
    for index, (part_type, lba, sectors) in enumerate(partitions[:4]):
        offset = 446 + index * 16
        image[offset] = 0
        image[offset + 4] = part_type
        struct.pack_into("<I", image, offset + 8, lba)
        struct.pack_into("<I", image, offset + 12, sectors)
    return bytes(image)
