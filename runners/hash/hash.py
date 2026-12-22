#!/usr/bin/env python3
"""示例工具：计算输入文件的哈希。

用法：hash-tool <输入文件> <输出目录> [all|sha256|sha1|md5]
产物：result.json（结构化结果）、hashes.txt（纯文本）
"""

import hashlib
import json
import sys
from pathlib import Path

CHUNK = 1024 * 1024
SUPPORTED = ("sha256", "sha1", "md5")


def digest_file(path: Path, algorithms: list[str]) -> dict[str, str]:
    hashers = {name: hashlib.new(name) for name in algorithms}
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            for hasher in hashers.values():
                hasher.update(chunk)
    return {name: hasher.hexdigest() for name, hasher in hashers.items()}


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("用法: hash-tool <输入文件> <输出目录> [all|sha256|sha1|md5]", file=sys.stderr)
        return 2

    src = Path(argv[1])
    out_dir = Path(argv[2])
    mode = argv[3] if len(argv) > 3 else "all"

    if mode != "all" and mode not in SUPPORTED:
        print(f"不支持的算法: {mode}", file=sys.stderr)
        return 2
    if not src.is_file():
        print(f"输入不是文件: {src}", file=sys.stderr)
        return 2

    algorithms = list(SUPPORTED) if mode == "all" else [mode]
    hashes = digest_file(src, algorithms)
    result = {
        "file": src.name,
        "size": src.stat().st_size,
        "algorithms": algorithms,
        "hashes": hashes,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "hashes.txt").write_text(
        "\n".join(f"{name}: {value}" for name, value in hashes.items()) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
