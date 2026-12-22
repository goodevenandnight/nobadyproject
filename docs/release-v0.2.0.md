# 发布说明 v0.2.0（P2：工作中心 / 知识库 / 博客）

发布日期：2026-12-22
分支：`feature/p2-core`（基于 `feature/p1-mvp` @ `ac42e21`）
运行时版本号：`NOBADY_VERSION=0.2.0`（`GET /api/v1/health` 返回）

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
# 2) 首次升级前备份
./backup.sh
# 3) 拉取新镜像/代码后重建
docker compose up -d --build          # backend 启动时自动 alembic upgrade head
# 4) 如需公网博客：启用 proxy profile 并提供域名
docker compose --profile proxy up -d caddy
```

- `blogdist` 为命名卷；若使用宿主目录挂载，请保证 backend 可写、caddy 只读。
- 升级后打开 `/blog`，点击「重建静态站」验证 `dist_dir` 可写。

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

## 5. 验证结果（本沙箱，2026-12-22）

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
| 验收缺陷 D-01 | 已修复：P2 时间戳改为应用层微秒写入（sqlite `CURRENT_TIMESTAMP` 仅秒级）+ 分页测试改全量断言；`test_search_and_pagination` 连续 10 次通过 |

## 6. 回滚

1. 先备份：`deploy/backup.sh`。
2. 代码回退到 `v0.1.0-rc1` 镜像/提交。
3. 数据库：`alembic downgrade 0002_library`（会删除 P2 的 10 张表与数据）。
4. 清理静态站：删除 `blogdist` 卷或 `backend/var/blog-site`。
5. 移除 Caddy 的 `BLOG_DOMAIN` 站点块与只读卷（否则空目录返回 404）。

## 7. 已知问题与限制

1. **未实跑 Docker / Caddy / PostgreSQL**：`docker compose config` 与 `caddy validate` 未在本沙箱执行（无 Docker/Caddy 二进制）；需目标机首次部署验证。
2. 双链出边按 `target_key` 去重：`[[B]]` 与 `[[B|别名]]` 只保留一条边，别名在渲染层生效；P2 设计 §8.2 的「出链 3 条」示例按数据模型约束收敛为 2 条。
3. `kb_note_assets` 外键保证已保存引用必然 `resolved=true`；`resolved=false` 只出现在 `/kb/preview`。
4. 静态站构建锁为进程内 `asyncio.Lock`，仅支持单 backend 实例；多实例需分布式锁或独立构建进程。
5. 中文标题无法生成 ASCII slug，自动回退为 `note-<id8>`；发布后 slug 锁定，需要更友好的 URL 应在草稿阶段手填。
6. 工作中心前端第三个 Tab 为「工作日志」（契约没有全局引用列表端点），引用在项目详情「资料」Tab 内分组展示。
7. 博客公开站的标签页文件名使用原始标签（拒绝 `/`、`\`、`..`、控制字符）；非法标签仍显示为纯文本标签但不生成页面。
8. 公开站无评论、搜索、分页（首页仅最近 20 篇，另有归档页）；RSS 仅在配置 `NOBADY_BLOG_BASE_URL` 时输出绝对链接。
9. P1 表（`blobs`/`lib_assets`/`jobs` 等）仍使用数据库 `CURRENT_TIMESTAMP`（秒级）；P2 表已改为应用层微秒时间戳，后续如需统一可单独迁移。

## 8. 首次部署检查清单

- [ ] `deploy/.env` 已合并 P2 变量，`NOBADY_SECRET_KEY` 未复用示例值
- [ ] 升级前备份完成，且 `restore-drill.sh` 通过
- [ ] `alembic upgrade head` 成功（backend 启动日志无迁移错误）
- [ ] `blogdist` 卷可写（发布测试文章后出现 `index.html`）
- [ ] `BLOG_DOMAIN` 解析正确，Caddy 能签发证书
- [ ] 公开站响应无 `Set-Cookie`、`/api/v1/*` 返回 404
- [ ] 发布含 `asset://` 的文章被 409 拒绝
- [ ] 下线文章后公开站返回 404，首页/RSS 不再出现
- [ ] `/work` 与 `/knowledge` 在移动端宽度下可用（1440 宽已验收）
