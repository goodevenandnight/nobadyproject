# nobadyproject

私用工具与知识平台。当前 **P2 测试版本（v0.2.0）**：在 P1「文件转换 → 资料库归档 → 检索」之上，补齐 **工作中心**（项目/任务/交付物引用/工作日志）、**知识库**（Markdown + `[[双链]]` + 反链 + 搜索）与 **博客**（草稿 → 发布 → 独立静态公开站 → 下线）三条闭环，P2 设计与契约见 [P2 设计](docs/p2-design.md)、[接口契约 v1 §5](docs/api-contract-v1.md)。

P3 工具箱补强（**固件提取**）在 `feature/p3-toolbox` 分支开发：复用既有 `tool.yaml` + runner 机制，新增格式/分区识别、递归解包、结构化报告与可下载提取包，详见 [P3 设计](docs/p3-design.md)、[接口契约 v1 §6](docs/api-contract-v1.md)。

- 技术栈：Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic｜TypeScript + Next.js（App Router）+ Ant Design｜PostgreSQL 16｜Redis 7｜MinIO（S3 兼容）
- 部署形态：单台 Linux 主机 + Docker Compose；私用平台默认不直接暴露公网（Tailscale/WireGuard 或 Caddy 反代 + 全站登录）
- 架构基线：[docs/architecture-v1.0.md](docs/architecture-v1.0.md)（v1.0 决策冻结版）

## 目录结构

```
backend/            FastAPI 应用 + worker（同镜像、不同入口）
  app/api/          auth / health / tools / jobs / artifacts / assets / tags / work / kb / blog 路由
  app/services/     storage / manifest / executor / jobs / events / audit / library
                    + tagging / markdown / work / kb / references / blog / blog_site（P2）
  app/templates/blog/  公开站 Jinja2 模板 + blog.css（无 JS）
  app/models.py     core 表 + lib_* 资料库表 + work_* / kb_* / blog_*（P2）
  alembic/          迁移（0001 core、0002 library、0003 work、0004 kb、0005 blog）
  tests/            pytest（sqlite + local 执行器，无需 Docker；含 P2 三模块测试）
frontend/           Next.js：登录、工具箱、任务（SSE）、资料库、工作中心、知识库、博客后台
runners/hash/       示例工具镜像（python:3.12-alpine）
runners/convert/    文件转换镜像（Pandoc + LibreOffice + 中文字体）
runners/firmware/   固件提取镜像（内置解包器 + SquashFS/ext/DTB 等原生工具）
ext/hash/tool.yaml          示例适配器 manifest（L2 契约）
ext/convert-document/tool.yaml  文档转换 manifest（Pandoc / LibreOffice）
ext/firmware-extract/tool.yaml  固件提取 manifest（P3）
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

# 1) 构建工具镜像（manifest 中 image 为 nobady/runner-hash:0.1 / nobady/runner-convert:0.1 / nobady/runner-firmware:0.1）
docker compose --profile runners build runner-hash runner-convert runner-firmware

# 2) 启动全部服务（postgres/redis/minio/backend/worker/frontend）
docker compose up -d --build

# 3) 检查
curl -s http://127.0.0.1:8000/api/v1/health/ready
curl -s http://127.0.0.1:8000/api/v1/health | grep version   # 应为发布版本 0.2.0
docker compose ps                                            # backend/worker/frontend 应为 healthy
# 浏览器访问 http://127.0.0.1:3000 ，用 NOBADY_ADMIN_USERNAME / NOBADY_ADMIN_PASSWORD 登录
```

- 端口只绑定 `127.0.0.1`：远程访问请用 Tailscale/WireGuard，或启用 `--profile proxy` 由 Caddy 提供 TLS（`APP_DOMAIN`）。
- 需公网访问时还应：`NOBADY_COOKIE_SECURE=true`、关闭注册（本平台无注册入口）、保持登录限流开启。
- worker 需要 `docker.sock` 才能启动一次性工具容器，等价宿主 root 权限；生产建议改用 rootless Podman 或极薄执行代理（见架构文档 D5）。
- 若 worker 报 docker 权限错误，检查 `DOCKER_GID` 是否等于宿主机 `getent group docker` 的 gid（entrypoint 也会按 socket 实际 gid 补组）。
- 下载/预览默认由后端流式转发；要直连 MinIO 请配置浏览器可达的 `NOBADY_S3_PUBLIC_ENDPOINT_URL`（否则预签名地址指向内部 `minio:9000`，浏览器不可达）。
- 日志为容器 json-file（10m × 3）：`docker compose logs -f backend worker`。
- **P2 博客公开站**：`backend` 把静态文件写入 `blogdist` 卷，`caddy` 以只读方式在同一卷上做纯静态 `file_server`；启用 `--profile proxy` 并设置 `APP_DOMAIN` / `BLOG_DOMAIN` 后，`https://blog.<domain>` 与平台主站完全隔离（无 Cookie、无 `/api`）。CSP 等安全响应头在 [deploy/Caddyfile](deploy/Caddyfile) 中定义。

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

本地默认博客静态目录是 `backend/var/blog-site/`（`NOBADY_BLOG_DIST_DIR`）。发布文章后用任意静态服务器预览公开站：

```bash
cd backend && python3 -m http.server 8081 --directory var/blog-site
# http://localhost:8081/ 首页 · /posts/<slug>.html · /tags/<标签>.html · /feed.xml
```

公开站只包含 `status=published` 的文章，渲染在白名单目录内完成（临时目录原子替换）。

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
| 固件提取 | **P3** | `firmware-extract`：格式/分区识别、递归解包、结构化报告与提取包 |
| 资料库 | **P1** | 上传、列表、详情、搜索、标签、预览、下载 |
| 产物归档 | **P1** | `POST /jobs/{id}/archive`，引用同一 blob 不复制文件 |
| 内容去重 | **P1** | sha256 内容寻址；上传按 `(sha256, title)`、归档按 `source_artifact_id` 幂等 |
| 前端骨架 | **P1** | 工具箱运行页、任务列表/详情（SSE）、资料库列表/详情 |
| 工作中心 | **P2** | 项目/任务/交付物引用/工作日志四表；进度与统计实时计算，无执行端点 |
| 知识库 | **P2** | 笔记 CRUD、`[[双链]]`/别名/红链、反链、搜索（标题/正文/标签）、`asset://` 引用 |
| 博客后台 | **P2** | 草稿编辑、服务端预览与警告、publish/unpublish 唯一状态入口 |
| 博客公开站 | **P2** | Jinja2 静态渲染（index/posts/tags/archive/about/feed.xml），Caddy 独立域名只读托管 |
| 资料反查 | **P2** | `GET /assets/{id}/references`：被哪些笔记与工作项引用 |

尚未实现（按计划后续阶段）：TOTP、API Token、URL 收藏抓取、集合管理、SSE 事件归档、图片/音视频转换、SSH、知识库向量检索/RAG、扫描类能力。工作中心/知识库/博客已在 P2 落地；固件提取已在 P3 分支落地；扩展中心仍为占位页。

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

## 实际验证结果（P2，2026-12-22）

本沙箱**没有 Docker daemon**，因此 P2 用 sqlite + local 存储 + 本地静态服务器 + 无头 Chrome 完成真实验证；PostgreSQL/Caddy/Compose 只做了迁移 DDL 与配置静态校验，未实跑（见「已知问题」）。

- 后端质量门禁：`ruff check` / `ruff format --check` 通过，`mypy app` 通过（42 个源文件）
- `uv run pytest -q`：**83 passed**（P1 的 23 个测试无回归 + P2 60 个）
- 迁移：`alembic upgrade head` 新建 26 张表（0003 work / 0004 kb / 0005 blog）；`downgrade 0002_library` 后 10 张 P2 表全部移除，再 `upgrade head` 恢复；`alembic upgrade head --sql` 生成 PostgreSQL DDL（含 `ck_work_links_owner` 与两个部分唯一索引 `uq_work_links_item/project`）
- OpenAPI：运行时 `GET /api/v1/openapi.json` 共 **46 个路径 / 70 个 schema**，快照已重建到 [docs/openapi-v1.json](docs/openapi-v1.json)
- 三闭环 HTTP 真实验证 **36/36 通过**（`dist/p2-http-verification.log`）：
  1. 建项目 → 3 个任务 → 引用资料与笔记 → 全部完成（进度 100%）→ 项目 completed；`GET /assets/{id}/references` 同时返回笔记与工作项
  2. 写笔记 → `[[双链]]` / 别名 / 红链 → 反链 → 搜索与标签筛选 → 预览转义脚本
  3. 笔记转草稿（首次 201、重复 200 幂等）→ 发布 → 公开站文章页与 RSS（无 `Set-Cookie`、无 `/api`、不泄露 UUID）→ 下线后 404
- 契约负例：`limit=101` → 422 统一错误体；PATCH `status` → 400；重复引用 → 409 `work_link_exists`；`asset://` 发布 → 409 `blog_private_reference`；工作中心 11 个路径中无执行/扫描端点
- 前端：`pnpm lint` / `typecheck` / `test`（14 passed）/ `build`（20 条路由）通过；无头 Chrome（真实登录）端到端 **18/18 通过**、控制台错误 **0**，截图在 `dist/p2-ui/`（`dist/p2-ui-verification.log`）
- 备份演练：对 P2 真实数据（work_projects=1、work_items=3、work_links=2、work_logs=1、kb_notes=3、kb_links=2、blog_posts=2、blobs=1）执行本地备份 + 还原，`integrity_check=ok`、blob sha256 一致；v0.2.0 起备份同时包含 `blog-site.tar.gz`（也可 `POST /api/v1/blog/rebuild` 重建）

## 实际验证结果（P3，2026-12-23）

本沙箱**没有 Docker daemon**，因此 P3 的固件提取用 sqlite + `local` 执行器 + 合成固件样本完成真实验证；`runner-firmware` 镜像只做了 Dockerfile 静态审查，镜像构建与容器实跑需在目标机执行 `docker compose --profile runners build runner-firmware`。

- 后端质量门禁：`ruff check` / `ruff format --check` 通过；`mypy app` 通过（42 个源文件）
- `uv run pytest -q`：**102 passed**（含 P3 新增 18 个：runner 单测 12 + 任务/契约/安全 6）
- 前端：`pnpm lint` / `typecheck` / `test`（16 passed，新增固件树辅助 2 个）/ `build`（20 条路由）通过
- 真实 HTTP 闭环 **32/32 通过**（`dist/p3-http-verification.log`，API + worker + sqlite + local 执行器）：
  1. 登录 → `GET /tools` 可见 `firmware-extract`（`network=none`、3 个输出、默认 depth=4）
  2. 上传合成 `initramfs.cpio.gz` → 任务 `succeeded` → 产物固定为 `report.json` / `summary.txt` / `extracted.zip`
  3. 下载报告：`input.format=gzip`，文件树含 `initramfs.cpio.d/rootfs/etc/passwd`；zip 可解出 passwd；summary 含「固件提取报告」
  4. SSE 历史含「开始执行工具」「[extract]」「任务完成」
  5. 路径穿越 zip：任务成功但报告 `partial` + `unsafe_path`，提取包不含 `../../evil.txt`，仅保留安全文件
  6. 2 MiB zip bomb + 1 MiB 预算：报告 `partial` + `budget_exceeded`，未写出超限文件
  7. 损坏 gzip：任务 `failed`，`error_message` 含「解压失败」，无产物
  8. 未知格式：任务 `succeeded`，报告 `partial` + `unknown_format`
  9. `depth=0` → 400 `invalid_params`；未登录访问工具列表 → 401
- 前端无头 Chrome 验收（真实登录）：任务详情「固件提取报告」卡片、概览/文件树/分区/警告/原始报告 5 个页签、文件树可见 `rootfs/etc/passwd`、`extracted.zip` 下载按钮均正常，控制台错误 **0**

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

- 本地模式产物：`db.sqlite`、`blobs.tar.gz`、`blog-site.tar.gz`、`stats.json`、`SHA256SUMS`。
- compose 模式产物：`postgres.sql`（`pg_dump`）、`minio-data.tar.gz`（MinIO 数据卷）、`blog-site.tar.gz`（`blogdist` 卷）、`stats.txt`（各表行数）、`SHA256SUMS`；`.env` 与主密钥不随备份保存，需离线单独保管。
- 恢复演练会执行 `PRAGMA integrity_check`，逐个比对 `blobs` 表中 sha256 与还原文件内容，并校验 `blog-site.tar.gz` 可读。
- P2 起 `stats.json` 统计 `work_projects/work_items/work_links/work_logs/kb_notes/kb_links/kb_note_tags/kb_note_assets/blog_posts/blog_post_tags`；博客静态站产物随备份保存（`blog-site.tar.gz`），产物异常时仍可用 `POST /api/v1/blog/rebuild` 重建。
- **实际演练结果（2026-12-22，本沙箱）**：对 P1 真实数据（`jobs=1`、`blobs=23`、`lib_assets=24`、`tags=4`）执行本地备份并还原到临时目录，`integrity_check=ok`，23 个 blob 的 sha256 全部一致，演练通过；日志见 `dist/p1-backup-drill.log`。P2 复验见 [发布说明 v0.2.0](docs/release-v0.2.0.md)（含 `blog_posts=1` 与 `blog-site.tar.gz` 12 条目校验）。
- compose 灾难恢复：先恢复 `deploy/.env`，`docker compose up -d postgres minio`，再 `psql` 导入 `postgres.sql`、把 `minio-data.tar.gz` / `blog-site.tar.gz` 解回对应数据卷，最后启动 `backend/worker/frontend`。

## 已知问题与限制

1. **Docker Compose 未在本沙箱实际启动**（沙箱无 Docker daemon）。v0.2.0 做了配置静态校验（`docker compose config` 含全 profile / `caddy validate` / 干净库迁移 / 备份演练 / CSP 运行检查），镜像构建与容器实跑需在目标机首次部署时完成，详见 [发布说明 v0.2.0](docs/release-v0.2.0.md)。
2. `local` 执行器无隔离，只用于开发与测试；生产必须 `NOBADY_EXECUTOR=docker`。
3. **P1 转换工具只覆盖 Pandoc + LibreOffice**：沙箱无 libvips/ImageMagick/FFmpeg，图片/音视频转换未纳入；`doc/xls/ppt` 旧二进制格式只支持转 PDF。
4. 资料库 P1 只做「上传 + 任务产物归档」；URL 收藏/抓取、集合（`collections` 表已建）接口未开放。
5. 预览仅支持图片、PDF、文本/JSON 四类，超过 `NOBADY_MAX_PREVIEW_BYTES`（默认 20MiB）需下载查看。
6. SSE 的 `cursor` 基于 `job_events.id`，事件表暂未做归档；Redis 缺失时每 0.8s 轮询数据库。
7. 未实现 TOTP 二次验证、API Token（均列入 P1/P4 待办）；备份脚本目前完整验证的是本地 sqlite 模式，compose 模式需在有 Docker 的主机首次实跑。
8. **P2 发布准备未实跑 Docker/PostgreSQL**（沙箱无 Docker daemon）：`docker compose config`（含全 profile）、`caddy validate`、干净库迁移、备份/恢复演练、CSP 与站点隔离已用独立二进制与真实 Chromium 验证；镜像构建、容器启动与 Caddy 证书签发仍需目标机首次部署时确认，详见 [发布说明 v0.2.0](docs/release-v0.2.0.md)。
9. 双链出边按 `target_key` 去重（`kb_links` 唯一约束）：`[[B]]` 与 `[[B|别名]]` 共用一条边，别名只在渲染层生效；这与 P2 设计 §8.2 的「出链 3 条」示例措辞不一致，实现以数据模型约束为准。
10. `kb_note_assets` 对 `lib_assets` 有外键，因此**已保存**的资料引用总是 `resolved=true`；`resolved=false` 只出现在 `/kb/preview`（正文引用了不存在的资料）。删除资料后引用行由外键级联清理。
11. 博客静态站构建使用进程内 `asyncio.Lock`，假设单 backend 实例；多实例部署需要分布式锁或专用构建进程。
12. 工作中心前端第三个 Tab 展示「工作日志」（契约没有全局引用列表端点），项目级/任务级引用在项目详情的「资料」Tab 内按两条分组展示。
13. **固件提取的外部后端取决于镜像**：`runners/firmware` 镜像内置 `unsquashfs`、`debugfs`、`dtc`、`zstd`、`lz4`、`cpio`；JFFS2/UBI/CramFS 与 7z/RAR 需要额外后端，缺失时报告标记 `skipped` 并继续，不视为任务失败。
14. 固件提取的 `ext` 走 `debugfs` 且只对 ≤32 MiB 镜像启用；UBI/JFFS2 当前以识别为主，提取需在镜像中补 `jefferson` / `ubi-reader`。`local` 执行器无隔离，仅用于合成样本与可信输入。
15. 解包预算（深度/文件数/总字节/包字节）由 runner 强制执行；外部文件系统工具在写出阶段无法预知最终体积，预算在扫描阶段生效，因此仍建议用一次性容器并限制 `NOBADY_JOB_ROOT` 所在磁盘配额。

## 文档

- [发布说明 v0.2.0](docs/release-v0.2.0.md)（P2 变更、升级步骤、验证结果、回滚与已知问题）
- [发布说明 v0.1.0-rc1](docs/release-v0.1.0-rc1.md)（P1 部署候选版本）
- [P2 设计](docs/p2-design.md)（工作中心 / 知识库 / 博客：数据模型、API 契约、前端路由、验收与 ADR）
- [P3 设计](docs/p3-design.md)（固件提取：格式矩阵、产物组织、报告契约、安全边界、测试与 ADR）
- [P2 待办与接入点](docs/p2-todos.md)（实施顺序、契约注意点与验收清单，已完成）
- [P2 OpenAPI 目标稿](docs/openapi-p2-draft.json)（设计稿，保留作历史对照；运行时快照见 openapi-v1.json）
- [架构基线 v1.0](docs/architecture-v1.0.md)（含 ADR-P0 决策冻结）
- [接口契约 v1](docs/api-contract-v1.md)（错误体、状态机、SSE、manifest）
- [OpenAPI 快照](docs/openapi-v1.json)（由 FastAPI 生成，运行时 `/api/v1/docs` 可交互调试）
- [开发规范](docs/conventions.md)（分支、提交、风格、模块边界）
- [P1 待办与接入点](docs/p1-todos.md)（给全栈工程师）
