#!/usr/bin/env bash
# nobady 部署入口（Linux / macOS / WSL）
#
# 用法：
#   ./deploy.sh
#   TARGET_USER=rakan ./deploy.sh          # 默认值，可省略
#   TARGET_USER=youruser ./deploy.sh       # 其他账号手动覆盖
#   TARGET_USER=admin SSH_KEY=~/.ssh/id_ed25519 ./deploy.sh
#
# 说明：
# - 不保存、不写死任何 SSH / sudo 密码，全部由 ssh、scp、sudo 在终端提示输入
# - 首次连接需要确认主机指纹；部署过程中 sudo 通过 ssh -t 获得终端
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TARGET_HOST=${TARGET_HOST:-10.0.2.199}
TARGET_USER=${TARGET_USER:-rakan}
TARGET_PORT=${TARGET_PORT:-22}
SSH_KEY=${SSH_KEY:-}
REMOTE_SCRIPT=/tmp/nobady-remote-deploy.sh
LOCAL_SCRIPT="$SCRIPT_DIR/remote-deploy.sh"

die() { printf '[错误] %s\n' "$*" >&2; exit 1; }

[ -f "$LOCAL_SCRIPT" ] || die "缺少 remote-deploy.sh（应与 deploy.sh 在同一目录）"
[ -n "$TARGET_HOST" ] || die "TARGET_HOST 不能为空"
[ -n "$TARGET_USER" ] || die "TARGET_USER 不能为空"
[[ "$TARGET_HOST" =~ ^[A-Za-z0-9._-]+$ ]] || die "TARGET_HOST 含非法字符：$TARGET_HOST"
[[ "$TARGET_USER" =~ ^[A-Za-z0-9._-]+$ ]] || die "TARGET_USER 含非法字符：$TARGET_USER"
[[ "$TARGET_PORT" =~ ^[0-9]+$ ]] || die "TARGET_PORT 必须是数字：$TARGET_PORT"

command -v ssh >/dev/null 2>&1 || die "未找到 ssh，请先安装 OpenSSH 客户端"
command -v scp >/dev/null 2>&1 || die "未找到 scp，请先安装 OpenSSH 客户端"

SSH_OPTS=(-p "$TARGET_PORT" -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=6)
SCP_OPTS=(-P "$TARGET_PORT" -o ConnectTimeout=10)
if [ -n "$SSH_KEY" ]; then
  [ -r "$SSH_KEY" ] || die "SSH_KEY 不可读：$SSH_KEY"
  SSH_OPTS+=(-i "$SSH_KEY")
  SCP_OPTS+=(-i "$SSH_KEY")
fi

REMOTE="$TARGET_USER@$TARGET_HOST"

cat <<EOF
============================================================
 nobady 部署入口
------------------------------------------------------------
 目标主机 : $REMOTE:$TARGET_PORT
 代码仓库 : https://github.com/goodevenandnight/nobadyproject.git (main)
 访问方式 : http://$TARGET_HOST:3000
 说明     : SSH / sudo 密码由终端提示输入，脚本不保存密码
============================================================

EOF

printf '[1/3] 测试 SSH 连接（首次需确认主机指纹）...\n'
if ! ssh "${SSH_OPTS[@]}" "$REMOTE" 'echo connection-ok'; then
  die "SSH 连接失败：请确认主机可达、$TARGET_USER 用户存在、端口 $TARGET_PORT 开放，或设置 TARGET_USER"
fi

printf '[2/3] 上传 remote-deploy.sh 到 %s:%s ...\n' "$REMOTE" "$REMOTE_SCRIPT"
if ! scp "${SCP_OPTS[@]}" "$LOCAL_SCRIPT" "$REMOTE:$REMOTE_SCRIPT"; then
  die "上传失败：请检查 $TARGET_USER 对 /tmp 的写权限，或改用 SSH_KEY 认证"
fi

printf '[3/3] 在目标机执行部署（sudo 可能提示输入密码）...\n\n'
if ! ssh -t "${SSH_OPTS[@]}" "$REMOTE" "sudo bash $REMOTE_SCRIPT"; then
  cat >&2 <<EOF

[错误] 远程部署失败。
排查建议：
  1. 登录目标机查看日志：sudo ls -lt /opt/nobady/logs/ | head
  2. 查看容器状态：cd /opt/nobady/app/deploy && sudo docker compose ps
  3. 查看服务日志：cd /opt/nobady/app/deploy && sudo docker compose logs --tail=100 backend worker frontend
  4. 修复后重新运行本脚本即可（脚本幂等，会保留 /opt/nobady/app/deploy/.env 与数据卷）
EOF
  exit 1
fi

printf '\n[完成] 部署脚本执行结束。若上方未显示访问地址，请在浏览器打开：http://%s:3000\n' "$TARGET_HOST"
