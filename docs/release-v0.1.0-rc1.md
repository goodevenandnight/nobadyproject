# v0.1.0-rc1 发布说明（初代测试版本 · 部署候选）

> 版本：**v0.1.0-rc1**　分支：`feature/p1-mvp`　代码基线：`8841830`（本文件提交前的最后一次代码/配置提交）
> 质量结论来源：P1 验收与回归（`feature/p1-mvp @ a50fbab`，54 项用例通过）
> 本次范围：仅部署配置审查与修复、发布准备。**不新增业务功能**。

## 1. 变更摘要

相对验收基线 `a50fbab`，rc1 只做部署/发布相关修复：

| 提交 | 类型 | 内容 |
|---|---|---|
| `d82edb7` | fix | **工具容器挂载路径修复**：job 目录由命名卷改为「宿主路径 == 容器路径」的绑定挂载；worker 传入 `DOCKER_GID`，entrypoint 按 `docker.sock` 实际 gid 建组，避免 gosu 降权后丢失附加组；backend/worker 统一镜像 tag `nobady/backend:0.1.0`；启用 json-file 日志轮转 |
| `1740451` | chore | compose 环境变量补全（`NOBADY_VERSION`、上传上限、`KEEP_JOB_DIRS`、`S3_PUBLIC_ENDPOINT_URL`、可覆盖 `NOBADY_JOB_ROOT`）；frontend 健康检查；caddy/backend 依赖 healthy 顺序；各服务日志轮转；`.env.example` 同步说明 |
| `f642737` | fix | **S3 预签名下载修复**：新增 `NOBADY_S3_PUBLIC_ENDPOINT_URL`，未配置时不再 307 跳转到浏览器不可达的 `minio:9000`，改为后端流式转发 |
| `8841830` | ci | 新增 `deploy-config` job（`docker compose config` + `caddy validate` + `bash -n`）；backend job 增加干净库 `alembic upgrade head` |

### 修复的两个「部署即失败」问题

1. **任务必然失败（挂载路径）**：worker 用 `docker run -v <job_dir>:/work/in/...` 把目录交给宿主 daemon，而原配置把 job 目录放在命名卷里（容器内 `/var/lib/nobady/jobs`）。宿主不存在该路径 → 工具容器挂到空目录 → 输入读不到、产物写不回。
   现改为同名路径绑定挂载，`NOBADY_JOB_ROOT`（宿主绝对路径）同时作为容器路径，`docker compose config` 已验证两侧一致。
2. **产物/资料下载不可用（预签名）**：S3 模式下载接口 307 跳到 `http://minio:9000/...`，浏览器无法解析且 MinIO 的 9000 端口未发布。现在默认走后端流式转发；如需直连 MinIO，配置浏览器可达的 `NOBADY_S3_PUBLIC_ENDPOINT_URL`。

## 2. 部署配置审查结论（逐项）

| 审查项 | 结论 | 说明 |
|---|---|---|
| 服务划分 | 通过 | `postgres`/`redis`/`minio`/`minio-init`/`backend`/`worker`/`frontend`；`runner-*` 与 `caddy` 走独立 profile，默认不启动 |
| 端口暴露 | 通过 | 8000/3000/9001 仅绑定 `127.0.0.1`；仅 `proxy` profile 开 80/443，与「私用面不暴露公网」一致 |
| 数据卷 | **已修复** | job 目录由命名卷改为宿主同路径绑定挂载（见第 1 节）；`pgdata`/`redisdata`/`miniodata`/`caddydata`/`caddyconfig` 保留为命名卷 |
| 健康检查 | 已补 | backend、postgres、redis 原有；新增 frontend 检查；`minio` 未加 healthcheck（避免不同版本镜像缺 `curl` 时误判为 unhealthy 而阻塞启动），由 `minio-init` 重试直到 ready；worker 无 HTTP 端点，靠 backend healthy 前置 |
| 依赖顺序 | **已修复** | `minio-init` → `service_completed_successfully`；backend 等 pg/redis `healthy` + bucket 就绪；frontend 等 backend `healthy`；caddy 等 frontend/backend `healthy` |
| 环境变量完整性 | 已补 | 必填项用 `${VAR:?}` 缺值即失败（已实测报错文案）；新增 `NOBADY_VERSION`、`NOBADY_MAX_UPLOAD_BYTES`、`NOBADY_KEEP_JOB_DIRS`、`NOBADY_S3_PUBLIC_ENDPOINT_URL`、可覆盖 `NOBADY_JOB_ROOT`，并与 `config.py` 字段逐一核对映射 |
| runner-hash / runner-convert 构建 | 通过 | `profiles: ["runners"]` + 镜像 tag `nobady/runner-hash:0.1`、`nobady/runner-convert:0.1` 与 `ext/*/tool.yaml` 的 `image` 完全一致；runner 镜像非 root、`--read-only`、`--network none` 由执行器施加 |
| Caddy 反代一致性 | 通过 | 只有一个站点 `{$APP_DOMAIN}`，全部请求落到需登录的 Next（无公开路由）；SSE 单独 flush 直连 backend；博客为 P2 独立站点，不在本 Caddyfile 内，符合「博客独立」 |
| 日志位置 | 已补 | 全部服务 json-file，单容器 10m × 3；`docker compose logs -f <svc>` 查看 |
| 密钥管理 | 通过 | 仅 `.env.example` 入库，`.env` 已被 `.gitignore:22` 命中（`git check-ignore` 验证）；备份不含 `.env` 与主密钥 |

## 3. 启动步骤（Compose 部署形态）

前置：Linux 主机、Docker Engine 24+ / Compose v2、≥2C4G、磁盘按资料量预留。

```bash
cd deploy
cp .env.example .env
# 必填：POSTGRES_PASSWORD / MINIO_ROOT_PASSWORD / NOBADY_SECRET_KEY / NOBADY_ADMIN_PASSWORD
python3 -c "import secrets;print(secrets.token_urlsafe(48))"   # 生成 NOBADY_SECRET_KEY
# 需 HTTPS 访问时把 NOBADY_COOKIE_SECURE 改为 true，并设置 APP_DOMAIN

# job 目录（宿主绝对路径，与容器内路径必须一致）
sudo mkdir -p /var/lib/nobady/jobs

# 1) 工具镜像（manifest 引用 nobady/runner-hash:0.1 / nobady/runner-convert:0.1）
docker compose --profile runners build runner-hash runner-convert

# 2) 应用服务
docker compose up -d --build

# 3) 健康检查
curl -s http://127.0.0.1:8000/api/v1/health/ready   # {"status":"ok","version":"0.1.0-rc1",...}
curl -s http://127.0.0.1:8000/api/v1/health | grep version   # 发布标记核对
docker compose ps                                   # backend/worker/frontend 应为 healthy

# 4) 首次冒烟：登录 → 工具箱「文件哈希」→ 任务详情看到产物
#    浏览器 http://127.0.0.1:3000（账号见 NOBADY_ADMIN_USERNAME/PASSWORD）
```

远程/域名访问：`docker compose --profile proxy up -d` 启用 Caddy（`APP_DOMAIN` 需解析到本机）；
或走 Tailscale/WireGuard 内网访问 `127.0.0.1` 绑定端口。博客为独立站点，不在此反代内。

## 4. 本次验证结果

| 项目 | 方式 | 结果 |
|---|---|---|
| `docker compose config`（默认 profile） | Compose v5.8.1 独立二进制 + `.env.example` | 通过 |
| `docker compose config`（`--profile '*'`） | 同上（含 caddy/runners） | 通过 |
| job 挂载路径一致性 | `config` 渲染结果核对 | source == target（默认与 `NOBADY_JOB_ROOT=/srv/nobady/jobs` 均一致） |
| 必填变量缺失时的行为 | 空 env 文件运行 `config` | 按预期报错并提示「请在 deploy/.env 设置 …」 |
| `Caddyfile` 语法 | Caddy v2.11.9 `caddy validate` | `Valid configuration` |
| 运维脚本语法 | `bash -n backup.sh restore-drill.sh entrypoint.sh` | 通过 |
| `alembic upgrade head` | 干净 sqlite 库 | 通过 |
| 后端质量门禁 | `ruff check` / `ruff format --check` / `mypy app` / `pytest -q` | 通过（23 passed） |
| 前端质量门禁 | `pnpm lint` / `typecheck` / `test` / `build` | 通过（4 passed，构建成功） |
| S3 预签名行为 | 直接构造 `S3Storage` 验证 | 未配公网端点返回 `None`（流式）；配置后签名主机为该域名 |
| CI `deploy-config` job | 用 `git archive` 干净导出复跑三步 | 通过 |

**未验证（受限项，不做任何推断）**：本沙箱**无 Docker daemon**（`docker` 命令不存在），因此
镜像构建（backend/frontend/runner-hash/runner-convert）、容器启动、健康检查实际收敛、
`docker compose` 模式的备份（`pg_dump` + MinIO 卷打包）与恢复演练均**未实跑**。
上述必须由具备 Docker 的主机在首次部署时完成（见第 7 节检查清单）。

## 5. 已知限制

1. 全链路容器化形态未实跑；`deploy/backup.sh` 的 compose 模式（`pg_dump`、`minio-data.tar.gz`）仅完成脚本级验证。
2. worker 直挂 `/var/run/docker.sock`（等价宿主 root，架构 D5 风险）。gid 对齐已做双保险（`group_add` + entrypoint 建组），若仍报权限错误，核对 `DOCKER_GID` 与宿主机 `getent group docker`。
3. 默认不生成预签名 URL，下载/预览经后端转发（≤200MiB 产物可接受）；直连 MinIO 需自行提供 HTTPS 端点。
4. SSE（`/api/v1/jobs/*/events`）在 Caddy 中直连 backend 绕过 Next；不经 Caddy 直接访问 `:3000` 时事件流可能被 Next 缓冲（功能仍降级为轮询，不影响正确性）。
5. `local` 执行器无隔离，仅限开发；生产必须 `NOBADY_EXECUTOR=docker`（compose 已固定）。
6. 预览仅图片/PDF/文本/JSON，超过 `NOBADY_MAX_PREVIEW_BYTES` 需下载；旧二进制 `doc/xls/ppt` 只支持转 PDF。
7. 无注册入口、无 TOTP、无 API Token；登录限流为进程内滑动窗口（单实例假设）。
8. 日志为容器 json-file（10m × 3，`docker compose logs` 查看），未接集中日志/告警。

## 6. 回滚方式

- **仅回滚应用镜像/代码**：在目标机 `git checkout <上一可用 tag 或提交>` 后 `docker compose up -d --build backend worker frontend`。数据卷（`pgdata`/`miniodata`/`redisdata`）保持不变。
- **回滚伴随数据变更**：不要先跑 `alembic downgrade`（`0002_library` 的 downgrade 会删库表）。正确顺序是
  `docker compose stop backend worker` → 用最近备份恢复（`psql` 导入 `postgres.sql` + 还原 `minio-data.tar.gz`，或本地模式 sqlite + blobs）→ 切回旧版本 → 启动。
- **完全下线**：`docker compose down`（保留卷）；`docker compose down -v` 会删除数据卷，仅在确认无数据价值时使用。
- 数据库迁移只能向前：本次 rc1 未新增迁移，与 `a50fbab` 相同（head = `0002_library`）。

## 7. 首次部署检查清单（上线前必须人工确认）

环境与密钥
- [ ] `deploy/.env` 由 `.env.example` 复制并全部改掉 `change-me-*`；`.env` 未入库（`.gitignore` 已含 `.env`）
- [ ] `NOBADY_SECRET_KEY` 为随机 48 字节；`NOBADY_ADMIN_PASSWORD` 为强口令
- [ ] 密钥/口令离线另存（备份不包含 `.env` 与主密钥）
- [ ] `NOBADY_COOKIE_SECURE=true`（走 HTTPS 时）；`NOBADY_ENV=prod`

主机与运行时
- [ ] Docker Engine 24+ / Compose v2 可用；`docker compose config` 通过
- [ ] `NOBADY_JOB_ROOT` 为宿主绝对路径且可写；与容器内路径一致（脚本已保证，切勿只改一侧）
- [ ] `DOCKER_GID` == 宿主 `getent group docker` 的 gid
- [ ] 端口仅绑定 `127.0.0.1`（8000/3000/9001）；如需公网仅开放 80/443 并启用 proxy profile
- [ ] 磁盘余量与日志轮转生效（单容器 30MiB 上限）

镜像与依赖
- [ ] `docker compose --profile runners build runner-hash runner-convert` 成功
- [ ] `docker images` 中存在 `nobady/backend:0.1.0`、`nobady/runner-hash:0.1`、`nobady/runner-convert:0.1`
- [ ] 迁移自动执行成功（backend 容器日志出现 `alembic` 完成、`/health/ready` 为 ok）

上线后
- [ ] `/api/v1/health/ready` 三项 checks 均 ok；`/api/v1/health` 的 version == `0.1.0-rc1`
- [ ] 登录 → 转换 docx→PDF → 下载 sha256 一致（工具容器真实执行）
- [ ] `deploy/backup.sh`（compose 模式）跑通并留存 `SHA256SUMS`；`deploy/restore-drill.sh` 在本地备份上 PASS
- [ ] 回滚脚本/步骤已由运维复述一遍，确认可在 30 分钟内执行

## 8. 发布物

- Git bundle：`dist/nobady-v0.1.0-rc1.bundle`（含 `feature/p1-mvp` 全量历史）
- 相对上一可用基线的补丁：`dist/v0.1.0-rc1.patch`（`a50fbab..HEAD`）
- 生成命令：

```bash
git bundle create dist/nobady-v0.1.0-rc1.bundle --branches
git diff a50fbab..HEAD > dist/v0.1.0-rc1.patch
```

> 本次未推送远程、未改动 `main`、未强推。
