# nobady 内网部署包（目标机 10.0.2.199）

本部署包由你在**本机**执行：本机通过 SSH 连接内网 Ubuntu 主机 `10.0.2.199`，上传并在目标机执行 `remote-deploy.sh`，完成 Docker、代码、配置、镜像、容器与健康检查。

- 不需要云端能访问目标机，也不需要把 SSH 密码交给任何脚本。
- SSH / sudo 密码全部由 `ssh`、`scp`、`sudo` 在终端提示输入。
- 脚本幂等：重复执行会保留 `/opt/nobady/app/deploy/.env`、数据卷与备份，只更新代码、镜像和容器。

## 1. 包内文件

| 文件 | 作用 |
|---|---|
| `deploy.sh` | Linux / macOS / WSL 入口：检查连接 → 上传脚本 → `ssh -t` + `sudo` 执行 |
| `deploy.ps1` | Windows PowerShell 入口：使用系统自带 OpenSSH（`ssh.exe` / `scp.exe`） |
| `remote-deploy.sh` | 在目标 Ubuntu 主机上执行的幂等部署脚本 |
| `README.md` | 本文件 |
| `nobady-deploy-kit.zip` | 以上文件的压缩包（解压后直接使用） |

## 2. 前置条件

### 2.1 本机

- Linux / macOS / WSL：`bash`、`ssh`、`scp`。
- Windows 10/11：启用「设置 → 应用 → 可选功能 → OpenSSH 客户端」，确认 `ssh.exe`、`scp.exe` 可用。
- 能通过网络访问 `10.0.2.199:22`（公司内网 / VPN）。
- 一个在目标机上有 `sudo` 权限的账号。默认脚本使用 `ubuntu`，如不同请通过参数指定。

### 2.2 目标机

- Ubuntu 22.04 / 24.04（Debian 也可），x86_64 或 arm64。
- 可 `sudo` 的普通用户；脚本内部以 root 执行。
- 至少 2 核 4 GB 内存、20 GB 可用磁盘（`runner-convert` 镜像含 LibreOffice 与中文字体，体积较大）。
- 出网能力：`get.docker.com`、Docker Hub / GHCR、GitHub、Ubuntu 软件源。若公司要求代理，请先在目标机配置好 `HTTP_PROXY` / `HTTPS_PROXY`（见故障排查）。
- 端口 `3000` 未被占用；`8000`、`9001` 由 compose 仅绑定在 `127.0.0.1`。

### 2.3 网络与访问

- 目标机需要能 `git clone https://github.com/goodevenandnight/nobadyproject.git`。
- 你本机到目标机 `22/tcp` 可达；访问平台需要到目标机 `3000/tcp` 可达。
- 若目标机启用了 ufw / 云安全组，需要放行 `3000/tcp`（脚本不会自动修改防火墙）。

## 3. 两种运行方式

先将压缩包解压到本机任意目录，进入包含 `deploy.sh` / `deploy.ps1` 的目录。

### 3.1 Linux / macOS / WSL

```bash
unzip nobady-deploy-kit.zip
cd nobady-deploy-kit
chmod +x deploy.sh remote-deploy.sh

# 默认目标：ubuntu@10.0.2.199:22
./deploy.sh

# 如果登录用户不是 ubuntu
TARGET_USER=youruser ./deploy.sh

# 使用密钥登录（可选）
TARGET_USER=youruser SSH_KEY=~/.ssh/id_ed25519 ./deploy.sh
```

可用环境变量：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `TARGET_HOST` | `10.0.2.199` | 目标机 IP / 主机名 |
| `TARGET_USER` | `ubuntu` | SSH 用户，需有 sudo 权限 |
| `TARGET_PORT` | `22` | SSH 端口 |
| `SSH_KEY` | 空 | 私钥路径；为空时由 ssh 提示输入密码 |

### 3.2 Windows PowerShell

在解压目录打开 PowerShell：

```powershell
# 默认目标：ubuntu@10.0.2.199:22
powershell -ExecutionPolicy Bypass -File .\deploy.ps1

# 指定用户 / 密钥 / 端口
powershell -ExecutionPolicy Bypass -File .\deploy.ps1 -TargetUser youruser -IdentityFile C:\Users\you\.ssh\id_ed25519 -Port 22
```

参数：`-TargetHost`、`-TargetUser`、`-Port`、`-IdentityFile`。

> Windows 首次连接会提示确认主机指纹并输入密码；`sudo` 密码通过 `ssh -t` 分配的终端输入。
> 如果公司策略禁止 `-ExecutionPolicy Bypass`，可先对单个文件解除阻止：`Unblock-File .\deploy.ps1`。

### 3.3 入口脚本做了什么

1. 用 `ssh` 测试连接（首次需输入 `yes` 确认主机指纹）。
2. 用 `scp` 把 `remote-deploy.sh` 上传到目标机 `/tmp/nobady-remote-deploy.sh`。
3. 用 `ssh -t` 执行 `sudo bash /tmp/nobady-remote-deploy.sh`，sudo 密码在终端输入。

脚本中没有任何硬编码密码；交互执行时管理员密码只写到终端，不写入部署日志。

## 4. 目标机执行流程与预期输出

`remote-deploy.sh` 按顺序执行：

1. 检查 Ubuntu/Debian，安装 `curl`、`git`、`openssl`、`ca-certificates`。
2. 检查 Docker Engine；缺失时用 `get.docker.com` 安装（优先阿里云镜像，失败回退官方源）。检查 Compose 插件；缺失时依次尝试 apt 包与 GitHub 官方二进制。
3. 创建目录：`/opt/nobady/{app,backups,logs}`、`/var/lib/nobady/jobs`。
4. 克隆或更新仓库 `main` 分支；部署机上的代码强制与 `origin/main` 一致。
5. 首次生成 `deploy/.env`（随机强密钥），已有则保留密钥，仅补齐缺失项并强制写入：
   - `APP_DOMAIN=10.0.2.199`
   - `NOBADY_COOKIE_SECURE=false`
   - `NOBADY_EXECUTOR=docker`
   - `DOCKER_GID=<docker.sock 的实际 gid>`
   - `NOBADY_JOB_ROOT=/var/lib/nobady/jobs`
   - `NOBADY_VERSION=<仓库中的版本>`

   若检测到已有 `nobady_pgdata` / `nobady_miniodata` 数据卷但 `.env` 丢失，脚本会中止，避免新密钥与旧数据不匹配。
6. 生成 `deploy/docker-compose.override.yml`，只把 frontend `3000` 暴露到 `0.0.0.0`，backend `8000` 保持 `127.0.0.1`。
7. 如检测到已有部署且 postgres 正在运行，先自动备份到 `/opt/nobady/backups/<UTC 时间戳>/`。
8. 构建 `runner-hash`、`runner-convert`，再执行 `docker compose up -d --build --remove-orphans`。
9. 轮询等待 `/api/v1/health`、`/api/v1/health/ready`、前端 `/login` 就绪。
10. 输出访问地址、管理员账号与密码（交互执行时密码只写终端，不写入部署日志）。

预期末尾输出示例（密码为示例）：

```text
[deploy] health={"status":"ok","version":"0.2.0","checks":{}}
[deploy] ready={"status":"ok","version":"0.2.0","checks":{"database":"ok","storage":"ok","redis":"ok"}}

============================================================
 nobady 部署完成
------------------------------------------------------------
 访问地址      : http://10.0.2.199:3000
 管理员账号    : admin
 代码目录      : /opt/nobady/app（<git commit>）
 备份目录      : /opt/nobady/backups
 部署日志      : /opt/nobady/logs/deploy-<UTC>.log
 任务目录      : /var/lib/nobady/jobs
 本机自测      : curl -fsS http://127.0.0.1:8000/api/v1/health/ready
 容器状态      : cd /opt/nobady/app/deploy && docker compose ps
------------------------------------------------------------
 管理员密码    : 见下一行（只输出到终端，不写入日志）
============================================================

 管理员密码    : 1f3c...（32 位随机十六进制）
```

首次部署需要构建 frontend 与 `runner-convert` 镜像，耗时较长，请保持终端连接、不要中断。

## 5. 目录、端口与数据

### 5.1 目录布局

| 路径 | 内容 |
|---|---|
| `/opt/nobady/app` | Git 代码（`main`）、`deploy/.env`（600）、`deploy/docker-compose.override.yml` |
| `/opt/nobady/backups` | 升级前自动备份、手动备份、`releases.log`（每次部署前记录的提交） |
| `/opt/nobady/logs` | `deploy-<UTC>.log` 部署日志（`750 root`，需 sudo 查看） |
| `/var/lib/nobady/jobs` | 任务工作目录；宿主路径与容器内路径一致，供 worker 传给工具容器 |

`/opt/nobady/app` 为 `755` 便于普通用户进入目录；`deploy/.env` 为 `600 root`，`backups`、`logs` 为 `750 root`，读取时请使用 `sudo`。

Docker 命名卷（不要手工删除）：

- `nobady_pgdata`：PostgreSQL 数据
- `nobady_miniodata`：MinIO 对象数据
- `nobady_redisdata`：Redis AOF
- `nobady_blogdist`：博客静态产物（当前无域名，外部不可访问）

### 5.2 端口暴露

| 端口 | 服务 | 绑定 | 对外 |
|---|---|---|---|
| `3000` | frontend（平台入口） | `0.0.0.0` | 是 |
| `8000` | backend API | `127.0.0.1` | 否 |
| `9001` | MinIO 控制台（基础 compose） | `127.0.0.1` | 否 |
| `5432` / `6379` / `9000` | Postgres / Redis / MinIO API | 不映射 | 否 |
| `80` / `443` | Caddy（未启动） | 未启动 | 否 |

`docker-compose.override.yml` 只新增 frontend 的对外映射，不新增 Postgres/Redis/MinIO 端口。MinIO 控制台的 `127.0.0.1:9001` 来自基础 compose，仅宿主本机可访问；如不需要，可在目标机手工注释该端口后重建。

### 5.3 密钥

- 首次部署生成：`POSTGRES_PASSWORD`、`MINIO_ROOT_PASSWORD`、`NOBADY_SECRET_KEY`、`NOBADY_ADMIN_PASSWORD`，均为随机值。
- 存放于 `/opt/nobady/app/deploy/.env`，权限 `600`。**请立即离线备份该文件**；丢失后数据库与 MinIO 无法登录，备份中也不包含它。
- 手工修改 `.env` 时，含空格的值请加双引号（脚本会自动处理已生成的博客标题），否则 `deploy/backup.sh` 在 `source .env` 时会解析失败。
- 管理员密码查看：

```bash
sudo grep '^NOBADY_ADMIN_PASSWORD=' /opt/nobady/app/deploy/.env
```

## 6. 日常操作

```bash
cd /opt/nobady/app/deploy

# 状态
sudo docker compose ps
sudo docker compose ps postgres

# 健康检查
curl -fsS http://127.0.0.1:8000/api/v1/health
curl -fsS http://127.0.0.1:8000/api/v1/health/ready

# 日志（容器日志已按 10m × 3 轮转）
sudo docker compose logs -f backend worker
sudo docker compose logs --tail=200 frontend

# 停止（保留数据卷）
sudo docker compose down

# 启动
sudo docker compose up -d
```

修改管理员密码：

```bash
cd /opt/nobady/app/deploy
sudo docker compose exec backend python -m app.cli create-user --username admin --password '新的强密码'
# 同步更新 .env，避免下次部署/排障时看到旧密码
sudo sed -i "s|^NOBADY_ADMIN_PASSWORD=.*|NOBADY_ADMIN_PASSWORD=新的强密码|" .env
```

## 7. 升级

推荐直接重新运行 `deploy.sh` / `deploy.ps1`。脚本会：

1. 若 postgres 正在运行，先备份到 `/opt/nobady/backups/<UTC>/`；
2. `git fetch` 并强制对齐 `origin/main`（部署机上的本地代码修改会被丢弃）；
3. 保留 `.env` 与数据卷，重建镜像并滚动更新；
4. 重新执行健康检查，失败时输出容器状态与日志。

手工升级等价命令：

```bash
cd /opt/nobady/app/deploy
sudo BACKUP_MODE=compose BACKUP_ROOT=/opt/nobady/backups bash ./backup.sh

sudo git -C /opt/nobady/app fetch origin main
sudo git -C /opt/nobady/app checkout -B main origin/main

cd /opt/nobady/app/deploy
sudo docker compose up -d --build --remove-orphans
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
```

注意：

- `deploy/.env`、`deploy/docker-compose.override.yml`、`deploy/backups/` 是未跟踪/已忽略文件，`git checkout -B` 不会删除它们。
- 升级前请确认 `/opt/nobady/backups` 有新备份；自动备份失败时脚本会告警但继续部署。
- 备份包含 `postgres.sql`、`minio-data.tar.gz`、`blog-site.tar.gz`、`stats.txt`、`SHA256SUMS`，**不包含** `.env`。

## 8. 回滚

### 8.1 仅回滚代码（数据库兼容时）

```bash
# 查看历史提交（releases.log 记录的是每次部署前的版本）
sudo tail -n 20 /opt/nobady/backups/releases.log
sudo git -C /opt/nobady/app log --oneline -n 10

# 切到目标提交并重建
sudo git -C /opt/nobady/app checkout -B main <commit>
cd /opt/nobady/app/deploy
sudo docker compose up -d --build --remove-orphans
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
```

下次运行部署脚本时会自动回到 `origin/main`。

### 8.2 回滚代码 + 数据（迁移不兼容或数据损坏）

> 会删除当前数据库/对象存储卷并从备份恢复，操作前先做一次新备份。

```bash
cd /opt/nobady/app/deploy
sudo BACKUP_MODE=compose BACKUP_ROOT=/opt/nobady/backups bash ./backup.sh

# 1) 代码回到旧版本
sudo git -C /opt/nobady/app checkout -B main <commit>

# 2) 停止并删除数据卷（.env 保留）
sudo docker compose down
sudo docker volume rm nobady_pgdata nobady_miniodata nobady_blogdist

# 3) 只启动数据服务，导入备份
sudo docker compose up -d postgres minio
sudo docker compose exec -T postgres psql -U nobady -d nobady \
  < /opt/nobady/backups/<时间戳>/postgres.sql
sudo docker run --rm \
  -v nobady_miniodata:/data \
  -v /opt/nobady/backups/<时间戳>:/backup \
  alpine:3.20 sh -c 'find /data -mindepth 1 -delete && tar xzf /backup/minio-data.tar.gz -C /data'
sudo docker run --rm \
  -v nobady_blogdist:/data \
  -v /opt/nobady/backups/<时间戳>:/backup \
  alpine:3.20 sh -c 'find /data -mindepth 1 -delete && tar xzf /backup/blog-site.tar.gz -C /data'

# 4) 启动全部服务
sudo docker compose up -d --build
```

如果备份中缺少 `blog-site.tar.gz`，博客静态产物可在平台内用 `POST /api/v1/blog/rebuild` 重建。

## 9. 博客公开站与 Caddy（当前未启用）

当前没有域名，部署包**不会启动 Caddy**（compose 中 `caddy` 属于 `proxy` profile，且没有执行 `--profile proxy`）。因此：

- 只能访问平台应用：`http://10.0.2.199:3000`。
- 博客后台可以编辑/发布，但博客公开站没有对外入口；`blogdist` 卷中的静态文件不会通过 80/443 提供。
- 当前使用 HTTP，`NOBADY_COOKIE_SECURE=false`；这不是公网可用的安全配置。

以后启用博客公开站需要：

1. 准备域名并配置 DNS：平台域名、博客域名均解析到目标机。
2. 在 `deploy/.env` 设置 `APP_DOMAIN`、`BLOG_DOMAIN`、`NOBADY_BLOG_BASE_URL=https://blog.<域名>`、`NOBADY_COOKIE_SECURE=true`。
3. 把 frontend 端口改回仅 `127.0.0.1`（或删除 override 中的对外映射），避免绕过 Caddy 直接访问。
4. 放行 `80/443`，执行 `docker compose --profile proxy up -d`。
5. 注意：再次运行本部署包会把 `APP_DOMAIN` 重置为 `10.0.2.199`、`NOBADY_COOKIE_SECURE=false` 并恢复 `0.0.0.0:3000`；域名场景需要手工维护配置，或按需修改 `remote-deploy.sh`。

## 10. `!override` 兼容性说明

基础 `deploy/docker-compose.yml` 把 frontend/backend 都绑定在 `127.0.0.1`。Compose 对 `ports` 是追加合并，不能简单覆盖，因此：

- Compose **≥ 2.24.4**：脚本生成带 `!override` 标签的 `docker-compose.override.yml`：

```yaml
services:
  frontend:
    ports: !override
      - "0.0.0.0:3000:3000"
  backend:
    ports: !override
      - "127.0.0.1:8000:8000"
```

- Compose **< 2.24.4**（不支持 `!override`）：脚本自动改用兼容写法：
  - 生成只带标记 label 的 override 文件；
  - 用 `sed` 把基础 compose 中 frontend 的 `"127.0.0.1:3000:3000"` 改为 `"0.0.0.0:3000:3000"`；
  - 每次部署在 `git checkout` 后重新应用。

查看版本与验证：

```bash
docker compose version
cd /opt/nobady/app/deploy && sudo docker compose config | grep -A3 'published'
```

如果兼容写法失败（例如上游改了端口行格式），脚本会明确报错。此时二选一：

1. 升级 Compose：`sudo apt-get install -y docker-compose-plugin`；
2. 手工把 `deploy/docker-compose.yml` 中 frontend 的端口改为 `"0.0.0.0:3000:3000"`，保留 backend 的 `127.0.0.1:8000:8000`。

## 11. 常见故障排查

| 现象 | 排查与处理 |
|---|---|
| `ssh: connect to host 10.0.2.199 port 22: Connection timed out` | 确认已连公司内网/VPN；`ping 10.0.2.199`；`nc -vz 10.0.2.199 22`；确认 SSH 端口不是 22 时用 `TARGET_PORT` |
| `Permission denied (publickey,password)` | 确认 `TARGET_USER`；确认密码/密钥；必要时 `SSH_KEY=...` 或 `-IdentityFile` |
| `sudo: a terminal is required` / `no tty present` | 必须用本包的 `deploy.sh` / `deploy.ps1`（内部使用 `ssh -t`），不要用管道方式执行 |
| `get.docker.com` 下载/TLS 失败 | 目标机无外网或需要代理：配置 `HTTP_PROXY`/`HTTPS_PROXY` 后重试；或按 Docker 官方文档手动安装 Engine 与 compose-plugin，再运行脚本 |
| `git clone` 超时 / `Could not resolve host` | 目标机到 GitHub 不通：配置代理，或手工 `sudo git clone https://github.com/goodevenandnight/nobadyproject.git /opt/nobady/app` 后重跑脚本 |
| `yaml: unknown tag !override` | 脚本应已自动降级；若仍出现，升级 Compose 到 2.24.4+，或按第 10 节手工修改端口 |
| `Bind for 0.0.0.0:3000 failed: port is already allocated` | `sudo ss -ltnp \| grep :3000` 找到占用进程并停止；本部署固定使用 3000 |
| 健康检查超时 | `cd /opt/nobady/app/deploy && sudo docker compose ps`；`sudo docker compose logs --tail=200 backend worker postgres minio`；常见原因：磁盘满、内存不足、MinIO 初始化失败、数据库密码与旧卷不匹配 |
| backend 反复重启 | 看 `docker compose logs backend`；若日志提示数据库密码认证失败，说明 `.env` 与已有 `pgdata` 不匹配，需恢复原 `.env` 或按 8.2 恢复数据 |
| 提示「已有数据卷但 .env 不存在」 | 先从备份恢复 `deploy/.env`；若确认旧数据可丢弃，登录目标机执行 `sudo ALLOW_NEW_ENV=1 bash /tmp/nobady-remote-deploy.sh`（会生成新密钥，旧数据不可用） |
| worker 报 `permission denied /var/run/docker.sock` | 重跑部署脚本（会按 socket 实际 gid 写入 `DOCKER_GID`）；检查 `getent group docker`；确认 `/var/run/docker.sock` 存在 |
| 本机 `curl` 正常，其他电脑打不开 | 目标机防火墙/安全组未放行 `3000/tcp`：`sudo ufw allow 3000/tcp`（如使用 ufw），并检查云安全组 |
| 登录失败 | 从 `.env` 读取 `NOBADY_ADMIN_USERNAME` / `NOBADY_ADMIN_PASSWORD`；必要时用第 6 节命令重置密码 |
| 页面打开但接口报错 | `curl -v http://127.0.0.1:8000/api/v1/health/ready`；检查 backend 容器与 frontend 构建参数 `NOBADY_API_INTERNAL_URL` |
| 磁盘占用高 | `docker system df`；不要删除 `nobady_pgdata`/`nobady_miniodata`；可清理旧备份与无用镜像 |
| 修改了 `.env` 不生效 | `cd /opt/nobady/app/deploy && sudo docker compose up -d --force-recreate` |

所有部署日志在 `/opt/nobady/logs/deploy-<UTC>.log`，失败时脚本会打印该路径。

## 12. 安全说明

- 脚本不包含任何 SSH/sudo/数据库密码；SSH 密码由 `ssh`/`scp` 提示，sudo 密码由 `ssh -t` 分配的终端提示。
- `.env` 权限 `600`，仅 root 可读；交互执行时管理员密码只输出到终端，不写入部署日志。
- 平台当前是内网 HTTP，`NOBADY_COOKIE_SECURE=false`，仅适合可信内网；不要直接映射到公网。
- worker 挂载 `/var/run/docker.sock` 才能启动一次性工具容器，这等价于宿主 root 权限（项目架构文档 D5 已记录该风险）。只运行可信工具镜像。
- 建议尽快配置域名 + TLS/Caddy，并改为 `NOBADY_COOKIE_SECURE=true`。
- 定期把 `/opt/nobady/app/deploy/.env` 与 `/opt/nobady/backups` 复制到离线安全位置。

## 13. 已知限制

1. 本部署包**未在 10.0.2.199 实跑**，只做了静态语法检查与 mock 演练；首次部署需你在目标机执行并观察输出。
2. 首次部署依赖外网（GitHub、Docker Hub、Ubuntu 源、get.docker.com）；纯离线环境需预先准备镜像与代码。
3. 当前没有域名与 TLS，不启动 Caddy，博客公开站不可从外部访问；平台通过 `http://10.0.2.199:3000` 访问。
4. 固定使用 frontend `3000`、backend `8000`；如端口冲突需修改脚本与 override。
5. Compose < 2.24.4 的兼容模式会修改仓库内的 `docker-compose.yml`；每次部署在 `git checkout` 后重新应用，`git status` 会显示该文件被修改。
6. 升级前自动备份仅在 postgres 容器已运行时触发；首次部署没有可备份数据。
7. 备份不包含 `deploy/.env`，需单独保管；恢复时 `.env` 必须与备份数据匹配。
8. 部署日志不会自动轮转（单次文件很小）；容器日志已按 `10m × 3` 轮转。
9. 单机单实例部署，无高可用；博客静态站构建使用进程内锁，假设单 backend 实例。
10. 脚本会把 `APP_DOMAIN`、`NOBADY_COOKIE_SECURE` 等强制写回内网值；后续接入域名时需手工调整（见第 9 节）。

## 14. 本次校验记录

- `bash -n deploy.sh`：通过
- `bash -n remote-deploy.sh`：通过
- `shellcheck 0.10.0`（`shellcheck -x deploy.sh remote-deploy.sh`）：通过，无告警
- `deploy.ps1`：使用 PowerShell 7.7.1 解析器做语法检查，通过
- 入口脚本演练：使用模拟的 `ssh` / `scp` 分别执行 `deploy.sh` 与 `deploy.ps1`，参数顺序、上传路径、`ssh -t` 均符合预期
- 远端脚本演练：在隔离目录中用模拟 `docker` / `curl` / `getent` 跑通首次部署与重复部署；验证 `.env` 密钥在重复部署中保持不变、`!override` 与 Compose < 2.24.4 兼容写法均能生成、升级前备份会被触发
- 未执行任何真实 SSH 连接、未连接 10.0.2.199、未在目标机实际部署
