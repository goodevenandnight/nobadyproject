# P2 待办与接入点（给全栈工程师）

> **实施状态（2026-12-22）**：P2.0–P2.7 已完成，交付于 `feature/p2-core`（v0.2.0）。
> 验证结果见 [release-v0.2.0.md](release-v0.2.0.md)；迁移 head 为 `0005_blog`。
>
> 设计依据：[p2-design.md](p2-design.md)（v1.0 冻结）｜接口契约：[api-contract-v1.md](api-contract-v1.md)｜目标稿：[openapi-p2-draft.json](openapi-p2-draft.json)
> 分支：`feature/p2-core`（基线 `feature/p1-mvp @ ac42e21`）｜本文档只描述任务，不含实现
> 范围：工作中心 + 知识库 + 博客；**不写扫描/执行能力**。

---

## 0. 动手前（10 分钟）

```bash
cd backend && cp .env.example .env && uv sync && uv run alembic upgrade head
uv run pytest -q                     # 基线：23 passed，必须无回归
uv run uvicorn app.main:app --reload --port 8000
# 另开终端
cd frontend && pnpm install && pnpm dev
```

- 基线 `HEAD` 的迁移 head 为 `0002_library`；P2 完成后为 `0005_blog`。
- 新增后端依赖：`markdown-it-py`（Markdown 渲染）、`jinja2`（博客模板）。不要引入 Node 构建或其它 Markdown 渲染库。
- 前端不新增 Markdown 依赖（预览走服务端，见 ADR-P2-9）。

---

## 1. 代码接入点

| 要做的事 | 文件/位置 |
|---|---|
| 新增表 | `backend/app/models.py` + `backend/alembic/versions/0003_work_schema.py`、`0004_kb_schema.py`、`0005_blog_schema.py` |
| 新增端点 | `backend/app/api/work.py`、`kb.py`、`blog.py`；在 `backend/app/api/router.py` 注册 |
| 领域逻辑 | `backend/app/services/work.py`、`kb.py`、`blog.py`；静态站 `blog_site.py`；渲染 `markdown.py`；标签抽取 `tagging.py` |
| 出入参模型 | `backend/app/schemas.py`（按模块注释分段；保持既有 `utc_iso` 序列化风格） |
| 资料反查 | `backend/app/api/assets.py` 增加 `GET /assets/{id}/references`；聚合逻辑放 `services/library.py` 或新 `services/references.py`（只读、经 service 调用） |
| 标签 scope | `backend/app/api/tags.py` + `services/library.py`（把 `normalize_tags`/`_get_or_create_tags` 抽到 `services/tagging.py`，`library.py` 改为引用，行为不变） |
| 博客模板/样式 | `backend/app/templates/blog/`（`base.html`、`index.html`、`post.html`、`tag.html`、`archive.html`、`about.html`、`feed.xml`、`blog.css`） |
| 配置 | `backend/app/config.py` + `backend/.env.example` + `deploy/.env.example` |
| 迁移/备份 | `deploy/docker-compose.yml`（`blogdist` 卷）、`deploy/Caddyfile`（`BLOG_DOMAIN` 站点块）、`deploy/backup.sh`（注释说明静态产物可重建） |
| 前端请求/类型 | `frontend/lib/api.ts`、`frontend/lib/types.ts` |
| 前端页面 | `frontend/app/(console)/work/`、`knowledge/`、`blog/`；导航 `frontend/app/(console)/layout.tsx` |
| 前端组件 | `frontend/components/MarkdownPreview.tsx`（只注入服务端 HTML）、`WorkStatusTag.tsx` 等小组件；复用 `StatusTag` 风格 |
| 文档收尾 | `docs/api-contract-v1.md`、`docs/openapi-v1.json`、`README.md`、发布说明 |

**不要改**：`services/executor.py`、`worker.py`、`runners/`、`ext/`（P2 不涉及执行链路）。

---

## 2. 实施顺序（按此顺序做，每步可独立验证）

### 步骤 1：模型与迁移（先落库，不写端点）

- [ ] `models.py` 新增 10 张表，字段/索引严格按 [p2-design.md §4](p2-design.md#4-数据模型)。
- [ ] 关键约束：
  - `work_links` 的 `CHECK ((project_id IS NULL) <> (item_id IS NULL))`；
  - 两个部分唯一索引（`item_id` / `project_id` 各一条），在 ORM 中同时声明 `postgresql_where` 与 `sqlite_where`，保证测试库 `create_all` 也生效；
  - `kb_notes.title_key` 唯一；`blog_posts.slug` 唯一；`blog_posts.source_note_id` 唯一且 `ON DELETE SET NULL`；
  - `work_logs.item_id` `ON DELETE SET NULL`；`work_links.item_id` `ON DELETE CASCADE`。
- [ ] 三个迁移 `0003_work_schema` / `0004_kb_schema` / `0005_blog_schema`，`revision` 分别取 `0003_work` / `0004_kb` / `0005_blog`（沿用 P1 的 `<编号>_<主题>` 风格，`down_revision` 串成链）。
- 验证：

```bash
cd backend
rm -f var/nobady.db && uv run alembic upgrade head
uv run alembic upgrade head --sql > /tmp/p2.sql   # 检查 PostgreSQL DDL 含部分索引/CHECK
uv run pytest -q                                  # 应仍 23 passed（模型新增不影响）
```

### 步骤 2：工作中心后端（`work.py` + `services/work.py` + 测试）

- [ ] 项目 CRUD + 状态机（`active/completed/archived`），`progress`/`counts` 实时计算。
- [ ] 任务 CRUD + 状态机（`todo/doing/blocked/done`），`overdue` 服务端计算（`NOBADY_TIMEZONE`）。
- [ ] 引用：项目级/任务级二选一；目标校验走 service（`library.get_asset`、`kb.get_note`、`jobs` 查询）；`job` 仅 `module='tool'`。
- [ ] 工作日志：`project_id` 必填、`item_id` 可选且必须属于同项目；`from/to` 日期过滤。
- [ ] 删除语义与 `force` 保护；审计事件 `work.project.created` 等（动作名自定，保持 `模块.对象.动作`）。
- 验证：`tests/test_work_projects.py`、`test_work_links.py`、`test_work_logs.py`；对照 [p2-design.md §8.1](p2-design.md#81-验收标准dod) 工作中心项。

### 步骤 3：知识库后端（`kb.py` + `services/kb.py` + `services/markdown.py` + 测试）

- [ ] `title_key` 归一化（小写 + 空白压缩）与唯一冲突 `409 note_title_conflict`。
- [ ] 正文解析：`[[标题]]` / `[[标题|别名]]` → `kb_links`（保存时先删后插）；`asset://<uuid>` → `kb_note_assets`（只增不删）。
- [ ] 反链：`target_key = title_key` 连接；未解析链接返回 `resolved=false`。
- [ ] 搜索：标题/正文/标签 ILIKE，转义 `%` 与 `_`；分页与 `total`。
- [ ] `POST /kb/preview` 与博客共用 `services/markdown.py`；`html=False` + 链接协议白名单。
- [ ] 转博客：`publish-to-blog` 幂等（`source_note_id` 唯一）；正文快照复制。
- 验证：`tests/test_kb_notes.py`、`test_kb_links.py`、`test_kb_preview.py`、`test_markdown.py`。

### 步骤 4：博客后端 + 静态站（`blog.py`、`blog_site.py`、模板 + 测试）

- [ ] 文章 CRUD、slug 规则与锁定、删除保护。
- [ ] 发布校验（顺序见 [§5.4](p2-design.md#54-博客端点)）：私有引用拦截、双链转纯文本、链接协议白名单。
- [ ] `blog_site.build()`：全量渲染到临时目录 → 原子替换；输出文件集合严格按 [§6.1](p2-design.md#61-输出契约公开目录)。
- [ ] 发布补偿：构建失败回滚为 draft 并返回 `500 blog_render_failed`；下线失败提示 `POST /blog/rebuild`。
- [ ] 路径安全：slug 正则、标签文件名用原始标签（拒绝 `/`、`\`、`..`、控制字符，链接 href 用 `quote` 编码）、`Path.resolve()` 前缀校验。
- [ ] 安全头模板/Caddy；RSS 仅已发布。
- 验证：`tests/test_blog_posts.py`、`test_blog_publish.py`、`test_blog_site.py`；本地用 `python -m http.server 8081 --directory var/blog-site` 检查产物。

### 步骤 5：标签 scope 与资料反查

- [ ] `GET /tags?scope=asset|note|blog|all`，默认 `asset` 保持 P1 语义；零引用不返回。
- [ ] `GET /assets/{id}/references` 返回笔记与工作项引用（只读聚合，不跨模块直接读表）。
- 验证：P1 `test_library.py` 无回归；新增 scope 与反查断言。

### 步骤 6：前端工作中心

- [ ] `/work`：统计卡 + Tabs（项目/任务/工作资料）+ 新建项目/任务抽屉表单。
- [ ] `/work/projects/[id]`：概览/任务/资料/笔记；引用添加弹窗；任务状态内联修改；删除确认。
- [ ] 逾期红色 Tag、进度条、空状态、错误条（复用 `describeError`）。
- [ ] 导航：`任务` 改名 `执行任务`；P1 标签改 `P2`。

### 步骤 7：前端知识库

- [ ] `/knowledge` 列表（搜索/标签/文件夹）；`/knowledge/[id]` 详情（正文、反链、引用资料）；`/knowledge/new` 与 `/knowledge/[id]/edit` 分栏编辑 + 防抖预览。
- [ ] 「转为博客草稿」调用后跳博客编辑器；已转过直接打开。

### 步骤 8：前端博客后台 + 部署

- [ ] `/blog` 列表、`/blog/new`、`/blog/[id]` 编辑/预览/发布/下线；`warnings` 显式展示；公开站外链。
- [ ] `deploy/docker-compose.yml`：`blogdist` 卷挂 `backend:/srv/blog`（rw）与 `caddy:/srv/blog`（ro）；`NOBADY_BLOG_DIST_DIR=/srv/blog`。
- [ ] `deploy/Caddyfile`：`{$BLOG_DOMAIN}` 独立站点块（`root` + `file_server` + 安全头），不得 `reverse_proxy` 到平台。
- [ ] `deploy/.env.example`、`backend/.env.example` 登记附录 C 配置；`docker compose config`、`caddy validate` 通过。

### 步骤 9：集成与收尾

- [ ] 全量质量门禁（见 §4）。
- [ ] 重新生成 OpenAPI 快照（见 §5）。
- [ ] 备份恢复演练覆盖项目/笔记/文章；更新 README 能力表与发布说明（v0.2.0）。
- [ ] 全链路手工回归：建项目 → 任务 → 引用资料 → 写笔记 → 转博客 → 发布 → 公开站阅读 → 下线。

---

## 3. 契约关键点（实现时最容易做错的地方）

1. **工作中心零执行**：不得新增任何 `POST /work/.../run|scan|execute`；引用只允许 `asset|note|job|artifact`，且 `job.module` 必须为 `tool`。
2. **引用二选一**：`work_links` 的 `project_id` 与 `item_id` 恰有其一；任务级引用不要同时写 `project_id`。
3. **软引用**：跨模块不建外键；目标消失返回 `resolved=false` + `target_title` 快照，不报 500。
4. **进度不落库**：`progress = round(done/total*100)`，`total=0` 时为 0。
5. **逾期由服务端算**：`due_on < 今天（NOBADY_TIMEZONE）` 且未完成；不要把日期换算成 UTC 再比较。
6. **标题键**：`title_key` 必须与 `[[...]]` 的 `target_key` 使用同一归一化函数；重命名不改写他人正文。
7. **标签整体替换**：`PATCH /kb/notes/{id}` 与 `PATCH /blog/posts/{id}` 中 `tags` 出现即整体替换，不出现则不动。
8. **博客状态只能走 publish/unpublish**：PATCH 中出现 `status` → `400 invalid_params`；已发布改 slug → `409 blog_slug_locked`；已发布删除 → `409 blog_post_published`。
9. **公私边界**：公开目录只写 `published`；发布前拦截 `asset://`、`/api/v1/`、`nobady_session`；`[[...]]` 转纯文本；站内相对链接一律拒绝。
10. **静态构建原子性**：临时目录构建 + 整体替换；失败回滚状态，不能留下半成品目录。
11. **渲染统一**：KB 预览、博客预览、公开站必须调用同一个 `services/markdown.py`；`html=False`，协议白名单。
12. **错误体与分页**：统一 `{"error":{code,message,details}}` 与 `{"items":[],"total":0}`；新错误码见 [p2-design.md 附录 A](p2-design.md#附录-ap2-新增错误码)。
13. **审计**：项目/任务/引用/日志/笔记/文章的创建、状态变更、发布/下线写 `audit_events`；不记录正文内容。
14. **Cookie 域**：不要给会话 Cookie 加 `Domain`；博客子域必须拿不到会话。
15. **SQLite 外键**：本地/测试库默认不执行 `ON DELETE`。在 `db.py` 为 sqlite 注册 `PRAGMA foreign_keys=ON`，并在 service 里显式删除子行；测试必须覆盖「删任务日志保留」「删项目子数据清空」。

---

## 4. 质量门禁与测试命令

```bash
# 后端
cd backend
uv run ruff check . && uv run ruff format --check .
uv run mypy app
uv run pytest -q

# 迁移（两种方言）
rm -f var/nobady.db && uv run alembic upgrade head
uv run alembic upgrade head --sql > /tmp/p2-pg.sql

# 前端
cd ../frontend
pnpm lint && pnpm typecheck && pnpm test && pnpm build

# 部署配置
cd ../deploy && docker compose config >/dev/null && caddy validate --config Caddyfile
```

测试文件清单与覆盖点见 [p2-design.md §8.2](p2-design.md#82-测试要点后端-pytest)；验收标准见 §8.1，逐条勾选后才算完成。

---

## 5. OpenAPI 快照

```bash
cd backend && uv run uvicorn app.main:app --port 8000 &
sleep 2
curl -s http://127.0.0.1:8000/api/v1/openapi.json | python3 -m json.tool > docs/openapi-v1.json
python3 - <<'PY'
import json
spec = json.load(open("docs/openapi-v1.json"))
paths = spec["paths"]
need = ["/api/v1/work/projects", "/api/v1/work/items", "/api/v1/work/logs",
        "/api/v1/kb/notes", "/api/v1/kb/preview", "/api/v1/blog/posts",
        "/api/v1/blog/posts/{post_id}/publish", "/api/v1/tags"]
missing = [p for p in need if p not in paths]
print("missing:", missing)
raise SystemExit(1 if missing else 0)
PY
```

- 设计目标稿 `docs/openapi-p2-draft.json` 仅用于对照，不要把它当成运行时快照提交替代品。
- 快照更新与端点代码放在同一个提交，避免评审时契约漂移。

---

## 6. P2 完成定义（DoD 摘要）

- [ ] 工作中心：项目/任务/日志/引用全部可用，状态机与逾期正确，页面无执行/扫描入口。
- [ ] 知识库：双链/反链/搜索/引用/预览/转博客可用，重命名断链行为与文档一致。
- [ ] 博客：发布/下线/重建可用，公开站独立域名只读、无 Cookie/无 API、无草稿泄漏。
- [ ] 三条闭环可手工走通：工作闭环、知识闭环、发布闭环。
- [ ] 后端/前端门禁全绿，P1 用例无回归；三个迁移可在 sqlite 与 PG DDL 通过。
- [ ] OpenAPI 快照、接口契约、README、发布说明与实现一致。
- [ ] 备份恢复演练覆盖新表与新内容类型。

完整验收清单以 [p2-design.md §8.1](p2-design.md#81-验收标准dod) 为准。

---

## 7. 不要做（P2 范围外）

- 工作中心：指派、工时、审批、甘特图、里程碑表、多层子任务、看板拖拽、自动写入工作日志。
- 知识库：版本历史、协同编辑、图谱、导入器、图片上传、向量检索/RAG。
- 博客：评论、站内搜索、浏览量统计、多作者、主题系统、定时发布、封面图、301 重定向。
- 平台：多租户/RBAC、API Token、Webhook、公开分享链接、微服务化。
- 任何扫描类能力或执行入口进入工作中心。
