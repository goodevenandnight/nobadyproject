# 发布说明 v0.2.0（P2：工作中心 / 知识库 / 博客）

发布日期：2026-12-22　发布准备完成：2026-12-23
分支：`feature/p2-core`（基于 `feature/p1-mvp` @ `ac42e21`）
代码基线：`91ed0e8`（P2 验收通过）；本次发布准备在其之上追加 4 个部署修复 + 文档更新
运行时版本号：`NOBADY_VERSION=0.2.0`（`GET /api/v1/health` 返回）
镜像 tag：`nobady/backend:0.2.0`、`nobady/frontend:0.2.0`（runner 镜像仍为 `0.1`）

## 1. 版本定位

在 P1「文件转换 → 资料库归档 → 检索」之上补齐三条可闭环的日常主线：

1. **工作中心**：项目 → 任务 → 交付物/资料引用 → 完成，配套工作日志与实时进度。
2. **知识库**：Markdown 笔记 + `[[双链]]` + 反链 + 标签/搜索，`asset://` 引用资料库。
3. **博客**：笔记/后台草稿 → 发布校验 → 静态站渲染 → 独立域名公开阅读 → 下线。

P2 只做「记录与沉淀」，**没有任何执行、扫描、抓取能力**：工作中心接口集中在 `/api/v1/work`，全部为 CRUD。

## 2. 变更清单

### 后端（FastAPI）

- 新增迁移：`0003_work_schema`、`0004_kb_schema`、`0005_blog_schema`（10 张新表）。
- 新增模型：`work_projects / work_items / work_links / work_logs`、`kb_notes / kb_links / kb_note_tags / kb_note_assets`、`blog_posts / blog_post_tags`。
- 新增服务：
  - `services/tagging.py`：标签归一化/整体替换/按 scope 统计（P1 资料库改为复用）。
  - `services/markdown.py`：markdown-it-py 渲染，`html=False` + 协议白名单 + 双链/`asset://` 渲染；KB 预览、博客预览、公开站共用。
  - `services/work.py`：项目/任务/引用/日志/汇总，状态机、逾期计算（`NOBADY_TIMEZONE`）、删除保护。
  - `services/kb.py`：标题归一化唯一、出边重建、反链、搜索、资料引用、转博客草稿。
  - `services/references.py`：`GET /assets/{id}/references` 只读聚合。
  - `services/blog.py` / `services/blog_site.py`：发布校验、状态补偿、Jinja2 静态站构建（临时目录 + 原子替换）。
- 新增路由：`/api/v1/work/*`（11 组路径）、`/api/v1/kb/*`（9 组）、`/api/v1/blog/*`（7 组）、`/api/v1/assets/{id}/references`；`/tags` 增加 `scope`。
- SQLite 连接统一 `PRAGMA foreign_keys=ON`，与 PostgreSQL 的外键/级联语义对齐。
- 新增依赖：`markdown-it-py>=3.0`、`jinja2>=3.1`。

### 前端（Next.js）

- 新增页面：`/work`、`/work/projects/[id]`、`/knowledge`、`/knowledge/new`、`/knowledge/[id]`、`/knowledge/[id]/edit`、`/blog`、`/blog/new`、`/blog/[id]`；资料库详情新增「被引用」区块。
- 新增组件：`MarkdownPreview`（只注入服务端 HTML）、`NoteEditor`（300ms 防抖预览）、`BlogEditor`（发布/下线/预览警告）、`WorkStatusTag`。
- 导航：`任务` → `执行任务`，`博客入口` → `博客`，版本标记 P1 → P2。
- 状态文案/进度色/逾期展示抽到 `lib/work.ts`，slug 规则抽到 `lib/blog.ts`，均有 vitest 覆盖。

### 部署

- `deploy/docker-compose.yml`：
  - backend 写 `blogdist` 卷到 `/srv/blog`；caddy 只读挂载同一卷。
  - 新增 `BLOG_DOMAIN`、`NOBADY_BLOG_*` 环境变量；`NOBADY_VERSION` 默认 `0.2.0`。
- `deploy/Caddyfile`：新增博客独立站点块（`root /srv/blog` + `file_server`，CSP/nosniff/no-referrer，无反向代理、无 `/api`）。
- `deploy/.env.example`、`backend/.env.example`：补齐 P2 变量与说明。
- `deploy/backup.sh`：`stats.json` 统计新增 P2 表；注释说明静态站为派生数据、恢复后重建。

### 发布准备修复（部署审查发现，本次追加）

| 提交 | 类型 | 内容 |
|---|---|---|
| `1eaa042` | fix(backend) | **静态站发布在容器里必然失败**：`/srv/blog` 是卷挂载点，无法 rename（EBUSY），且临时目录建在 root 属主的 `/srv`。改为挂载点时在卷内建 `.build-*` 临时目录并「清空 + 搬入」，非挂载点保持原子替换；新增回归测试 |
| `f6a8109` | fix(deploy) | **blogdist 卷属主**：Docker 以 root 创建卷，backend 以 appuser 运行不可写；entrypoint 在 root 阶段 chown 给 appuser（Caddy 侧仍只读）。同时镜像 tag 对齐 `0.2.0`，并给 frontend 补 `nobady/frontend:0.2.0` |
| `ec6f146` | fix(deploy) | **备份覆盖 P2**：本地/compose 模式均产出 `blog-site.tar.gz`（compose 缺卷时告警跳过）、compose 增加 `stats.txt`；`restore-drill` 容错读取 P2 表计数并校验静态站包可读 |
| `2690a1d` | feat(deploy) | **CSP 与公开站加固**：平台站新增 CSP（`'unsafe-inline'` 仅为 Next 内联脚本/antd cssinjs 所需），博客站补 HSTS/Permissions-Policy，`file_server` 隐藏 `.build-*`；隔离边界不变（无反代/无 Cookie/无 `/api`） |

## 3. 数据与迁移

- 新表共 10 张；`work_links` 使用 `CHECK ((project_id IS NULL) <> (item_id IS NULL))` 与两个部分唯一索引（`uq_work_links_item` / `uq_work_links_project`）。
- 跨模块引用只存 `target_type + target_id`，不建外键；目标删除后引用保留并返回 `resolved=false`（工作中心）或未解析双链（知识库）。
- 级联规则：项目删除 → 任务/项目级引用/日志；任务删除 → 引用、日志 `item_id=null`；笔记删除 → 其出边/标签/资料引用，入链保留为红链；文章删除仅限草稿。
- 降级会**删表删数据**：`alembic downgrade 0002_library` 前必须先备份。

## 4. 升级步骤

### Docker Compose

```bash
cd deploy
# 1) 合并 .env.example 中新增的 P2 变量（至少 BLOG_DOMAIN / NOBADY_BLOG_BASE_URL）
# 2) 首次升级前备份（含 P2 表；有 blogdist 卷时同时打包静态站）
./backup.sh
# 3) 拉取新镜像/代码后重建
docker compose up -d --build          # backend 启动时自动 alembic upgrade head
# 4) 如需公网博客：启用 proxy profile 并提供域名
docker compose --profile proxy up -d caddy
```

- `blogdist` 为命名卷，只有 backend 可写（entrypoint 会 chown 给 appuser）、Caddy 只读；若改用宿主目录挂载，同样保证 backend 可写、caddy 只读。
- 升级后打开 `/blog`，点击「重建静态站」验证 `dist_dir` 可写；公开站 `https://<BLOG_DOMAIN>/` 应返回 200。
- 备份卷名如与默认不同：`NOBADY_MINIO_VOLUME` / `NOBADY_BLOG_VOLUME`（默认 `nobady_miniodata` / `nobady_blogdist`）。

### 本地（sqlite）

```bash
cd backend
cp .env.example .env      # 合并 P2 变量（博客默认开启）
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
cd ../frontend && pnpm install && pnpm dev
# 可选：静态站预览
cd ../backend && python3 -m http.server 8081 --directory var/blog-site
```

## 5. 验证结果

### 5.1 业务验收（2026-12-22，P2 交付时）

无 Docker daemon，使用 sqlite + local 存储 + 本地静态服务器 + 无头 Chrome：

| 项目 | 结果 |
|---|---|
| 后端 ruff / format / mypy | 通过（42 个源文件） |
| `pytest -q` | **83 passed**（P1 23 无回归 + P2 60） |
| 迁移 sqlite | 26 张表；`downgrade 0002_library` 后 P2 表清空，再升级恢复 |
| PostgreSQL DDL（`--sql`） | 26 个 `CREATE TABLE`，含 CHECK 与部分唯一索引 |
| OpenAPI 运行时 | 46 个路径 / 70 个 schema，快照已更新 |
| 三闭环 HTTP | **36/36 通过**（`dist/p2-http-verification.log`） |
| 前端 lint/typecheck/test/build | 通过（14 个单测，20 条路由） |
| 无头 Chrome 端到端 | **18/18 通过**，控制台错误 0（`dist/p2-ui-verification.log`，截图 `dist/p2-ui/`） |
| 备份 + 恢复演练 | `integrity_check=ok`，blob sha256 一致（P2 数据） |
| 验收缺陷 D-01 | 已修复：P2 时间戳改为应用层微秒写入 + 分页测试改全量断言 |

### 5.2 发布准备复验（2026-12-23，本次）

本沙箱**无 Docker daemon**（`docker` 命令不存在），因此镜像构建与容器实跑未执行；
下表中的配置校验、迁移、质量门禁、备份演练与 CSP/隔离检查均为**真实执行**，未使用推断结果。

| 项目 | 方式 | 结果 |
|---|---|---|
| `docker compose config`（默认 profile） | Compose v5.8.1 独立二进制 + `deploy/.env.example` | 通过 |
| `docker compose config`（`--profile '*'`） | 同上（含 caddy / runners） | 通过 |
| 必填变量缺失 | 空 env 文件运行 `config` | 按预期失败并提示「请在 deploy/.env 设置 …」 |
| `caddy validate` | Caddy v2.11.9，`APP_DOMAIN`/`BLOG_DOMAIN` 注入 | `Valid configuration` |
| 运维脚本语法 | `bash -n backup.sh restore-drill.sh entrypoint.sh` | 通过 |
| 干净库迁移 | 新建 sqlite 跑 `alembic upgrade head` | 26 张表，10 张 P2 表全部存在 |
| 后端质量门禁 | ruff / format / mypy / `pytest -q` | 通过，**84 passed**（含新增挂载点回归测试） |
| 前端质量门禁 | `pnpm lint` / `typecheck` / `test` / `build` | 通过（14 单测；22 条路由构建成功，15 个静态页预渲染） |
| 备份（本地模式，真实 P2 数据） | `deploy/backup.sh` | 产出 `db.sqlite`/`blobs.tar.gz`/`blog-site.tar.gz`/`stats.json`/`SHA256SUMS`；stats 含 `blog_posts=1`、`blog_post_tags=1` |
| 恢复演练 | `deploy/restore-drill.sh` | `integrity_check=ok`、PASS；`blog-site.tar.gz` 12 条目可读 |
| 博客发布链路 | 本地 backend + 真实发布 `p2-deploy-check` | 200，生成 5 个页面（index/post/tag/archive/about/feed/css/robots） |
| CSP 与页面渲染 | Caddy 2.11.9 + Next standalone + Chromium 157（CDP 采集 console/CSP） | `/login` `/library` `/knowledge` `/blog` `/work` `/jobs` + 博客首页/文章页：**控制台错误 0、CSP 违规 0**，已登录页面正常渲染 |
| 公开站隔离 | curl 经 Caddy | 博客 `Content-Security-Policy`/HSTS 生效、`/api/v1/health` → **404**、响应 **无 `Set-Cookie`**、`-Server` 生效 |

**仍未验证（需目标机执行）**：镜像构建（backend/frontend/runner-*）、`docker compose up` 容器启动与
healthcheck 收敛、`blogdist` 卷在真实 Docker 下的属主与只读挂载、Caddy 证书签发（ACME/DNS）、
`docker compose` 模式的 `pg_dump` + 卷打包备份。

## 6. 回滚

1. 先备份：`deploy/backup.sh`（v0.2.0 起含 `blog-site.tar.gz`；仍可用 `POST /api/v1/blog/rebuild` 重建）。
2. 代码/镜像回退到 `v0.1.0-rc1`（提交 `ac42e21`，镜像 `nobady/backend:0.1.0`）。
3. 数据库：`alembic downgrade 0002_library`（会删除 P2 的 10 张表与数据，执行前必须已完成备份）。
4. 清理静态站：删除 `blogdist` 卷或 `backend/var/blog-site`。
5. 移除 Caddy 的 `BLOG_DOMAIN` 站点块与只读卷（否则空目录返回 404）。

## 7. 已知问题与限制

1. **未实跑 Docker / PostgreSQL**（沙箱无 Docker daemon）：`docker compose config`（含全 profile）、`caddy validate`、迁移、备份演练、CSP 与公开站隔离已真实执行；镜像构建、容器启动、Caddy 证书签发需目标机首次部署验证。
2. 静态站在卷挂载点场景下改为「清空 + 搬入」，替换过程有秒级非原子窗口（单用户博客可接受）；本地开发路径仍为原子替换。
3. 双链出边按 `target_key` 去重：`[[B]]` 与 `[[B|别名]]` 只保留一条边，别名在渲染层生效；P2 设计 §8.2 的「出链 3 条」示例按数据模型约束收敛为 2 条。
4. `kb_note_assets` 外键保证已保存引用必然 `resolved=true`；`resolved=false` 只出现在 `/kb/preview`。
5. 静态站构建锁为进程内 `asyncio.Lock`，仅支持单 backend 实例；多实例需分布式锁或独立构建进程。
6. 中文标题无法生成 ASCII slug，自动回退为 `note-<id8>`；发布后 slug 锁定，需要更友好的 URL 应在草稿阶段手填。
7. 工作中心前端第三个 Tab 为「工作日志」（契约没有全局引用列表端点），引用在项目详情「资料」Tab 内分组展示。
8. 博客公开站的标签页文件名使用原始标签（拒绝 `/`、`\`、`..`、控制字符）；非法标签仍显示为纯文本标签但不生成页面。
9. 公开站无评论、搜索、分页（首页仅最近 20 篇，另有归档页）；RSS 仅在配置 `NOBADY_BLOG_BASE_URL` 时输出绝对链接。
10. P1 表（`blobs`/`lib_assets`/`jobs` 等）仍使用数据库 `CURRENT_TIMESTAMP`（秒级）；P2 表已改为应用层微秒时间戳，后续如需统一可单独迁移。
11. 平台站 CSP 中 `script-src`/`style-src` 含 `'unsafe-inline'`（Next 内联引导脚本与 antd cssinjs 的现状约束），若要收紧需改用 nonce/hash 方案；博客站 CSP 已是 `default-src 'none'`。

## 8. 首次部署检查清单

环境与密钥
- [ ] `deploy/.env` 已合并 P2 变量（`BLOG_DOMAIN` / `NOBADY_BLOG_BASE_URL` / `NOBADY_BLOG_*`），`NOBADY_SECRET_KEY` 未复用示例值
- [ ] `.env` 未入库；密钥与后台口令离线另存（备份不含 `.env`）
- [ ] `NOBADY_COOKIE_SECURE=true`（走 HTTPS 时）、`NOBADY_VERSION=0.2.0`

升级前
- [ ] 升级前备份完成（`./backup.sh`），`restore-drill.sh` 通过
- [ ] 已记录回滚点：`ac42e21` / `nobady/backend:0.1.0`，并确认 `downgrade 0002_library` 会删 P2 数据

部署与数据
- [ ] `docker compose config` 与 `caddy validate` 在目标机通过
- [ ] 镜像 tag 正确：`nobady/backend:0.2.0`、`nobady/frontend:0.2.0`
- [ ] `alembic upgrade head` 成功（backend 日志无迁移错误；`/health/ready` 为 ok，`version=0.2.0`）
- [ ] `blogdist` 卷属主为 appuser（backend 可写）、Caddy 只读挂载
- [ ] 发布测试文章后 `/srv/blog/index.html` 出现，「重建静态站」返回 200

公开站与安全
- [ ] `BLOG_DOMAIN` 解析正确，Caddy 能签发证书（80/443 可达）
- [ ] 公开站响应无 `Set-Cookie`、`/api/v1/*` 返回 404、`Server` 头已移除
- [ ] 平台站与博客站 CSP/HSTS 响应头与 `deploy/Caddyfile` 一致
- [ ] 发布含 `asset://` 的文章被 409 拒绝；下线文章后公开站与首页/RSS 均不再出现
- [ ] 备份再次实跑（compose 模式）并校验 `SHA256SUMS` 含 `postgres.sql`/`minio-data.tar.gz`/`blog-site.tar.gz`/`stats.txt`
- [ ] `/work` 与 `/knowledge` 在移动端宽度下可用（1440 宽已验收）

## 9. 发布物

- Git bundle：`dist/nobady-v0.2.0.bundle`（`--branches`，含 `feature/p2-core` 等全部分支历史）
- 发布准备补丁：`dist/v0.2.0.patch`（`91ed0e8..HEAD`，即本次部署修复与文档更新）
- 生成命令：

```bash
git bundle create dist/nobady-v0.2.0.bundle --branches
git diff 91ed0e8..HEAD > dist/v0.2.0.patch
```

> 本次未推送远程、未改动 `main`、未强推。
