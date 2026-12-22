#!/bin/sh
# 以 root 启动时修正 job 目录属主，然后降权运行应用；直接以非 root 启动则原样执行
set -eu

if [ "$(id -u)" = "0" ]; then
  if [ -n "${NOBADY_JOB_ROOT:-}" ]; then
    mkdir -p "$NOBADY_JOB_ROOT"
    chown -R appuser:appuser "$NOBADY_JOB_ROOT"
  fi
  exec gosu appuser "$@"
fi

exec "$@"
