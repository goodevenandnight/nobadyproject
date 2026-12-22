# nobadyproject

私用工具与知识平台。当前处于 **P0 底座阶段**：可登录、可提交任务、任务在受限容器中执行、产物可下载，尚未实现 P1 完整业务功能。

- 技术栈：Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic｜TypeScript + Next.js（App Router）+ Ant Design｜PostgreSQL 16｜Redis 7｜MinIO（S3 兼容）
- 部署形态：单台 Linux 主机 + Docker Compose；私用平台默认不直接暴露公网（Tailscale/WireGuard 或 Caddy 反代 + 全站登录）
- 架构基线：[docs/architecture-v1.0.md](docs/architecture-v1.0.md)（v1.0 决策冻结版）

## 目录结构

```
backend/            FastAPI 应用 + worker（同镜像、不同入口）
  app/api/          auth / health / tools / jobs / artifacts 路由
  app/services/     storage / manifest / executor / jobs / events / audit
  app/models.py     core 表模型（users/sessions/blobs/jobs/job_artifacts/...）
  alembic/          迁移（0001_initial_core_schema）
  tests/            pytest（sqlite + local 执行器，无需 Docker）
frontend/           Next.js：登录、主框架导航、工具箱、任务、占位页
runners/hash/       示例工具镜像（python:3.12-alpine）
ext/hash/tool.yaml  示例适配器 manifest（L2 契约）
deploy/             docker-compose.yml / Caddyfile / .env.example
docs/               架构、接口契约、开发规范、P1 待办
```

## 快速开始 A：Docker Compose（部署形态）

前置：Docker Engine 24+ 与 Compose v2，至少 2C4G。

```bash
cd deploy
cp .env.example .env
# 必填：POSTGRES_PASSWORD / MINIO_ROOT_PASSWORD / NOBADY_SECRET_KEY / NOBADY_ADMIN_PASSWORD
# 生成密钥：python3 -c "import secrets;print(secrets.token_urlsafe(48))"

# 1) 构建示例工具镜像（manifest 中 image 为 nobady/runner-hash:0.1）
docker compose --profile runners build runner-hash

# 2) 启动全部服务（postgres/redis/minio/backend/worker/frontend）
docker compose up -d --build

# 3) 检查
curl -s http://127.0.0.1:8000/api/v1/health/ready
# 浏览器访问 http://127.0.0.1:3000 ，用 NOBADY_ADMIN_USERNAME / NOBADY_ADMIN_PASSWORD 登录
```

- 端口只绑定 `127.0.0.1`：远程访问请用 Tailscale/WireGuard，或启用 `--profile proxy` 由 Caddy 提供 TLS（`APP_DOMAIN`）。
- 需公网访问时还应：`NOBADY_COOKIE_SECURE=true`、关闭注册（本平台无注册入口）、保持登录限流开启。
- worker 需要 `docker.sock` 才能启动一次性工具容器，等价宿主 root 权限；生产建议改用 rootless Podman 或极薄执行代理（见架构文档 D5）。
- 若 worker 报 docker 权限错误，检查 `DOCKER_GID` 是否等于宿主机 `getent group docker` 的 gid。

停止：`docker compose down`（保留数据卷）；`docker compose down -v` 会删除数据卷。

## 快速开始 B：本地开发（无 Docker）

前置：Python 3.12+、uv、Node 20.9+、pnpm 10。默认使用 sqlite + 本地磁盘存储 + `local` 执行器（**无容器隔离，仅限可信输入**）。

```bash
# 后端
cd backend
cp .env.example .env
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000

# 另开终端：任务 worker
cd backend && uv run python -m app.worker

# 前端
cd frontend
pnpm install
pnpm dev            # http://localhost:3000，/api/v1 由 Next 转发到 127.0.0.1:8000
```

登录账号来自 `backend/.env` 的 `NOBADY_ADMIN_USERNAME` / `NOBADY_ADMIN_PASSWORD`（默认 `admin` / `dev-password`）。

## 常用命令

```bash
# 后端质量门禁（backend/）
uv run ruff check . && uv run ruff format --check .
uv run mypy app
uv run pytest -q

# 迁移
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "add xxx"   # 新增迁移后检查生成文件

# 运维脚本
uv run python -m app.cli create-user --username admin --password 'new-password'
uv run python -m app.cli sync-tools                  # 重新扫描 ext/ 同步工具注册表

# 前端质量门禁（frontend/）
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

## 已实现的 P0 能力

| 能力 | 状态 | 入口 |
|---|---|---|
| 健康检查 | liveness / readiness（DB、对象存储、Redis） | `GET /api/v1/health`、`/health/ready` |
| 单用户鉴权 | 口令登录、HttpOnly 会话 Cookie、登录限流、审计事件 | `POST /api/v1/auth/login` |
| 工具注册 | `ext/*/tool.yaml` → 校验 → 同步 `ext_tools` 表 | `GET /api/v1/tools` |
| 任务闭环 | 上传 → jobs 表排队 → worker 领取 → 容器执行 → 产物入库 → 下载 | `POST /api/v1/jobs` |
| 任务事件 | SSE 实时日志（Redis 广播，缺失时降级轮询）+ 历史查询 | `GET /api/v1/jobs/{id}/events` |
| 示例工具 | 文件哈希（`nobady/runner-hash:0.1`），只读根 + 无网 + 限额 | 工具箱页 |
| 前端骨架 | 登录、主框架导航、工具箱、任务详情，其余模块占位页 | `http://localhost:3000` |

未实现（按计划后续阶段）：资料库/知识库/工作中心/扩展中心的业务页面、文件转换、固件提取、SSH、博客、扫描类能力、TOTP、API Token。

## 实际验证结果（P0）

在无 Docker 的沙箱环境中用 sqlite + `local` 执行器验证：

- `uv run ruff check .` / `uv run ruff format --check .`：通过
- `uv run mypy app`：通过（28 个源文件）
- `uv run pytest -q`：**15 passed**（覆盖健康检查、登录/登出、工具 schema、哈希任务端到端、取消、SSE）
- `uv run alembic upgrade head`：sqlite 建表成功（9 张业务表）；`alembic upgrade head --sql` 生成 PostgreSQL DDL 成功
- 真实 HTTP 闭环：登录 → 提交 `sample.txt` → worker 执行 → `result.json`/`hashes.txt` 入库 → 下载校验 sha256 → SSE 收到 `log` 与 `done`
- `pnpm lint` / `pnpm typecheck` / `pnpm test` / `pnpm build`：通过（12 个静态路由）
- Next → 后端反代：登录、`/auth/me` 经 `http://127.0.0.1:3000/api/v1` 正常；`/` 307 → `/toolbox`

## 已知问题与限制

1. **Docker Compose 未在本沙箱实际启动**（沙箱无 Docker daemon）。compose 文件已做 YAML 结构校验，首次部署请按上文步骤验证；如遇镜像 tag/健康检查问题优先核对版本。
2. `local` 执行器无隔离，只用于开发与测试；生产必须 `NOBADY_EXECUTOR=docker`。
3. manifest 目前只支持单文件输入（`inputs` 长度 1、`type=file`），多输入/产物引用/结构化报告字段已预留但未实现（P4）。
4. SSE 的 `cursor` 基于 `job_events.id` 自增序号，跨库迁移需重新订阅；事件表暂未做归档。
5. 未实现 TOTP 二次验证、API Token、备份脚本与恢复演练（均列入 P1/P4 待办）。
6. 中文全文检索、pgvector 等尚未接入（P2）。

## 文档

- [架构基线 v1.0](docs/architecture-v1.0.md)（含 ADR-P0 决策冻结）
- [接口契约 v1](docs/api-contract-v1.md)（错误体、状态机、SSE、manifest）
- [OpenAPI 快照](docs/openapi-v1.json)（由 FastAPI 生成，运行时 `/api/v1/docs` 可交互调试）
- [开发规范](docs/conventions.md)（分支、提交、风格、模块边界）
- [P1 待办与接入点](docs/p1-todos.md)（给全栈工程师）
