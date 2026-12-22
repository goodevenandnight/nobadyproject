#!/bin/sh
# 以 root 启动时修正 job 目录属主，然后降权运行应用；直接以非 root 启动则原样执行
set -eu

if [ "$(id -u)" = "0" ]; then
  if [ -n "${NOBADY_JOB_ROOT:-}" ]; then
    mkdir -p "$NOBADY_JOB_ROOT"
    chown -R appuser:appuser "$NOBADY_JOB_ROOT"
  fi

  # 博客静态站卷（blogdist）由 Docker 以 root 创建，需改为 appuser 可写：
  # backend 发布/重建时写入，Caddy 侧只读挂载同一卷
  if [ -n "${NOBADY_BLOG_DIST_DIR:-}" ] && [ -d "$NOBADY_BLOG_DIST_DIR" ]; then
    chown -R appuser:appuser "$NOBADY_BLOG_DIST_DIR"
  fi

  # worker 需要访问 /var/run/docker.sock：compose 的 group_add 在 gosu 降权后会丢失，
  # 这里按 socket 实际 gid 建组并把 appuser 加入，两种机制任一生效即可
  socket=${DOCKER_SOCKET:-/var/run/docker.sock}
  if [ -S "$socket" ]; then
    socket_gid=$(stat -c '%g' "$socket")
    if [ -n "${DOCKER_GID:-}" ] && [ "$DOCKER_GID" != "$socket_gid" ]; then
      echo "[entrypoint] 警告：DOCKER_GID=$DOCKER_GID 与 $socket 的 gid=$socket_gid 不一致，按 socket 实际 gid 继续" >&2
    fi
    if ! getent group "$socket_gid" >/dev/null 2>&1; then
      groupadd -g "$socket_gid" dockersock
    fi
    usermod -aG "$(getent group "$socket_gid" | cut -d: -f1)" appuser
  fi

  exec gosu appuser "$@"
fi

exec "$@"
