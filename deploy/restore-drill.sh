#!/usr/bin/env bash
# 恢复演练（P1）：把 sqlite 备份还原到临时目录，校验数据库完整性与每个 blob 的 sha256。
# 用法：
#   deploy/restore-drill.sh                    # 使用最近一次本地备份
#   deploy/restore-drill.sh deploy/backups/<时间戳>
# 环境变量：
#   RESTORE_TARGET  恢复目标目录（默认 /tmp/nobady-restore-<随机>）
set -euo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
BACKUP_ROOT=${BACKUP_ROOT:-$REPO_ROOT/deploy/backups}

if [ $# -ge 1 ]; then
  BACKUP_DIR=$1
else
  BACKUP_DIR=$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d | sort | tail -n 1)
fi
[ -n "${BACKUP_DIR:-}" ] || { echo "没有可用备份，请先执行 deploy/backup.sh" >&2; exit 1; }
[ -f "$BACKUP_DIR/db.sqlite" ] || {
  echo "备份不是本地 sqlite 格式（缺少 db.sqlite）：$BACKUP_DIR" >&2
  exit 1
}

TARGET=${RESTORE_TARGET:-$(mktemp -d /tmp/nobady-restore-XXXXXX)}
mkdir -p "$TARGET/blobs"
cp "$BACKUP_DIR/db.sqlite" "$TARGET/db.sqlite"
tar xzf "$BACKUP_DIR/blobs.tar.gz" -C "$TARGET/blobs"

echo "[drill] backup=$BACKUP_DIR restore=$TARGET"
python3 - "$TARGET/db.sqlite" "$TARGET/blobs" <<'PY'
import hashlib
import sqlite3
import sys
from pathlib import Path

db_path = Path(sys.argv[1])
blob_root = Path(sys.argv[2])
conn = sqlite3.connect(db_path)

integrity = conn.execute("pragma integrity_check").fetchone()[0]
if integrity != "ok":
    raise SystemExit(f"[drill] FAIL: integrity_check={integrity}")

counts = {}
for table in (
    "jobs",
    "blobs",
    "lib_assets",
    "tags",
    "work_projects",
    "work_items",
    "kb_notes",
    "blog_posts",
    "blog_post_tags",
):
    try:
        counts[table] = conn.execute(f"select count(*) from {table}").fetchone()[0]
    except sqlite3.Error:
        counts[table] = None

checked = 0
missing = []
for sha256, storage_key in conn.execute("select sha256, storage_key from blobs"):
    path = blob_root / storage_key
    if not path.is_file():
        missing.append(str(storage_key))
        continue
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != sha256:
        raise SystemExit(f"[drill] FAIL: blob 校验失败 {storage_key}: {digest} != {sha256}")
    checked += 1

if missing:
    raise SystemExit(f"[drill] FAIL: 缺失 blob {missing[:3]}（共 {len(missing)} 个）")

print(f"[drill] integrity_check=ok counts={counts} blobs_verified={checked}")
print("[drill] PASS：数据库完整、blob 哈希全部一致")
PY

if [ -f "$BACKUP_DIR/blog-site.tar.gz" ]; then
  entries=$(tar tzf "$BACKUP_DIR/blog-site.tar.gz" | wc -l)
  echo "[drill] blog-site.tar.gz 可读，条目=$entries（静态站为派生数据，产物异常可用 POST /api/v1/blog/rebuild 重建）"
else
  echo "[drill] 未包含 blog-site.tar.gz（旧备份或静态站未生成，恢复后重建即可）"
fi

echo "[drill] 恢复目录保留在 $TARGET（可手动删除）"
