#!/usr/bin/env bash
# 备份脚本（P1）：本地 sqlite + 本地卷，或 Docker Compose 的 PostgreSQL + MinIO。
# 用法：
#   deploy/backup.sh                 # 自动选择模式，产物写入 deploy/backups/<UTC 时间戳>/
#   BACKUP_MODE=local deploy/backup.sh
#   BACKUP_MODE=compose deploy/backup.sh
# 环境变量：
#   NOBADY_DATABASE_URL / NOBADY_STORAGE_LOCAL_ROOT  本地模式数据源
#   SQLITE_BASE_DIR                                  sqlite 相对路径的基准目录（默认 backend/）
#   NOBADY_BLOG_DIST_DIR                             博客静态站目录（本地模式，默认 backend/var/blog-site）
#   BACKUP_ROOT                                      备份根目录（默认 deploy/backups）
#   POSTGRES_USER / POSTGRES_DB                                            compose 模式参数
#   NOBADY_MINIO_VOLUME / NOBADY_BLOG_VOLUME                               compose 模式卷名
#
# P2 说明：备份包含 P2 新表（pg_dump 全库 / sqlite 全库）与博客静态站产物
# （compose: blogdist 卷 → blog-site.tar.gz；本地: var/blog-site → blog-site.tar.gz）。
# 静态站是 blog_posts 的派生数据，产物损坏时可用 POST /api/v1/blog/rebuild 全量重建。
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
  BLOG_DIST=${NOBADY_BLOG_DIST_DIR:-./var/blog-site}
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
  case "$BLOG_DIST" in
    /*) ;;
    *) BLOG_DIST="$BASE_DIR/$BLOG_DIST" ;;
  esac

  [ -f "$DB_PATH" ] || { echo "找不到 sqlite 数据库：$DB_PATH" >&2; exit 1; }
  echo "[backup] sqlite=$DB_PATH blobs=$BLOB_ROOT blog=$BLOG_DIST"

  cp "$DB_PATH" "$DEST/db.sqlite"
  if [ -d "$BLOB_ROOT" ]; then
    tar czf "$DEST/blobs.tar.gz" -C "$BLOB_ROOT" .
  else
    mkdir -p "$DEST/empty-blobs"
    tar czf "$DEST/blobs.tar.gz" -C "$DEST/empty-blobs" .
    rmdir "$DEST/empty-blobs"
  fi
  FILES=(db.sqlite blobs.tar.gz)
  if [ -d "$BLOG_DIST" ]; then
    tar czf "$DEST/blog-site.tar.gz" -C "$BLOG_DIST" .
    FILES+=(blog-site.tar.gz)
  else
    echo "[backup] 未找到静态站目录 $BLOG_DIST，跳过 blog-site.tar.gz（恢复后可重建）"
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
    "kb_note_tags",
    "kb_note_assets",
    "blog_posts",
    "blog_post_tags",
):
    try:
        counts[table] = conn.execute(f"select count(*) from {table}").fetchone()[0]
    except sqlite3.Error:
        counts[table] = None
print(json.dumps({"tables": tables, "counts": counts}, ensure_ascii=False, indent=2))
PY

  (cd "$DEST" && sha256sum "${FILES[@]}" stats.json > SHA256SUMS)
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
  # 表行数快照（含 P2 表；pg_stat_user_tables 对 P1 库同样可用，方便升级前备份）
  "${COMPOSE[@]}" exec -T postgres psql \
    -U "${POSTGRES_USER:-nobady}" -d "${POSTGRES_DB:-nobady}" -At -F $'\t' \
    -c "select relname, n_live_tup from pg_stat_user_tables order by relname" \
    > "$DEST/stats.txt"
  docker run --rm \
    -v "${NOBADY_MINIO_VOLUME:-nobady_miniodata}:/data:ro" \
    -v "$DEST":/backup \
    alpine:3.20 tar czf /backup/minio-data.tar.gz -C /data .
  FILES=(postgres.sql minio-data.tar.gz stats.txt)
  BLOG_VOLUME=${NOBADY_BLOG_VOLUME:-nobady_blogdist}
  if docker volume inspect "$BLOG_VOLUME" >/dev/null 2>&1; then
    docker run --rm \
      -v "$BLOG_VOLUME:/data:ro" \
      -v "$DEST":/backup \
      alpine:3.20 tar czf /backup/blog-site.tar.gz -C /data .
    FILES+=(blog-site.tar.gz)
  else
    echo "[backup] 警告：未找到静态站卷 $BLOG_VOLUME，跳过 blog-site.tar.gz（恢复后可重建）" >&2
  fi
  (cd "$DEST" && sha256sum "${FILES[@]}" > SHA256SUMS)
  echo "[backup] 注意：主密钥与 deploy/.env 不随本备份保存，请离线单独保管"
fi

echo "[backup] 完成：$DEST"
ls -lh "$DEST"
