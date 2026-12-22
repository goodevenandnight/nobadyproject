#!/usr/bin/env python3
"""文件转换 runner：Pandoc + LibreOffice headless 的最小集合。

用法：convert-tool <输入文件> <输出目录> <目标格式>
目标格式：pdf / docx / md / html / txt / epub（默认 pdf）

安全说明：本脚本只做格式转换，不访问网络、不连数据库；由 worker 在一次性容器
（或本地 local 执行器）内调用，超时与资源上限由 manifest 的 resources 约束。
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TARGETS = ("pdf", "docx", "md", "html", "txt", "epub")
TARGET_EXT = {
    "pdf": ".pdf",
    "docx": ".docx",
    "md": ".md",
    "html": ".html",
    "txt": ".txt",
    "epub": ".epub",
}
OFFICE_INPUTS = {
    ".doc",
    ".docx",
    ".odt",
    ".rtf",
    ".ppt",
    ".pptx",
    ".odp",
    ".xls",
    ".xlsx",
    ".ods",
    ".csv",
}
LEGACY_OFFICE = {".doc", ".ppt", ".xls"}
PANDOC_INPUTS = {
    ".md",
    ".markdown",
    ".html",
    ".htm",
    ".txt",
    ".rst",
    ".org",
    ".tex",
    ".epub",
    ".docx",
    ".odt",
    ".rtf",
}
PANDOC_TARGETS = {"docx", "md", "html", "txt", "epub"}


class ConvertError(RuntimeError):
    pass


def _run(cmd: list[str], *, env: dict[str, str] | None = None) -> None:
    print(f"+ {' '.join(cmd)}", flush=True)
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        check=False,
        text=True,
    )
    if proc.stdout.strip():
        print(proc.stdout.strip(), flush=True)
    if proc.stderr.strip():
        print(proc.stderr.strip(), file=sys.stderr, flush=True)
    if proc.returncode != 0:
        raise ConvertError(f"命令失败（退出码 {proc.returncode}）：{cmd[0]}")


def _soffice_convert(src: Path, out_dir: Path, target: str) -> Path:
    binary = shutil.which("soffice") or shutil.which("libreoffice")
    if binary is None:
        raise ConvertError("未找到 LibreOffice（soffice），无法执行该转换")
    profile = tempfile.mkdtemp(prefix="lo-profile-")
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": tempfile.mkdtemp(prefix="lo-home-"),
        "LANG": "C.UTF-8",
    }
    try:
        _run(
            [
                binary,
                "--headless",
                "--norestore",
                "--invisible",
                "--nologo",
                "--nodefault",
                "--nolockcheck",
                f"-env:UserInstallation=file://{profile}",
                "--convert-to",
                target,
                "--outdir",
                str(out_dir),
                str(src),
            ],
            env=env,
        )
    finally:
        shutil.rmtree(profile, ignore_errors=True)
        shutil.rmtree(env["HOME"], ignore_errors=True)

    expected = out_dir / f"{src.stem}{TARGET_EXT[target]}"
    if expected.is_file():
        return expected
    produced = sorted(out_dir.glob(f"*.{target}"))
    if produced:
        produced[0].replace(expected)
        return expected
    raise ConvertError(f"LibreOffice 未产出 {target} 文件：{src.name}")


def _pandoc_convert(src: Path, desired: Path, target: str) -> None:
    binary = shutil.which("pandoc")
    if binary is None:
        raise ConvertError("未找到 Pandoc，无法执行该转换")
    cmd = [binary, str(src)]
    if target == "md":
        cmd += ["-t", "gfm"]
    elif target == "txt":
        cmd += ["-t", "plain"]
    elif target == "html":
        cmd += ["-s", "--metadata", f"title={src.stem}"]
    cmd += ["-o", str(desired)]
    _run(cmd)


def _pdf_from_text(src: Path, desired: Path) -> None:
    """文本类输入先由 Pandoc 转 HTML，再交给 LibreOffice 渲染 PDF（无需 LaTeX）。"""
    work = Path(tempfile.mkdtemp(prefix="convert-"))
    try:
        html = work / f"{src.stem}.html"
        _pandoc_convert(src, html, "html")
        produced = _soffice_convert(html, work, "pdf")
        produced.replace(desired)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def convert(src: Path, out_dir: Path, target: str) -> Path:
    suffix = src.suffix.lower()
    desired = out_dir / f"{src.stem}{TARGET_EXT[target]}"
    if desired.resolve() == src.resolve():
        raise ConvertError("源文件与目标格式相同，无需转换")

    if target == "pdf":
        if suffix in LEGACY_OFFICE or suffix in OFFICE_INPUTS:
            _soffice_convert(src, out_dir, "pdf")
        elif suffix in PANDOC_INPUTS:
            _pdf_from_text(src, desired)
        else:
            raise ConvertError(f"不支持的源格式：{suffix or '无扩展名'}")
    elif target in PANDOC_TARGETS:
        if suffix in LEGACY_OFFICE:
            raise ConvertError("doc/xls/ppt 等旧格式请先转为 PDF 或 docx")
        if suffix not in PANDOC_INPUTS and suffix not in OFFICE_INPUTS:
            raise ConvertError(f"不支持的源格式：{suffix or '无扩展名'}")
        _pandoc_convert(src, desired, target)
    else:
        raise ConvertError(f"不支持的目标格式：{target}")

    if not desired.is_file() or desired.stat().st_size == 0:
        raise ConvertError("转换结束但没有产出有效文件")
    return desired


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="文件转换：Pandoc + LibreOffice")
    parser.add_argument("src", help="输入文件")
    parser.add_argument("out_dir", help="输出目录")
    parser.add_argument("target", choices=TARGETS, nargs="?", default="pdf")
    args = parser.parse_args(argv[1:])

    src = Path(args.src)
    out_dir = Path(args.out_dir)
    if not src.is_file():
        print(f"输入不是文件：{src}", file=sys.stderr)
        return 2
    if src.stat().st_size == 0:
        print("输入文件为空", file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        produced = convert(src, out_dir, args.target)
    except ConvertError as exc:
        print(f"转换失败：{exc}", file=sys.stderr)
        return 1
    print(f"已生成：{produced.name}（{produced.stat().st_size} 字节）", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
