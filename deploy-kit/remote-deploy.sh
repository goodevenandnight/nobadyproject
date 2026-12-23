#!/usr/bin/env bash
# nobady 目标机部署脚本（Ubuntu / Debian，root 运行）
#
# 用法（推荐由 deploy.sh / deploy.ps1 上传后执行）：
#   sudo bash /tmp/nobady-remote-deploy.sh
#
# 脚本可重复执行：保留已有 deploy/.env 与数据卷，只更新代码、配置、镜像和容器。
# 不写入任何密码：sudo 密码由入口脚本通过 ssh -t 交给终端输入。
set -Eeuo pipefail

# ---------- 可覆盖配置（通过环境变量） ----------
APP_DOMAIN=${APP_DOMAIN:-10.0.2.199}
REPO_URL=${REPO_URL:-https://github.com/goodevenandnight/nobadyproject.git}
BRANCH=${BRANCH:-main}
BASE_DIR=${BASE_DIR:-/opt/nobady}
JOB_ROOT=${JOB_ROOT:-/var/lib/nobady/jobs}
FRONTEND_PORT=3000
BACKEND_PORT=8000

APP_DIR="$BASE_DIR/app"
BACKUP_DIR="$BASE_DIR/backups"
LOG_DIR="$BASE_DIR/logs"
ENV_FILE="$APP_DIR/deploy/.env"
OVERRIDE_FILE="$APP_DIR/deploy/docker-compose.override.yml"
TS=$(date -u +%Y%m%dT%H%M%SZ)
LOG_FILE="$LOG_DIR/deploy-$TS.log"

log() { printf '[deploy] %s\n' "$*"; }
warn() { printf '[deploy][警告] %s\n' "$*" >&2; }
die() { printf '[deploy][错误] %s\n' "$*" >&2; exit 1; }

on_error() {
  local code=$?
  printf '[deploy][错误] 第 %s 行执行失败（退出码 %s）。完整日志：%s\n' \
    "${BASH_LINENO[0]:-?}" "$code" "$LOG_FILE" >&2
}
trap on_error ERR

# 非 root 时自动提权；ssh -t 已分配终端，sudo 可正常提示密码
if [ "$(id -u)" -ne 0 ]; then
  log "需要 root 权限，尝试通过 sudo 重新执行..."
  exec sudo -E bash "$0" "$@"
fi

mkdir -p "$LOG_DIR"
chmod 750 "$LOG_DIR" 2>/dev/null || true
# 终端与日志同时输出；管理员密码单独写入 /dev/tty，避免落盘
exec > >(tee -a "$LOG_FILE") 2>&1

log "开始部署 nobady（时间 $TS）"
log "日志文件：$LOG_FILE"

# ---------- 基础环境 ----------
[ -r /etc/os-release ] || die "无法读取 /etc/os-release，仅支持 Ubuntu/Debian"
# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}" in
  ubuntu|debian) log "操作系统：${PRETTY_NAME:-$ID}" ;;
  *) die "仅支持 Ubuntu/Debian，当前为 ${PRETTY_NAME:-$ID}" ;;
esac

ensure_pkg() {
  local cmd=$1 pkg=$2
  if ! command -v "$cmd" >/dev/null 2>&1; then
    log "安装依赖：$pkg"
    apt-get update -y
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$pkg"
  fi
}
ensure_pkg curl curl
ensure_pkg git git
ensure_pkg openssl openssl

if [ ! -d /etc/ssl/certs ]; then
  log "安装 ca-certificates"
  apt-get update -y
  DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates
fi

# ---------- Docker Engine + Compose 插件 ----------
install_docker() {
  local script=/tmp/nobady-get-docker.sh
  log "未检测到 Docker，开始安装 Docker Engine（get.docker.com）"
  curl -fsSL https://get.docker.com -o "$script"
  if ! sh "$script" --mirror Aliyun; then
    warn "阿里云镜像安装失败，改用官方源重试"
    sh "$script"
  fi
}

if ! command -v docker >/dev/null 2>&1; then
  install_docker
fi
systemctl enable --now docker >/dev/null 2>&1 || true

compose_ok() { docker compose version >/dev/null 2>&1; }

if ! compose_ok; then
  log "安装 Docker Compose 插件"
  apt-get update -y
  DEBIAN_FRONTEND=noninteractive apt-get install -y docker-compose-plugin || \
    DEBIAN_FRONTEND=noninteractive apt-get install -y docker-compose-v2 || true
fi

if ! compose_ok; then
  case "$(uname -m)" in
    x86_64) compose_arch=x86_64 ;;
    aarch64|arm64) compose_arch=aarch64 ;;
    *) die "不支持的 CPU 架构：$(uname -m)" ;;
  esac
  log "从 GitHub 下载 Compose 插件二进制（$compose_arch）"
  mkdir -p /usr/local/lib/docker/cli-plugins
  curl -fSL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$compose_arch" \
    -o /usr/local/lib/docker/cli-plugins/docker-compose
  chmod 0755 /usr/local/lib/docker/cli-plugins/docker-compose
fi

compose_ok || die "Docker Compose 插件安装失败，请手动安装 docker-compose-plugin 后重试"

docker_ready=0
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if docker info >/dev/null 2>&1; then
    docker_ready=1
    break
  fi
  sleep 3
done
[ "$docker_ready" -eq 1 ] || die "Docker 守护进程不可用，请检查：systemctl status docker"

# ---------- 目录 ----------
log "创建目录：$APP_DIR / $BACKUP_DIR / $LOG_DIR / $JOB_ROOT"
mkdir -p "$APP_DIR" "$BACKUP_DIR" "$LOG_DIR" "$JOB_ROOT"
chmod 755 "$BASE_DIR" "$APP_DIR" 2>/dev/null || true
chmod 750 "$BACKUP_DIR" "$LOG_DIR" 2>/dev/null || true
chmod 755 "$JOB_ROOT" 2>/dev/null || true

# ---------- 代码：克隆或更新 ----------
if ! git config --global --get-all safe.directory 2>/dev/null | grep -Fqx "$APP_DIR"; then
  git config --global --add safe.directory "$APP_DIR" 2>/dev/null || true
fi

PREV_COMMIT=""
if [ -d "$APP_DIR/.git" ]; then
  PREV_COMMIT=$(git -C "$APP_DIR" rev-parse --short HEAD 2>/dev/null || true)
  if [ -n "$PREV_COMMIT" ]; then
    printf '%s %s\n' "$TS" "$PREV_COMMIT" >> "$BACKUP_DIR/releases.log"
  fi
  log "更新代码：$REPO_URL（$BRANCH），当前版本 ${PREV_COMMIT:-unknown}"
  git -C "$APP_DIR" remote set-url origin "$REPO_URL"
  git -C "$APP_DIR" fetch --prune origin "$BRANCH"
  # 强制与远端一致：部署机上的代码不做本地修改；deploy/.env 与 override 是未跟踪文件，会保留
  git -C "$APP_DIR" checkout -B "$BRANCH" "origin/$BRANCH"
else
  if [ -n "$(find "$APP_DIR" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]; then
    die "$APP_DIR 已存在且不是 Git 仓库，请先备份并清空该目录后重试"
  fi
  log "克隆代码：$REPO_URL（$BRANCH）"
  git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi

CURRENT_COMMIT=$(git -C "$APP_DIR" rev-parse --short HEAD)
log "代码就绪：$CURRENT_COMMIT"

APP_VERSION=${APP_VERSION:-}
if [ -z "$APP_VERSION" ]; then
  APP_VERSION=$(sed -n 's/^[[:space:]]*version: str = "\([^"]*\)".*/\1/p' \
    "$APP_DIR/backend/app/config.py" 2>/dev/null | head -n 1)
  APP_VERSION=${APP_VERSION:-0.2.0}
fi

# ---------- deploy/.env ----------
# 安全闸：有旧数据卷但 .env 丢失时，重新生成密钥会让 Postgres/MinIO 无法认证
if [ ! -f "$ENV_FILE" ] && [ "${ALLOW_NEW_ENV:-0}" != "1" ]; then
  for vol in nobady_pgdata nobady_miniodata; do
    if docker volume inspect "$vol" >/dev/null 2>&1; then
      die "检测到已有数据卷 $vol，但 $ENV_FILE 不存在。请先从备份恢复 deploy/.env；若确认旧数据可丢弃，设置 ALLOW_NEW_ENV=1 后重新执行"
    fi
  done
fi

gen_hex() { openssl rand -hex "$1"; }

get_env() {
  [ -f "$ENV_FILE" ] || return 0
  grep -m 1 "^$1=" "$ENV_FILE" | cut -d= -f2- || true
}

set_env() {
  local key=$1 value=$2 tmp
  # 含空格的值加双引号，保证 deploy/backup.sh 能安全 source .env
  case "$value" in
    *[[:space:]]*)
      case "$value" in
        \"*\"|\'*\') ;;
        *)
          value=${value//\\/\\\\}
          value=${value//\"/\\\"}
          value="\"$value\""
          ;;
      esac
      ;;
  esac
  tmp=$(mktemp)
  if [ -f "$ENV_FILE" ]; then
    grep -v "^${key}=" "$ENV_FILE" > "$tmp" || true
  fi
  printf '%s=%s\n' "$key" "$value" >> "$tmp"
  cat "$tmp" > "$ENV_FILE"
  rm -f "$tmp"
}

ensure_default() {
  local key=$1 value=$2
  [ -n "$(get_env "$key")" ] || set_env "$key" "$value"
}

ensure_secret() {
  local key=$1 bytes=$2 value
  value=$(get_env "$key")
  case "$value" in
    ""|change-me*|*change-me*) set_env "$key" "$(gen_hex "$bytes")" ;;
  esac
}

if [ ! -f "$ENV_FILE" ]; then
  log "生成 deploy/.env（随机密钥，权限 600）"
  mkdir -p "$(dirname "$ENV_FILE")"
  (
    umask 077
    cat > "$ENV_FILE" <<EOF
# 由 nobady 部署包自动生成：$TS
# 本文件包含密钥，权限必须为 600；不要提交 Git，不要发到聊天工具
POSTGRES_USER=nobady
POSTGRES_PASSWORD=$(gen_hex 24)
POSTGRES_DB=nobady
MINIO_ROOT_USER=nobadyadmin
MINIO_ROOT_PASSWORD=$(gen_hex 24)
NOBADY_S3_BUCKET=nobady
NOBADY_S3_PUBLIC_ENDPOINT_URL=
NOBADY_SECRET_KEY=$(gen_hex 48)
NOBADY_ADMIN_USERNAME=admin
NOBADY_ADMIN_PASSWORD=$(gen_hex 16)
NOBADY_COOKIE_SECURE=false
NOBADY_MAX_PREVIEW_BYTES=20971520
NOBADY_MAX_UPLOAD_BYTES=104857600
NOBADY_KEEP_JOB_DIRS=false
NOBADY_VERSION=$APP_VERSION
NOBADY_JOB_ROOT=$JOB_ROOT
APP_DOMAIN=$APP_DOMAIN
DOCKER_GID=999
BLOG_DOMAIN=blog.example.com
NOBADY_BLOG_ENABLED=true
NOBADY_BLOG_BASE_URL=
NOBADY_TIMEZONE=Asia/Shanghai
NOBADY_BLOG_SITE_TITLE=Nobady Blog
NOBADY_BLOG_SITE_DESCRIPTION=
NOBADY_BLOG_AUTHOR=
NOBADY_BLOG_ABOUT_MD=
EOF
  )
fi
chmod 600 "$ENV_FILE"

# 已有 .env：只补缺失/占位值，保留已生成密钥（否则数据库、MinIO 会因密码变化失联）
ensure_secret POSTGRES_PASSWORD 24
ensure_secret MINIO_ROOT_PASSWORD 24
ensure_secret NOBADY_SECRET_KEY 48
ensure_secret NOBADY_ADMIN_PASSWORD 16

ensure_default POSTGRES_USER nobady
ensure_default POSTGRES_DB nobady
ensure_default MINIO_ROOT_USER nobadyadmin
ensure_default NOBADY_S3_BUCKET nobady
ensure_default NOBADY_ADMIN_USERNAME admin
ensure_default NOBADY_MAX_PREVIEW_BYTES 20971520
ensure_default NOBADY_MAX_UPLOAD_BYTES 104857600
ensure_default NOBADY_KEEP_JOB_DIRS false
ensure_default NOBADY_TIMEZONE Asia/Shanghai
ensure_default NOBADY_BLOG_ENABLED true
ensure_default NOBADY_BLOG_SITE_TITLE "Nobady Blog"
ensure_default BLOG_DOMAIN blog.example.com

# 博客文本字段可能含空格；统一补引号，避免 backup.sh source .env 时被拆成命令
normalize_text_env() {
  local key=$1 value
  value=$(get_env "$key")
  [ -n "$value" ] || return 0
  case "$value" in
    \"*\"|\'*\') ;;
    *) set_env "$key" "$value" ;;
  esac
}
normalize_text_env NOBADY_BLOG_SITE_TITLE
normalize_text_env NOBADY_BLOG_SITE_DESCRIPTION
normalize_text_env NOBADY_BLOG_AUTHOR
normalize_text_env NOBADY_BLOG_ABOUT_MD

# Docker socket 的 gid 才是 worker 需要加入的组
if [ -S /var/run/docker.sock ]; then
  DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)
else
  DOCKER_GID=$(getent group docker 2>/dev/null | cut -d: -f3 || true)
fi
case "${DOCKER_GID:-}" in
  ''|*[!0-9]*) die "无法识别 Docker socket 的 gid" ;;
esac

# 本次部署强制项（内网 HTTP，无域名）
set_env APP_DOMAIN "$APP_DOMAIN"
set_env NOBADY_COOKIE_SECURE false
set_env NOBADY_EXECUTOR docker
set_env NOBADY_JOB_ROOT "$JOB_ROOT"
set_env DOCKER_GID "$DOCKER_GID"
set_env NOBADY_VERSION "$APP_VERSION"
chmod 600 "$ENV_FILE"

log "配置项：APP_DOMAIN=$APP_DOMAIN COOKIE_SECURE=false EXECUTOR=docker DOCKER_GID=$DOCKER_GID VERSION=$APP_VERSION"

# ---------- 端口覆盖：frontend 对外，backend 仅本机 ----------
# 基础 compose 将 3000/8000 都绑在 127.0.0.1；这里用 override 只放开 3000。
# ports 在 compose 合并时是追加语义，需用 !override（Compose >= 2.24.4）替换基础值。
COMPOSE_VERSION=$(docker compose version --short 2>/dev/null | head -n 1 || true)
COMPOSE_VERSION=${COMPOSE_VERSION:-0}
log "Docker Compose 版本：$COMPOSE_VERSION"

version_ge() {
  local actual=${1#v} required=${2#v}
  local -a av bv
  local i x y
  IFS=. read -r -a av <<< "$actual"
  IFS=. read -r -a bv <<< "$required"
  for i in 0 1 2; do
    x=${av[$i]:-0}
    y=${bv[$i]:-0}
    x=${x%%[!0-9]*}
    y=${y%%[!0-9]*}
    x=${x:-0}
    y=${y:-0}
    if [ "$x" -gt "$y" ]; then
      return 0
    fi
    if [ "$x" -lt "$y" ]; then
      return 1
    fi
  done
  return 0
}

if version_ge "$COMPOSE_VERSION" 2.24.4; then
  cat > "$OVERRIDE_FILE" <<'YAML'
# 由 remote-deploy.sh 生成，请勿手工修改（每次部署会重写）
# frontend 对局域网开放；backend 仅宿主本机；Postgres/Redis/MinIO 不新增任何端口映射
services:
  frontend:
    ports: !override
      - "0.0.0.0:3000:3000"
  backend:
    ports: !override
      - "127.0.0.1:8000:8000"
YAML
  log "已生成 docker-compose.override.yml（!override 写法）"
else
  warn "Compose $COMPOSE_VERSION 不支持 !override，改用兼容写法：直接修正 docker-compose.yml 的 frontend 绑定"
  cat > "$OVERRIDE_FILE" <<'YAML'
# Compose < 2.24.4 兼容模式：不支持 !override。
# frontend 的端口绑定已由 remote-deploy.sh 改为 0.0.0.0:3000（基础 compose 文件），
# 本文件只留标记，保证再次部署时能识别兼容模式。
services:
  frontend:
    labels:
      nobady.deploy.port-mode: compat
YAML
  sed -i 's|"127.0.0.1:3000:3000"|"0.0.0.0:3000:3000"|' "$APP_DIR/deploy/docker-compose.yml"
  if ! grep -q '"0.0.0.0:3000:3000"' "$APP_DIR/deploy/docker-compose.yml"; then
    die "兼容写法失败：请将 $APP_DIR/deploy/docker-compose.yml 中 frontend 的端口改为 \"0.0.0.0:3000:3000\"，或升级 Compose 到 2.24.4+"
  fi
fi

if ! ( cd "$APP_DIR/deploy" || exit 1; docker compose config -q ); then
  die "Compose 配置校验失败，请在目标机执行：cd $APP_DIR/deploy && docker compose config"
fi
log "Compose 配置校验通过"

# ---------- 升级前自动备份（仅已有部署） ----------
if [ -n "$PREV_COMMIT" ] && [ -f "$ENV_FILE" ] \
  && ( cd "$APP_DIR/deploy" || exit 1; docker compose ps postgres 2>/dev/null | grep -q 'Up' ); then
  log "检测到已有部署，升级前备份数据库与对象存储到 $BACKUP_DIR"
  if ! ( cd "$APP_DIR/deploy" || exit 1; BACKUP_MODE=compose BACKUP_ROOT="$BACKUP_DIR" bash ./backup.sh ); then
    warn "自动备份失败，继续部署；请尽快手动执行 deploy/backup.sh 检查"
  fi
fi

# ---------- 构建与启动 ----------
log "构建 runner 镜像：runner-hash、runner-convert（首次较慢）"
if ! ( cd "$APP_DIR/deploy" || exit 1; docker compose --profile runners build runner-hash runner-convert ); then
  die "runner 镜像构建失败；检查网络、磁盘空间后重试"
fi

log "启动/更新服务（首次会构建 backend/frontend，耗时较长，请勿中断）"
if ! ( cd "$APP_DIR/deploy" || exit 1; docker compose up -d --build --remove-orphans ); then
  die "docker compose up 失败；查看：cd $APP_DIR/deploy && docker compose ps && docker compose logs --tail=100"
fi

# ---------- 健康检查 ----------
wait_for_http() {
  local url=$1 label=$2 timeout=${3:-300}
  local waited=0
  while [ "$waited" -lt "$timeout" ]; do
    if curl -fsS --max-time 5 "$url" >/dev/null 2>&1; then
      log "$label 就绪（等待 ${waited}s）"
      return 0
    fi
    sleep 3
    waited=$((waited + 3))
    if [ $((waited % 30)) -eq 0 ]; then
      log "等待 $label ... ${waited}s"
    fi
  done
  return 1
}

if ! wait_for_http "http://127.0.0.1:$BACKEND_PORT/api/v1/health" "backend /health" 360; then
  ( cd "$APP_DIR/deploy" || exit 1; docker compose ps ) || true
  ( cd "$APP_DIR/deploy" || exit 1; docker compose logs --tail=100 backend worker ) || true
  die "后端健康检查超时；查看日志：cd $APP_DIR/deploy && docker compose logs -f backend worker"
fi

if ! wait_for_http "http://127.0.0.1:$BACKEND_PORT/api/v1/health/ready" "backend /health/ready" 360; then
  ( cd "$APP_DIR/deploy" || exit 1; docker compose logs --tail=100 backend postgres minio redis ) || true
  die "后端 readiness 超时（数据库/对象存储未就绪）"
fi

if ! wait_for_http "http://127.0.0.1:$FRONTEND_PORT/login" "frontend /login" 180; then
  ( cd "$APP_DIR/deploy" || exit 1; docker compose logs --tail=100 frontend ) || true
  die "前端健康检查超时"
fi

HEALTH_JSON=$(curl -fsS "http://127.0.0.1:$BACKEND_PORT/api/v1/health" || true)
READY_JSON=$(curl -fsS "http://127.0.0.1:$BACKEND_PORT/api/v1/health/ready" || true)
log "health=$HEALTH_JSON"
log "ready=$READY_JSON"
case "$HEALTH_JSON" in
  *"\"version\":\"$APP_VERSION\""*) ;;
  *) warn "健康检查返回的版本不是 $APP_VERSION，请核对 NOBADY_VERSION 与镜像版本" ;;
esac

# 端口暴露自检：数据库/缓存/对象存储不应出现在 0.0.0.0
PORTS_SNAPSHOT=$(docker ps --filter "label=com.docker.compose.project=nobady" \
  --format '{{.Names}} {{.Ports}}' 2>/dev/null || true)
if printf '%s\n' "$PORTS_SNAPSHOT" | grep -Eq '(0\.0\.0\.0|\[::\]):(5432|6379|9000|9001)'; then
  warn "检测到数据库/缓存/对象存储端口监听在 0.0.0.0，请立即检查 compose 配置"
fi

# ---------- 输出 ----------
ADMIN_USER=$(get_env NOBADY_ADMIN_USERNAME)
ADMIN_PASS=$(get_env NOBADY_ADMIN_PASSWORD)

cat <<EOF

============================================================
 nobady 部署完成
------------------------------------------------------------
 访问地址      : http://$APP_DOMAIN:$FRONTEND_PORT
 管理员账号    : $ADMIN_USER
 代码目录      : $APP_DIR（$CURRENT_COMMIT）
 备份目录      : $BACKUP_DIR
 部署日志      : $LOG_FILE
 任务目录      : $JOB_ROOT
 本机自测      : curl -fsS http://127.0.0.1:$BACKEND_PORT/api/v1/health/ready
 容器状态      : cd $APP_DIR/deploy && docker compose ps
------------------------------------------------------------
 管理员密码    : 见下一行（只输出到终端，不写入日志）
============================================================

EOF

# 密码绕过 tee，避免写入日志文件
if [ -t 0 ]; then
  printf ' 管理员密码    : %s\n\n' "$ADMIN_PASS" > /dev/tty
else
  printf ' 管理员密码    : %s\n\n' "$ADMIN_PASS"
fi

cat <<EOF
说明：
- 当前为内网 HTTP 访问，NOBADY_COOKIE_SECURE=false；浏览器输入上面的地址即可登录。
- 若本机 curl 正常但其他电脑打不开，请放行 TCP $FRONTEND_PORT（ufw/防火墙/安全组）。
- 博客公开站需要域名 + TLS，本部署未启动 Caddy，因此博客暂不可从外部访问。
- 请立即备份 deploy/.env（含全部密钥）；丢失后数据库与 MinIO 将无法登录。
EOF
