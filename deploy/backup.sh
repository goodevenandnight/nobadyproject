#!/usr/bin/env bash
# 备份脚本（P1）：本地 sqlite + 本地卷，或 Docker Compose 的 PostgreSQL + MinIO。
# 用法：
#   deploy/backup.sh                 # 自动选择模式，产物写入 deploy/backups/<UTC 时间戳>/
#   BACKUP_MODE=local deploy/backup.sh
#   BACKUP_MODE=compose deploy/backup.sh
# 环境变量：
#   NOBADY_DATABASE_URL / NOBADY_STORAGE_LOCAL_ROOT  本地模式数据源
#   SQLITE_BASE_DIR                                  sqlite 相对路径的基准目录（默认 backend/）
#   BACKUP_ROOT                                      备份根目录（默认 deploy/backups）
#   POSTGRES_USER / POSTGRES_DB / NOBADY_MINIO_VOLUME  compose 模式参数
#
# P2 说明：博客静态站（NOBADY_BLOG_DIST_DIR，默认 backend/var/blog-site）不入备份。
# 它是 blog_posts 的派生数据，恢复后调用 POST /api/v1/blog/rebuild 即可全量重建。
set -euo pipefail

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
BACKUP_ROOT=${BACKUP_ROOT:-$REPO_ROOT/deploy/backups}
BACKUP_MODE=${BACKUP_MODE:-auto}
TS=$(date -u +%Y%m%dT%H%M%SZ)
DEST="$BACKUP_ROOT/$TS"

mkdir -p "$DEST"

if [ "$BACKUP_MODE" = "auto" ]; then
  if command -v docker >/dev/null 2>&1 \
    && (cd "$REPO_ROOT/deploy" && docker compose ps --status running postgres 2>/dev/null | grep -q postgres); then
    BACKUP_MODE=compose
  else
    BACKUP_MODE=local
  fi
fi
echo "[backup] mode=$BACKUP_MODE dest=$DEST"

if [ "$BACKUP_MODE" = "local" ]; then
  DB_URL=${NOBADY_DATABASE_URL:-sqlite+aiosqlite:///./var/nobady.db}
  BLOB_ROOT=${NOBADY_STORAGE_LOCAL_ROOT:-./var/blobs}
  BASE_DIR=${SQLITE_BASE_DIR:-$REPO_ROOT/backend}

  DB_PATH=$(python3 - "$DB_URL" <<'PY'
import sys

url = sys.argv[1]
path = url.split("///", 1)[-1]
print(path)
PY
)
  case "$DB_PATH" in
    /*) ;;
    *) DB_PATH="$BASE_DIR/$DB_PATH" ;;
  esac
  case "$BLOB_ROOT" in
    /*) ;;
    *) BLOB_ROOT="$BASE_DIR/$BLOB_ROOT" ;;
  esac

  [ -f "$DB_PATH" ] || { echo "找不到 sqlite 数据库：$DB_PATH" >&2; exit 1; }
  echo "[backup] sqlite=$DB_PATH blobs=$BLOB_ROOT"

  cp "$DB_PATH" "$DEST/db.sqlite"
  if [ -d "$BLOB_ROOT" ]; then
    tar czf "$DEST/blobs.tar.gz" -C "$BLOB_ROOT" .
  else
    mkdir -p "$DEST/empty-blobs"
    tar czf "$DEST/blobs.tar.gz" -C "$DEST/empty-blobs" .
    rmdir "$DEST/empty-blobs"
  fi

  python3 - "$DB_PATH" > "$DEST/stats.json" <<'PY'
import json
import sqlite3
import sys

conn = sqlite3.connect(sys.argv[1])
tables = [row[0] for row in conn.execute(
    "select name from sqlite_master where type='table' order by name"
)]
counts = {}
for table in (
    "jobs",
    "blobs",
    "lib_assets",
    "tags",
    "audit_events",
    "work_projects",
    "work_items",
    "work_links",
    "work_logs",
    "kb_notes",
    "kb_links",
    "blog_posts",
):
    try:
        counts[table] = conn.execute(f"select count(*) from {table}").fetchone()[0]
    except sqlite3.Error:
        counts[table] = None
print(json.dumps({"tables": tables, "counts": counts}, ensure_ascii=False, indent=2))
PY

  (cd "$DEST" && sha256sum db.sqlite blobs.tar.gz stats.json > SHA256SUMS)
else
  cd "$REPO_ROOT/deploy"
  if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    . ./.env
    set +a
  fi
  COMPOSE=(docker compose -f "$REPO_ROOT/deploy/docker-compose.yml")
  "${COMPOSE[@]}" exec -T postgres pg_dump \
    -U "${POSTGRES_USER:-nobady}" "${POSTGRES_DB:-nobady}" > "$DEST/postgres.sql"
  docker run --rm \
    -v "${NOBADY_MINIO_VOLUME:-nobady_miniodata}:/data:ro" \
    -v "$DEST":/backup \
    alpine:3.20 tar czf /backup/minio-data.tar.gz -C /data .
  (cd "$DEST" && sha256sum postgres.sql minio-data.tar.gz > SHA256SUMS)
  echo "[backup] 注意：主密钥与 deploy/.env 不随本备份保存，请离线单独保管"
fi

echo "[backup] 完成：$DEST"
ls -lh "$DEST"
