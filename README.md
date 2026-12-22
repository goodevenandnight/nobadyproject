# nobadyproject

私用工具与知识平台。当前处于 **P1 初代测试版本**：在 P0 底座（登录、任务、沙箱执行、产物下载）之上，打通「文件转换 → 资料库归档 → 检索」闭环，其余模块保留占位入口。P2（工作中心 / 知识库 / 博客）已完成设计冻结，尚未实现，见 [P2 设计](docs/p2-design.md)。

- 技术栈：Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic｜TypeScript + Next.js（App Router）+ Ant Design｜PostgreSQL 16｜Redis 7｜MinIO（S3 兼容）
- 部署形态：单台 Linux 主机 + Docker Compose；私用平台默认不直接暴露公网（Tailscale/WireGuard 或 Caddy 反代 + 全站登录）
- 架构基线：[docs/architecture-v1.0.md](docs/architecture-v1.0.md)（v1.0 决策冻结版）

## 目录结构

```
backend/            FastAPI 应用 + worker（同镜像、不同入口）
  app/api/          auth / health / tools / jobs / artifacts / assets / tags 路由
  app/services/     storage / manifest / executor / jobs / events / audit / library
  app/models.py     core 表 + lib_* 资料库表（users/sessions/blobs/jobs/.../lib_assets）
  alembic/          迁移（0001_initial_core_schema、0002_library_schema）
  tests/            pytest（sqlite + local 执行器，无需 Docker）
frontend/           Next.js：登录、主框架、工具箱运行页、任务详情（SSE）、资料库、占位页
runners/hash/       示例工具镜像（python:3.12-alpine）
runners/convert/    文件转换镜像（Pandoc + LibreOffice + 中文字体）
ext/hash/tool.yaml          示例适配器 manifest（L2 契约）
ext/convert-document/tool.yaml  文档转换 manifest（Pandoc / LibreOffice）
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

# 0) job 目录：宿主绝对路径，必须与容器内路径一致（worker 会原样传给 docker run）
sudo mkdir -p /var/lib/nobady/jobs

# 1) 构建工具镜像（manifest 中 image 为 nobady/runner-hash:0.1 / nobady/runner-convert:0.1）
docker compose --profile runners build runner-hash runner-convert

# 2) 启动全部服务（postgres/redis/minio/backend/worker/frontend）
docker compose up -d --build

# 3) 检查
curl -s http://127.0.0.1:8000/api/v1/health/ready
curl -s http://127.0.0.1:8000/api/v1/health | grep version   # 应为发布版本 0.1.0-rc1
docker compose ps                                            # backend/worker/frontend 应为 healthy
# 浏览器访问 http://127.0.0.1:3000 ，用 NOBADY_ADMIN_USERNAME / NOBADY_ADMIN_PASSWORD 登录
```

- 端口只绑定 `127.0.0.1`：远程访问请用 Tailscale/WireGuard，或启用 `--profile proxy` 由 Caddy 提供 TLS（`APP_DOMAIN`）。
- 需公网访问时还应：`NOBADY_COOKIE_SECURE=true`、关闭注册（本平台无注册入口）、保持登录限流开启。
- worker 需要 `docker.sock` 才能启动一次性工具容器，等价宿主 root 权限；生产建议改用 rootless Podman 或极薄执行代理（见架构文档 D5）。
- 若 worker 报 docker 权限错误，检查 `DOCKER_GID` 是否等于宿主机 `getent group docker` 的 gid（entrypoint 也会按 socket 实际 gid 补组）。
- 下载/预览默认由后端流式转发；要直连 MinIO 请配置浏览器可达的 `NOBADY_S3_PUBLIC_ENDPOINT_URL`（否则预签名地址指向内部 `minio:9000`，浏览器不可达）。
- 日志为容器 json-file（10m × 3）：`docker compose logs -f backend worker`。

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

## 已实现能力

| 能力 | 状态 | 入口 |
|---|---|---|
| 健康检查 | P0 | `GET /api/v1/health`、`/health/ready` |
| 单用户鉴权 | P0 | `POST /api/v1/auth/login` |
| 工具注册 | P0 | `ext/*/tool.yaml` → `GET /api/v1/tools` |
| 任务闭环 | P0 | 上传 → 排队 → worker → 容器执行 → 产物入库/下载 |
| 任务事件 | P0 | SSE + 历史查询，前端任务详情实时展示 |
| 事件广播降级 | P0 | Redis 缺失时 SSE 自动降级为轮询 |
| 文件转换 | **P1** | `convert-document`：Pandoc + LibreOffice，md/docx/html/txt/epub/pdf 互转 |
| 资料库 | **P1** | 上传、列表、详情、搜索、标签、预览、下载 |
| 产物归档 | **P1** | `POST /jobs/{id}/archive`，引用同一 blob 不复制文件 |
| 内容去重 | **P1** | sha256 内容寻址；上传按 `(sha256, title)`、归档按 `source_artifact_id` 幂等 |
| 前端骨架 | **P1** | 工具箱运行页、任务列表/详情（SSE）、资料库列表/详情；工作中心/知识库/扩展中心/博客为占位页 |

尚未实现（按计划后续阶段）：TOTP、API Token、URL 收藏抓取、集合管理、SSE 事件归档、图片/音视频转换、固件提取、SSH、知识库/RAG、扫描类能力。**工作中心 / 知识库 / 博客已完成 P2 设计与契约（见 [docs/p2-design.md](docs/p2-design.md)），代码待实施。**

## 实际验证结果（P1）

在无 Docker 的沙箱环境中用 sqlite + `local` 执行器 + 真实 pandoc/libreoffice 验证：

- `uv run ruff check .` / `uv run ruff format --check .`：通过
- `uv run mypy app`：通过（31 个源文件）
- `uv run pytest -q`：**23 passed**（P0 的 15 个测试无回归 + 资料库 6 个 + 转换 2 个）
- `uv run alembic upgrade head`：sqlite 建表成功（15 张业务表 + alembic_version）；`alembic upgrade head --sql` 可生成 PostgreSQL DDL
- 真实 HTTP 回归（`local` 执行器）：
  1. 空文件上传返回 `400 invalid_params`；超出 manifest `accept` 的 MIME 返回 `400`
  2. 上传 21 条资料后 `limit=20&offset=20` 分页正确、两页无重叠
  3. 移除某资料全部标签后，零计数标签不再出现在 `GET /tags`
  4. 登录 → docx 提交 `convert-document` → worker 产出 PDF，下载校验 `%PDF` 与 sha256
  5. 归档产物 → 重复归档幂等 → `GET /assets?source_job_id=...` 可回查
  6. 标签检索、PDF 预览、资料下载 sha256 全部一致
  7. 同一 docx 重复上传：`deduplicated` 由 `false` → `true`，复用同一资料条目
- 前端无头浏览器验收（Chrome + Puppeteer）：空文件错误条在弹窗内可见、资料库第 2 页可达、转换工具默认值显示 `pdf`、任务详情刷新后仍显示已归档条目、后端 500 时登录页提示「服务暂不可用」、控制台错误 **0** 条
- 全新克隆复现：`git clone` → `cd backend && cp .env.example .env && uv sync && uv run alembic upgrade head` 自动创建 `backend/var/` 并建库成功，克隆内 `pytest` 23 passed；前端 `pnpm install --frozen-lockfile && pnpm typecheck` 通过
- `pnpm lint` / `pnpm typecheck` / `pnpm test`（4 passed）/ `pnpm build`：通过（12 个路由，含 `/jobs/[id]`、`/library/[id]`、`/toolbox/[tool]`）

复现命令见 [docs/p1-todos.md](docs/p1-todos.md) 与下方「本地开发」；完整验证日志见 `dist/p1-http-verification.log`、`dist/p1-ui-verification.log`（交付产物，不在 Git 中）。

## 备份与恢复演练（P1）

```bash
# 备份：自动识别本地 sqlite 或 compose（PostgreSQL + MinIO）
deploy/backup.sh
# 强制指定模式
BACKUP_MODE=local deploy/backup.sh
BACKUP_MODE=compose deploy/backup.sh

# 恢复演练：还原最近一次本地备份到临时目录，校验数据库完整性与全部 blob 哈希
deploy/restore-drill.sh
deploy/restore-drill.sh deploy/backups/<时间戳>
```

- 本地模式产物：`db.sqlite`、`blobs.tar.gz`、`stats.json`、`SHA256SUMS`。
- compose 模式产物：`postgres.sql`（`pg_dump`）、`minio-data.tar.gz`（MinIO 数据卷）、`SHA256SUMS`；`.env` 与主密钥不随备份保存，需离线单独保管。
- 恢复演练会执行 `PRAGMA integrity_check`，并逐个比对 `blobs` 表中 sha256 与还原文件内容。
- **实际演练结果（2026-12-22，本沙箱）**：对 P1 真实数据（`jobs=1`、`blobs=23`、`lib_assets=24`、`tags=4`）执行本地备份并还原到临时目录，`integrity_check=ok`，23 个 blob 的 sha256 全部一致，演练通过；日志见 `dist/p1-backup-drill.log`。
- compose 灾难恢复：先恢复 `deploy/.env`，`docker compose up -d postgres minio`，再 `psql` 导入 `postgres.sql`、把 `minio-data.tar.gz` 解回数据卷，最后启动 `backend/worker/frontend`。

## 已知问题与限制

1. **Docker Compose 未在本沙箱实际启动**（沙箱无 Docker daemon）。rc1 只做了配置静态校验（`docker compose config` / `caddy validate`），镜像构建与容器实跑需在目标机首次部署时完成，详见 [发布说明 v0.1.0-rc1](docs/release-v0.1.0-rc1.md)。
2. `local` 执行器无隔离，只用于开发与测试；生产必须 `NOBADY_EXECUTOR=docker`。
3. **P1 转换工具只覆盖 Pandoc + LibreOffice**：沙箱无 libvips/ImageMagick/FFmpeg，图片/音视频转换未纳入；`doc/xls/ppt` 旧二进制格式只支持转 PDF。
4. 资料库 P1 只做「上传 + 任务产物归档」；URL 收藏/抓取、集合（`collections` 表已建）接口未开放。
5. 预览仅支持图片、PDF、文本/JSON 四类，超过 `NOBADY_MAX_PREVIEW_BYTES`（默认 20MiB）需下载查看。
6. SSE 的 `cursor` 基于 `job_events.id`，事件表暂未做归档；Redis 缺失时每 0.8s 轮询数据库。
7. 未实现 TOTP 二次验证、API Token（均列入 P1/P4 待办）；备份脚本目前完整验证的是本地 sqlite 模式，compose 模式需在有 Docker 的主机首次实跑。

## 文档

- [发布说明 v0.1.0-rc1](docs/release-v0.1.0-rc1.md)（部署候选版本：变更、启动步骤、验证结果、回滚、首次部署检查清单）
- [P2 设计](docs/p2-design.md)（工作中心 / 知识库 / 博客：数据模型、API 契约、前端路由、验收与 ADR，设计冻结待实施）
- [P2 待办与接入点](docs/p2-todos.md)（给全栈工程师的实施顺序、契约注意点与验收清单）
- [P2 OpenAPI 目标稿](docs/openapi-p2-draft.json)（设计稿，非运行时快照）
- [架构基线 v1.0](docs/architecture-v1.0.md)（含 ADR-P0 决策冻结）
- [接口契约 v1](docs/api-contract-v1.md)（错误体、状态机、SSE、manifest）
- [OpenAPI 快照](docs/openapi-v1.json)（由 FastAPI 生成，运行时 `/api/v1/docs` 可交互调试）
- [开发规范](docs/conventions.md)（分支、提交、风格、模块边界）
- [P1 待办与接入点](docs/p1-todos.md)（给全栈工程师）
