# P2 设计：工作中心 · 知识库 · 博客

- 版本：**v1.0（P2 设计冻结）**
- 基线：`feature/p1-mvp @ ac42e21`（v0.1.0-rc1）；本文档所在分支 `feature/p2-core`
- 上游依据：[架构基线 v1.0](architecture-v1.0.md)、[接口契约 v1](api-contract-v1.md)、[开发规范](conventions.md)；产品原型与需求为仓库外同步资料（`nobadyproject-design/docs/01-需求与可行性分析.md`、`02-原型与信息架构说明.md`、`prototype/`），不随本仓库分发
- 状态：**只做设计与契约，不含业务代码**；全栈工程师按 [p2-todos.md](p2-todos.md) 实施
- 机器可读契约草案：[openapi-p2-draft.json](openapi-p2-draft.json)（P1 快照 + P2 端点的合并目标稿）

> 一句话范围：**工作中心记录「做什么/做到哪/产出了什么」，知识库沉淀「可复用的 Markdown 知识」，博客把知识发布成公网只读静态站。** 三者只通过 UUID 引用互相挂接，不复制文件、不内嵌执行/扫描逻辑。

---

## 1. 范围与目标

### 1.1 P2 目标（用户可感知的闭环）

1. **工作闭环**：建项目 → 拆任务 → 写工作日志 → 把资料库条目/笔记/工具产物挂到项目或任务 → 任务完成 → 项目完成。
2. **知识闭环**：写 Markdown 笔记 → `[[标题]]` 双链 → 反链可见 → 标签/搜索找回 → 引用资料库条目。
3. **发布闭环**：笔记转博客草稿 → 脱敏与补充 → 发布 → 公网静态站可访问（含 RSS）→ 下线即从公开站消失。

### 1.2 本期必做（P2）

| 模块 | 必做能力 |
|---|---|
| 工作中心 `work` | 项目 CRUD（名称/类型/目标/说明/周期/状态）、任务（工作项）CRUD 与状态流转、逾期计算、工作日志、项目/任务级交付物引用（asset/note/job/artifact）、项目详情（概览/任务/资料/笔记）、工作中心汇总 |
| 知识库 `kb` | 笔记 CRUD（Markdown）、标签、`[[标题]]` 双链与反链、服务端 Markdown 预览、搜索（标题/正文/标签）、资料库引用、转博客草稿 |
| 博客 `blog` | 文章（草稿/已发布）CRUD、发布/下线、内置确定性静态站（首页/文章/标签/归档/关于/RSS/robots）、公私边界校验 |
| 前端 | 工作中心列表与项目详情、知识库列表/详情/编辑器、博客后台与编辑器、公开站入口（外链）；仅实现上述页面，其余保持占位 |
| 工程 | 3 个迁移、OpenAPI 快照重建、`.env.example`/Caddy/compose 增补、备份脚本覆盖新表、测试与验收 |

### 1.3 明确不做（P2 范围外，避免长成第二个 Jira / CMS）

- 工作中心：**指派、工时/计时、审批流、甘特图、依赖关系、多层子任务、里程碑表、跨项目看板拖拽、自动排期**；不提供任何执行/扫描端点。里程碑在原型中出现，**P2 不建表**，概览页以「阶段目标 + 工作日志 + 关联记录」替代。
- 知识库：版本历史/快照、协同编辑、图谱可视化、模板市场、Obsidian 批量导入、图片上传到笔记、RAG/向量检索、AI 摘要。
- 博客：评论、站内搜索、访问统计/浏览数、多作者、主题系统、定时发布、封面图、站内动态渲染、草稿分享链接。
- 跨模块：多租户/RBAC、公开分享资料、API Token、Webhook（均属 P4）。
- 扫描类能力（SBOM/漏洞/fuzz）：**不进入工作中心**；只允许把工具箱（`jobs.module = tool`）的执行记录作为引用挂到项目。

### 1.4 与 P1 的关系

- 复用 P1 的 `blobs`、`lib_assets`、`jobs`、`job_artifacts`、`tags`、会话鉴权与统一错误体；不修改 P1 已冻结的响应结构。
- `GET /tags` 增加可选 `scope`，默认行为保持 P1（只统计资料库标签）。
- 前端占位页 `/work`、`/knowledge`、`/blog` 由真实页面替换；`ModulePlaceholder` 仅保留给扩展中心。

---

## 2. 架构定位

```
浏览器
 ├─ app.<domain>            Next.js 控制台（登录后）──同源转发──> FastAPI /api/v1
 │                           工作中心 / 知识库 / 博客后台
 └─ blog.<domain>           静态文件（Caddy file_server，零后端）
                              ↑ 发布时由 FastAPI 写入 blog-dist 卷（不经过 Next/worker）

FastAPI（模块化单体）
 ├─ api/work.py    → services/work.py    → work_* 表（只存引用 ID）
 ├─ api/kb.py      → services/kb.py      → kb_* 表 + 全局 tags
 ├─ api/blog.py    → services/blog.py    → blog_* 表
 │                 → services/blog_site.py（Jinja2 + markdown-it-py，写静态目录）
 └─ 复用 services/library.py / services/jobs.py（只经 service 接口校验引用）
```

**边界铁律（P2 仍适用）**：

1. API 进程不 fork 外部命令；博客静态化是**纯 Python 渲染 + 文件写入**，不起 Node 构建。
2. 模块间只经 service 接口，禁止跨模块直接读写对方表；引用一律存 `target_type + target_id`。
3. 工作中心不新增任何 `POST /work/.../run` 之类的执行端点，也不内嵌扫描/解析逻辑。
4. 博客公开面**只**是静态文件，不共享平台 Cookie 域、不连数据库、不暴露 `/api`。

---

## 3. 信息架构与前端路由

### 3.1 导航（左侧只放目的地）

| 顺序 | 导航 | 路由 | 本期状态 |
|---|---|---|---|
| 1 | 工具箱 | `/toolbox` | P1 已实现 |
| 2 | 执行任务 | `/jobs` | P1 已实现；改名以区别工作中心的「任务」 |
| 3 | 工作中心 | `/work` | **P2 实现** |
| 4 | 资料库 | `/library` | P1 已实现；详情页新增「被引用」区块 |
| 5 | 知识库 | `/knowledge` | **P2 实现** |
| 6 | 扩展中心 | `/extensions` | 占位（P4） |
| 7 | 博客 | `/blog` | **P2 实现**（后台）；公开站为独立域名外链 |

- 侧栏标签 `P1` 改为 `P2`。
- 顶栏保持「账号 + 退出」；P2 不新增全局搜索（原型顶栏跨模块搜索**本期不做**，见 §3.4）。

### 3.2 路由与页面结构

| 路由 | 页面 | 关键内容与交互 |
|---|---|---|
| `/work` | 工作中心首页 | 4 个统计卡（进行中项目/本周完成任务/逾期任务/引用总数）；Tabs：项目 / 任务 / 工作资料；项目表：名称、类型、状态、进度条、任务完成数、资料/笔记数、更新时间；行点击进详情；右上「新建项目」「新建任务」 |
| `/work/projects/[id]` | 项目详情 | 头部：名称 + 状态 + 类型 + 周期 + 进度；统计卡：进度、任务、关联资料、关联笔记；Tabs：概览 / 任务 / 资料 / 笔记 |
| `/knowledge` | 笔记列表 | 搜索框（`q`）、标签筛选、文件夹筛选、新建笔记；列表列：标题、标签、文件夹、更新时间、反链数；点击进详情 |
| `/knowledge/[id]` | 笔记详情 | 标题、标签、更新时间；Markdown 正文；反链列表；引用资料卡片（可跳资料库）；操作：编辑、转为博客草稿 |
| `/knowledge/new`、`/knowledge/[id]/edit` | 笔记编辑器 | 左编辑（标题/标签/文件夹/正文 TextArea，等宽字体）右预览（300ms 防抖调用 `POST /kb/preview`）；保存后回详情；顶部「保存」「保存并转博客草稿」 |
| `/blog` | 博客后台 | 统计卡（已发布/草稿/最近发布时间/公开域名）；文章表：标题、状态、标签、发布时间、更新时间、操作（编辑/查看/发布/下线）；「预览公开站点」外链取 `GET /blog/status` 的 `base_url`；「新建文章」 |
| `/blog/new`、`/blog/[id]` | 文章编辑器 | 左 Markdown、右预览（`GET /blog/posts/{id}/preview`，新建时用本地草稿 + 发布后预览）；右侧元信息：slug、标题、摘要、标签；发布前显示 `warnings`；发布/下线二次确认 |
| `/extensions` | 扩展中心 | 保持 P1 占位 |

### 3.3 关键交互（与原型对齐）

- **项目详情「资料」页签**：分两组展示——「项目级引用」和「任务交付物」；每行显示目标标题、类型标签、用途备注、添加时间、删除；「添加引用」弹窗按类型搜索（资料库条目 / 笔记 / 执行任务及其产物）。
- **任务状态**：列表内联 Select 直接改状态；进入 `done` 记录 `closed_at`，重开清空；逾期以 `overdue=true` 渲染红色 Tag（服务端计算，避免前端时区偏差）。
- **笔记双链**：正文中的 `[[标题]]` 渲染为链接；未解析目标显示为「红链」（点击以该标题新建笔记）；反链区展示「谁引用了我」。
- **转博客**：笔记详情/编辑器点击后调用 `publish-to-blog`，成功后跳 `/blog/[postId]`；已转过则直接打开既有草稿（`created=false`）。
- **发布**：发布成功后按钮变为「下线」并显示公开 URL；公开站无评论、无搜索、无浏览数（原型中的浏览量为演示数据，**本期不实现**）。

### 3.4 占位与本期不做（页面级）

| 原型元素 | P2 处理 |
|---|---|
| 顶栏跨模块全局搜索、快捷键 `/` | 不做；各模块内搜索独立 |
| 工作中心「简易看板」 | 不做；仅表格 + 状态筛选 |
| 项目里程碑 | 不建表；概览页显示「阶段目标」（`goal`）与最近日志 |
| 项目「最近活动」自动聚合 | 展示最近工作日志 + 最近新增引用，不做活动流水表 |
| 知识库目录树拖拽 / 图谱 | 不做；`folder` 字符串分组 + 筛选 |
| 知识库版本历史 / 模板 | 不做 |
| 博客浏览量、评论、站内搜索、封面图、定时发布 | 不做 |
| 资料库「隔离存储/敏感样本」 | P1 范围外，P2 不引入 |
| 移动端适配 | 仅保证 1280 宽可用；响应式折叠沿用 Ant Design 默认 |

---

## 4. 数据模型

### 4.1 总览

新增 3 个迁移、10 张表（按模块前缀命名，遵循 [conventions.md](conventions.md) §3.3）：

| 迁移 | 表 | 说明 |
|---|---|---|
| `0003_work_schema`（revises `0002_library`） | `work_projects`、`work_items`、`work_links`、`work_logs` | 工作中心 |
| `0004_kb_schema`（revises `0003_work`） | `kb_notes`、`kb_links`、`kb_note_tags`、`kb_note_assets` | 知识库（标签复用 `tags`） |
| `0005_blog_schema`（revises `0004_kb`） | `blog_posts`、`blog_post_tags` | 博客（标签复用 `tags`） |

- 主键统一 `Uuid`；时间戳统一 `DateTime(timezone=True)` + `server_default=func.now()`；`updated_at` 使用 `onupdate=func.now()`。
- 迁移只增不改；`downgrade` 会删表，文档与发布说明必须标注「回滚先备份」。
- 索引命名遵循既有 `NAMING_CONVENTION`（`ix_`/`uq_`/`fk_`/`ck_`/`pk_`）。

### 4.2 工作中心表

#### `work_projects`

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Uuid | PK | |
| `name` | String(128) | NOT NULL | 项目名，允许重名 |
| `type` | String(16) | NOT NULL，默认 `other` | `firmware` / `protocol` / `tooling` / `learning` / `other` |
| `goal` | String(500) | NULL | 一句话目标 |
| `description_md` | Text | NULL | 说明（≤32 KiB，服务层校验） |
| `status` | String(16) | NOT NULL，默认 `active` | `active` / `completed` / `archived` |
| `started_on` | Date | NULL | 本地日期（`NOBADY_TIMEZONE`） |
| `due_on` | Date | NULL | 本地日期 |
| `completed_at` | DateTime(tz) | NULL | 进入 `completed` 时写入 |
| `archived_at` | DateTime(tz) | NULL | 进入 `archived` 时写入 |
| `created_at` / `updated_at` | DateTime(tz) | NOT NULL | |

索引：`ix_work_projects_status(status)`、`ix_work_projects_updated_at(updated_at)`、`ix_work_projects_due_on(due_on)`。

#### `work_items`（UI 称「任务」，架构称「工作项」）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Uuid | PK | |
| `project_id` | Uuid | FK `work_projects.id` **ON DELETE CASCADE**，NOT NULL | 必属一个项目 |
| `title` | String(200) | NOT NULL | |
| `description_md` | Text | NULL | ≤32 KiB |
| `status` | String(16) | NOT NULL，默认 `todo` | `todo` / `doing` / `blocked` / `done` |
| `priority` | String(8) | NOT NULL，默认 `medium` | `low` / `medium` / `high` |
| `due_on` | Date | NULL | 本地日期；逾期判定依据 |
| `closed_at` | DateTime(tz) | NULL | 进入 `done` 写入，重开清空 |
| `created_at` / `updated_at` | DateTime(tz) | NOT NULL | |

索引：`ix_work_items_project_id_status(project_id, status)`、`ix_work_items_status_due_on(status, due_on)`、`ix_work_items_due_on(due_on)`。

#### `work_links`（交付物 / 资料引用，只存 ID）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Uuid | PK | |
| `project_id` | Uuid | FK `work_projects.id` ON DELETE CASCADE，NULL | 项目级引用 |
| `item_id` | Uuid | FK `work_items.id` ON DELETE CASCADE，NULL | 任务级交付物 |
| `target_type` | String(16) | NOT NULL | `asset` / `note` / `job` / `artifact` |
| `target_id` | Uuid | NOT NULL | 目标 UUID（跨模块，不建外键） |
| `target_title` | String(255) | NULL | **创建时快照**，目标删除后仍可展示 |
| `note` | String(255) | NULL | 用途备注 |
| `created_at` | DateTime(tz) | NOT NULL | |

约束与索引：

- `CHECK (ck_work_links_owner)`: `(project_id IS NULL) <> (item_id IS NULL)`（二者**恰有其一**）。
- 部分唯一索引（PostgreSQL 与 SQLite 均支持 `WHERE`）：
  - `uq_work_links_item(item_id, target_type, target_id) WHERE item_id IS NOT NULL`
  - `uq_work_links_project(project_id, target_type, target_id) WHERE project_id IS NOT NULL`
- `ix_work_links_target(target_type, target_id)`：支持「某资料被哪些项目/任务引用」反查。
- `ix_work_links_project_id`、`ix_work_links_item_id`。

> 为什么 `project_id`/`item_id` 二选一：任务已隐含项目，若两者都写会产生「项目级与任务级重复引用」和唯一索引歧义。项目资料页由「项目级引用 + 该项目任务的引用」合并得到。

#### `work_logs`

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Uuid | PK | |
| `project_id` | Uuid | FK `work_projects.id` ON DELETE CASCADE，NOT NULL | |
| `item_id` | Uuid | FK `work_items.id` **ON DELETE SET NULL**，NULL | 可选关联任务；服务层校验任务属于同项目；任务删除后日志保留 |
| `log_date` | Date | NOT NULL | 本地日期 |
| `summary` | Text | NOT NULL | ≤4000 字符 |
| `source` | String(8) | NOT NULL，默认 `manual` | `manual` / `auto`（`auto` 仅为 P3 预留，P2 只写 `manual`） |
| `created_at` / `updated_at` | DateTime(tz) | NOT NULL | |

索引：`ix_work_logs_project_id_log_date(project_id, log_date)`、`ix_work_logs_log_date(log_date)`、`ix_work_logs_item_id(item_id)`。

### 4.3 知识库表

#### `kb_notes`

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Uuid | PK | |
| `title` | String(200) | NOT NULL | 展示标题 |
| `title_key` | String(200) | **UNIQUE**，NOT NULL | 归一化标题：小写 + 连续空白压成单空格 + 去首尾；用于双链解析与唯一性 |
| `body_md` | Text | NOT NULL，默认 `''` | Markdown 源文（≤256 KiB） |
| `excerpt` | String(280) | NOT NULL，默认 `''` | 服务端从正文粗提纯文本前 280 字 |
| `folder` | String(255) | NULL | 路径字符串（如 `固件/IPC`），无独立目录表 |
| `created_at` / `updated_at` | DateTime(tz) | NOT NULL | |

索引：`uq_kb_notes_title_key`（唯一）、`ix_kb_notes_updated_at`、`ix_kb_notes_folder`。

#### `kb_links`（双链边）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Uuid | PK | |
| `from_note_id` | Uuid | FK `kb_notes.id` ON DELETE CASCADE，NOT NULL | 引用方 |
| `target_title` | String(200) | NOT NULL | `[[...]]` 中的原始标题 |
| `target_key` | String(200) | NOT NULL | 归一化标题，与 `kb_notes.title_key` 对应 |
| `display_text` | String(200) | NULL | `[[标题\|别名]]` 的别名 |
| `created_at` | DateTime(tz) | NOT NULL | |

约束：`uq_kb_links_from_note_id_target_key(from_note_id, target_key)`；索引：`ix_kb_links_target_key(target_key)`（反链查询）。

> 双链在**保存笔记时重建**该笔记的出边（先删后插）；反链在读取时用 `target_key = note.title_key` 连接。因此：重命名笔记**不会**改写其他笔记正文，指向旧标题的链接会变成未解析（红链），这是明确接受的行为（见 ADR-P2-3）。

#### `kb_note_tags`

| 字段 | 类型 | 说明 |
|---|---|---|
| `note_id` | Uuid | PK，FK `kb_notes.id` ON DELETE CASCADE |
| `tag_id` | Uuid | PK，FK `tags.id` ON DELETE CASCADE，索引 |

#### `kb_note_assets`（笔记 ↔ 资料库条目）

| 字段 | 类型 | 说明 |
|---|---|---|
| `note_id` | Uuid | PK，FK `kb_notes.id` ON DELETE CASCADE |
| `asset_id` | Uuid | PK，FK `lib_assets.id` ON DELETE CASCADE，索引 |

- 来源：正文中的 `[文字](asset://<uuid>)` 在保存时解析入表（只增不删）；「引用到笔记」按钮走显式 API 增加；删除关系只能走显式 API。
- 资料库详情页通过 `GET /assets/{id}/references` 反查引用它的笔记与工作项。

### 4.4 博客表

#### `blog_posts`

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | Uuid | PK | |
| `slug` | String(128) | **UNIQUE**，NOT NULL | `^[a-z0-9](?:[a-z0-9-]{0,126}[a-z0-9])$`；发布后不可改 |
| `title` | String(200) | NOT NULL | |
| `summary` | String(500) | NULL | 首页摘要；为空时服务端从正文提取 |
| `body_md` | Text | NOT NULL | ≤256 KiB；`html=False` 渲染，原文不直接输出 |
| `status` | String(16) | NOT NULL，默认 `draft` | `draft` / `published` |
| `source_note_id` | Uuid | FK `kb_notes.id` **ON DELETE SET NULL**，UNIQUE，NULL | 来自哪篇笔记（一对一快照） |
| `published_at` | DateTime(tz) | NULL | 首次成功发布时间；重复发布不覆盖 |
| `created_at` / `updated_at` | DateTime(tz) | NOT NULL | `updated_at` 进入 RSS `lastBuildDate` |

索引：`uq_blog_posts_slug`、`uq_blog_posts_source_note_id`、`ix_blog_posts_status_published_at(status, published_at)`。

#### `blog_post_tags`

| 字段 | 类型 | 说明 |
|---|---|---|
| `post_id` | Uuid | PK，FK `blog_posts.id` ON DELETE CASCADE |
| `tag_id` | Uuid | PK，FK `tags.id` ON DELETE CASCADE，索引 |

### 4.5 与既有表的复用关系

| 既有表 | P2 用法 | 约束 |
|---|---|---|
| `blobs` | 不变；博客**不**存文件、不新增 blob | 博客正文只在 DB，静态站是渲染产物 |
| `lib_assets` | 工作中心 `target_type=asset` 引用；知识库 `kb_note_assets` 引用；`GET /assets/{id}/references` 反查 | 不复制文件；删除资料（未来）会留下 `work_links` 软引用（`resolved=false`） |
| `jobs` / `job_artifacts` | 工作中心 `target_type=job\|artifact` 引用，作为「执行记录/交付物」 | 仅允许 `jobs.module='tool'`（工具箱）；`module='ext'` 返回 `409 work_link_forbidden` |
| `tags` | 知识库/博客标签复用同一张表（名称全局唯一） | `GET /tags?scope=` 控制统计来源；默认 `asset` 与 P1 完全一致 |
| `audit_events` | 项目/任务/链接/日志/笔记/文章的关键写操作与发布/下线写审计 | 复用 `services/audit.record` |
| `users` / `sessions` | 不变；所有 P2 端点要求会话 | 单用户，不引入 owner 字段 |

### 4.6 明确不建的表

| 不建的表 | 替代方案 / 原因 |
|---|---|
| `work_milestones` | 里程碑不进入 P2；项目概览用 `goal` + 工作日志 + 引用表达 |
| `work_item_assignees` / `work_time_entries` / `work_approvals` / `work_comments` | 单用户轻量模型，明确不做指派/工时/审批/评论 |
| `work_activity` | 活动流由工作日志 + 链接时间戳查询得到，不建冗余流水 |
| `work_scan_*` / `ext_findings` | 扫描能力不属于工作中心；P5 经扩展中心接入 |
| `kb_folders` | 目录用 `folder` 路径字符串，避免树操作复杂度 |
| `kb_versions` / `kb_chunks` | 版本历史与 RAG 后置；P2 不存 embedding |
| `blog_comments` / `blog_views` / `blog_search_index` / `blog_revisions` | P2 不做评论/统计/站内搜索/版本 |
| `collections` 相关端点 | P1 已建表但接口未开放，P2 不扩大范围 |

### 4.7 迁移与回滚

- 新增迁移必须同时在 **SQLite（开发/测试）** 与 **PostgreSQL**（`alembic upgrade head --sql` 或真实库）验证。
- 部分唯一索引与 `CHECK` 用 `op.create_index(..., postgresql_where=...)` / `op.create_check_constraint`；SQLite 支持部分索引与 CHECK，测试使用真实 sqlite 文件库即可覆盖。
- 新增表无历史数据，`downgrade` 直接 `drop_table`；**已上线后回滚必须先备份**（见 §10 风险）。
- **SQLite 外键默认关闭**：本地/测试库不会执行 `ON DELETE CASCADE/SET NULL`。P2 要求：
  1. 在 `db.py` 为 sqlite 引擎注册连接事件执行 `PRAGMA foreign_keys=ON`（开发/测试与 PostgreSQL 行为对齐）；
  2. 服务层删除项目/任务时显式删除子行（不依赖数据库级联），作为双保险；
  3. 测试必须断言「删任务后日志保留且 `item_id=null`、引用消失」与「删项目后子数据清空」。

---

## 5. API 契约（P2 增量）

前缀 `/api/v1`；除 `/health*`、`/auth/login` 外全部要求会话 Cookie（`nobady_session`）。响应 JSON，时间 UTC ISO 8601，日期字段 `YYYY-MM-DD`。错误体沿用：

```json
{ "error": { "code": "note_not_found", "message": "笔记不存在", "details": null } }
```

### 5.1 通用约定

- **分页**：所有列表统一 `limit`（默认 20，最大 100）+ `offset`（≥0），响应 `{"items": [...], "total": 123}`。既有的 `/assets` 默认 50 保持不变。
- **排序**（固定，不接受任意字段排序）：
  - 项目：`updated_at DESC, id`；
  - 任务：`due_on ASC NULLS LAST, created_at DESC, id`；
  - 工作日志：`log_date DESC, created_at DESC, id`；
  - 笔记：`updated_at DESC, id`；博客后台：`updated_at DESC`；RSS/公开首页：`published_at DESC`。
- **文本上限**（服务层校验，超限 `413 payload_too_large`）：笔记/文章正文 256 KiB；项目/任务说明 32 KiB；日志 4000 字符；标题 200；项目名 128；引用备注 255；标签 32 字符、单实体最多 20 个。
- **日期与逾期**：「今天」按 `NOBADY_TIMEZONE`（默认 `Asia/Shanghai`）计算；`overdue = due_on < today AND status != 'done'`，由服务端返回布尔值，前端不自行计算。
- **幂等**：链接/笔记引用/转博客为幂等创建（重复返回既有对象）；不引入 `Idempotency-Key`（P4）。
- **软引用**：`work_links` 与 `kb_note_assets` 不做跨模块外键；目标删除后 `resolved=false`，接口不报错。

### 5.2 工作中心端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/work/summary` | 首页统计：`{active_projects, items_total, items_done, items_doing, items_overdue, links_total, logs_this_week}` |
| GET | `/work/projects?status=&q=&limit=&offset=` | 项目列表；`q` 匹配名称/目标/说明 |
| POST | `/work/projects` | 创建项目（`201`） |
| GET | `/work/projects/{project_id}` | 项目详情（含实时统计与进度） |
| PATCH | `/work/projects/{project_id}` | 局部更新（含状态流转） |
| DELETE | `/work/projects/{project_id}?force=false` | 空项目直接删；非空需 `force=true`，否则 `409 project_not_empty` |
| GET | `/work/projects/{project_id}/items?status=&limit=&offset=` | 项目任务列表 |
| POST | `/work/projects/{project_id}/items` | 在项目下建任务（`201`） |
| GET | `/work/items?project_id=&status=&due_before=&overdue=&q=&limit=&offset=` | 全局任务列表（工作中心「任务」页签） |
| GET | `/work/items/{item_id}` | 任务详情 |
| PATCH | `/work/items/{item_id}` | 更新标题/说明/优先级/截止日/状态（同一接口） |
| DELETE | `/work/items/{item_id}` | 删除任务（引用级联删除；工作日志保留、`item_id` 置空） |
| GET | `/work/items/{item_id}/links?limit=&offset=` | 任务级交付物列表 |
| POST | `/work/items/{item_id}/links` | 添加任务级引用（`201`；重复 `409 work_link_exists`） |
| GET | `/work/projects/{project_id}/links?target_type=&include_item_links=true&limit=&offset=` | 项目资料：项目级 + 任务级引用 |
| POST | `/work/projects/{project_id}/links` | 添加项目级引用（`201`） |
| DELETE | `/work/links/{link_id}` | 删除引用（`204`） |
| GET | `/work/logs?project_id=&item_id=&from=&to=&limit=&offset=` | 工作日志列表（`from`/`to` 为 `YYYY-MM-DD`，含端点） |
| POST | `/work/logs` | 新建日志（`201`） |
| PATCH | `/work/logs/{log_id}` | 更新日期/摘要/关联任务 |
| DELETE | `/work/logs/{log_id}` | 删除（`204`） |

**请求/响应示例**

```json
// POST /work/projects
{ "name": "IPC 摄像头固件审计", "type": "firmware", "goal": "完成 rootfs 提取与依赖梳理",
  "description_md": "范围：v1.3.0 及之前版本", "started_on": "2026-12-22", "due_on": "2027-01-15" }

// 200 WorkProjectDetail
{
  "id": "6f2b…", "name": "IPC 摄像头固件审计", "type": "firmware", "status": "active",
  "goal": "完成 rootfs 提取与依赖梳理", "description_md": "范围：v1.3.0 及之前版本",
  "started_on": "2026-12-22", "due_on": "2027-01-15",
  "completed_at": null, "archived_at": null,
  "progress": 40,
  "counts": { "items_total": 5, "items_done": 2, "items_doing": 1, "items_blocked": 0,
              "items_overdue": 1, "links_total": 3, "note_count": 1, "log_count": 4 },
  "created_at": "2026-12-22T10:00:00+00:00", "updated_at": "2026-12-22T10:00:00+00:00"
}
```

```json
// POST /work/items/{id}/links
{ "target_type": "asset", "target_id": "0b1c…", "note": "原始固件样本" }

// 201 WorkLink
{ "id": "aa12…", "project_id": null, "item_id": "77ab…", "target_type": "asset",
  "target_id": "0b1c…", "target_title": "firmware_v1.3.0.bin", "note": "原始固件样本",
  "resolved": true, "created_at": "2026-12-22T10:05:00+00:00" }
```

```json
// WorkItem
{ "id": "77ab…", "project_id": "6f2b…", "project_name": "IPC 摄像头固件审计",
  "title": "提取 squashfs 并定位私有头", "status": "doing", "priority": "high",
  "due_on": "2026-12-25", "overdue": false, "closed_at": null,
  "created_at": "…", "updated_at": "…" }
```

- `progress`：`items_total == 0` 时为 `0`，否则 `round(items_done / items_total * 100)`；**不存库**，避免漂移。
- `target_title` 是创建时快照；`resolved=false` 时前端显示「目标已删除：<快照>」。
- 快照取值：`asset` → 资料标题；`note` → 笔记标题；`job` → 工具名（`tool_name`）；`artifact` → 产物文件名。
- 任务详情额外返回 `description_md`、`link_count`、`log_count`。
- `GET /work/summary` 口径：`active_projects` = 状态 `active` 的项目数；`items_done` = 全部 `done` 任务数；`items_doing` = `doing`；`items_overdue` = 未完成且 `due_on < 今天`；`links_total` = 全部引用数；`logs_this_week` = 本周（周一 00:00 起，`NOBADY_TIMEZONE`）的工作日志数。
- `GET /work/items` 的 `q` 匹配任务标题与说明；`due_before` 为 `due_on <= 该日期`；`overdue=true` 只返回逾期未完成任务。
- `GET /work/projects/{id}/links` 的 `include_item_links` 默认 `true`；为 `false` 时只返回项目级引用。

### 5.3 知识库端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/kb/notes?q=&tag=&folder=&limit=&offset=` | 列表/搜索；`q` 匹配标题、正文、标签名（大小写不敏感子串） |
| POST | `/kb/notes` | 创建笔记（`201`），同时解析标签、双链、`asset://` 引用 |
| GET | `/kb/notes/{note_id}` | 详情：正文、标签、出链、反链、引用资料 |
| PATCH | `/kb/notes/{note_id}` | 更新标题/正文/文件夹/标签（标签为整体替换）；重建出边 |
| DELETE | `/kb/notes/{note_id}` | 删除（`204`）；入链变未解析 |
| GET | `/kb/notes/{note_id}/backlinks?limit=&offset=` | 反链列表 |
| POST | `/kb/preview` | 渲染预览：`{body_md}` → `{html, links, asset_refs}`；不落库 |
| POST | `/kb/notes/{note_id}/publish-to-blog` | 转博客草稿：`{slug?, title?, summary?}` → `201`/`200` |
| GET | `/kb/notes/{note_id}/assets?limit=&offset=` | 引用资料列表（含 `preview_url`/`download_url`/`resolved`） |
| POST | `/kb/notes/{note_id}/assets` | 显式添加引用：`{asset_id}`（幂等，`201`/`200`） |
| DELETE | `/kb/notes/{note_id}/assets/{asset_id}` | 删除引用（`204`） |
| GET | `/assets/{asset_id}/references` | 资料反查：`{notes:[{id,title}], work_links:[{id,project_id,project_name,item_id,item_title,note}]}` |

```json
// GET /kb/notes/{id}
{
  "id": "c301…", "title": "squashfs 提取失败的三类原因",
  "body_md": "…", "excerpt": "坏块、私有头、xz 流不完整……", "folder": "固件",
  "tags": ["固件", "binwalk"],
  "links": [
    { "title": "squashfs", "note_id": "d9f0…", "resolved": true },
    { "title": "未写的笔记", "note_id": null, "resolved": false }
  ],
  "backlinks": [{ "id": "ab12…", "title": "固件提取流程" }],
  "asset_refs": [
    { "asset_id": "0b1c…", "title": "IoT 固件分析手册 v3.pdf", "mime": "application/pdf",
      "size": 1024000, "preview_url": "/api/v1/assets/0b1c…/preview",
      "download_url": "/api/v1/assets/0b1c…/download", "resolved": true }
  ],
  "created_at": "…", "updated_at": "…"
}
```

- `title_key` 唯一：重名（忽略大小写/空白）返回 `409 note_title_conflict`。`title_key` 仅内部使用，不返回给前端。
- `GET /kb/notes/{id}/backlinks` 与 `GET /kb/notes/{id}/assets` 均返回 `{items, total}` 分页结构；详情响应中的 `backlinks`/`asset_refs` 为前 20 条预览。
- `POST /kb/preview` 与博客发布共用同一渲染器（ADR-P2-9）；预览中的 `[[标题]]` 渲染为 `<a class="wikilink">`，`asset://` 渲染为带 `data-asset-id` 的占位链接。
- 转博客返回：`{ "post_id": "…", "slug": "…", "status": "draft", "created": true }`；同一笔记重复调用 `created=false` 并返回既有草稿。
- 笔记正文限制 256 KiB；`asset://` 指向不存在的资料时保存仍成功，但 `resolved=false`（保存不阻断，避免误删资料后无法编辑）。

### 5.4 博客端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/blog/status` | `{enabled, draft_posts, published_posts, last_built_at, dist_dir, base_url}` |
| GET | `/blog/posts?status=&q=&tag=&limit=&offset=` | 后台文章列表 |
| POST | `/blog/posts` | 新建草稿（`201`） |
| GET | `/blog/posts/{post_id}` | 文章详情（含正文，不含 HTML） |
| PATCH | `/blog/posts/{post_id}` | 更新标题/slug/摘要/正文/标签；已发布文章改为**不同** slug 返回 `409 blog_slug_locked` |
| DELETE | `/blog/posts/{post_id}` | 仅草稿可删；已发布 `409 blog_post_published` |
| GET | `/blog/posts/{post_id}/preview` | `{html, warnings:[{code,message}]}`，使用公开渲染规则 |
| POST | `/blog/posts/{post_id}/publish` | 发布并重建静态站；已发布时幂等重渲染 |
| POST | `/blog/posts/{post_id}/unpublish` | 下线；未发布返回 `409 blog_post_not_published` |
| POST | `/blog/rebuild` | 全量重建（模板/配置变更后用），返回渲染计数与耗时 |

```json
// POST /blog/posts/{id}/publish → 200
{
  "post": { "id": "e5…", "title": "从固件到 SBOM", "slug": "firmware-to-sbom",
            "status": "published", "summary": "…", "tags": ["固件", "SBOM"],
            "published_at": "2026-12-22T10:20:00+00:00", "updated_at": "…",
            "source_note_id": "c301…", "public_url": "https://blog.example.com/posts/firmware-to-sbom.html" },
  "rendered": { "posts": 3, "tags": 5, "pages": 6 },
  "warnings": []
}
```

**发布校验（顺序执行，命中即失败）**

1. 标题去空白后非空、正文去空白后非空 → 否则 `400 invalid_params`。
2. `slug` 匹配 `^[a-z0-9](?:[a-z0-9-]{0,126}[a-z0-9])$` 且全局唯一 → 冲突 `409 blog_slug_conflict`；已发布文章改为不同 slug 在 PATCH 阶段即 `409 blog_slug_locked`（提交相同值视为无变更）。
3. 正文/摘要中的私有引用检查 → 命中 `409 blog_private_reference`，`details` 列出命中片段：
   - `asset://`、`/api/v1/`、`nobady_session`；
   - Markdown 链接/图片目标非绝对 `http(s)`（`mailto:` 仅允许普通链接，不允许图片），相对路径一律拒绝；
   - `[[标题]]` **不阻断**：发布时转换为纯文本（去链接，保留显示文字），并在 `warnings` 中提示数量。
4. 标签归一化后 ≤20 个、每个 ≤32 字符 → 超限 `400 invalid_params`。
5. 渲染与写盘失败 → `500 blog_render_failed`（`details` 仅为阶段名，不含堆栈）。

**发布/下线的补偿语义**

- 发布：先校验 → 提交 DB（状态/published_at）→ 重建静态站；若重建失败，**回滚状态为 draft、清空 published_at**，返回 `500 blog_render_failed`，公开站保持上一次成功构建的内容。
- 下线：提交 DB（draft）→ 重建；重建失败返回 `500`，但 DB 已下线，公开站可能残留旧文件 → 响应 `details` 明确提示「需重试 `POST /blog/rebuild`」。
- 静态构建使用进程内互斥锁（单进程假设），构建到临时目录后整体替换，避免半成品被访问。
- `GET /blog/status.last_built_at` 取 `dist/index.html` 的修改时间（文件不存在则为 `null`），不额外维护构建元数据表。
- `word_count` 定义为去除 Markdown 标记后的非空白字符数（中文按字计），由服务端计算。

### 5.5 标签

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/tags?scope=asset\|note\|blog\|all` | 默认 `asset`（P1 行为不变）；`note`=被笔记引用的标签，`blog`=被文章引用的标签，`all`=合并去重后的总引用次数 |

- 零引用标签不出现在任何 scope。
- 创建/更新笔记与文章时通过 `tags` 数组整体替换关联；标签名大小写不敏感去重，保留首次写法。

### 5.6 状态机

**项目**

```
active ⇄ completed
active|completed → archived
archived → active（恢复）
```

- 进入 `completed` 写 `completed_at`；离开清空。进入 `archived` 写 `archived_at`；恢复清空。
- 其他转换 `409 invalid_status_transition`。`PATCH` 中同时出现 `status` 与不兼容字段不报错，按状态优先。

**任务（工作项）**

```
todo    → doing | blocked | done
doing   → todo | blocked | done
blocked → todo | doing
done    → doing（仅重开）
```

- 进入 `done` 写 `closed_at`；离开清空。其他转换 `409 invalid_status_transition`。
- 删除语义：删除项目 → 任务、项目级引用、日志级联删除；删除任务 → 其 `work_links` 级联删除，`work_logs.item_id` 置空（日志保留）。迁移按此实现，测试需覆盖。

**博客**

```
draft → published（POST /publish）
published → draft（POST /unpublish）
```

- 不接受 `PATCH status`：出现 `status` 字段返回 `400 invalid_params`，必须走发布/下线端点。

### 5.7 鉴权与公私边界

| 面 | 鉴权 | 暴露内容 |
|---|---|---|
| 平台 API `/api/v1/*` | 会话 Cookie（HttpOnly、SameSite=Lax、host-only） | 项目/任务/日志/引用/笔记/文章全文、标签、预览 |
| 博客公开站 `blog.<domain>` | 无（匿名只读） | 仅已发布文章的标题/摘要/正文/标签/发布与更新时间、站点信息、RSS |
| 平台前端 `app.<domain>` | 会话 | 同上，登录后 |

- 博客域名与平台域名**不同主机名**；Cookie 不设 `Domain`，博客子域拿不到会话。
- 公开站不提供任何 `/api` 路由、不支持写操作、不下发 Cookie；Caddy 站点块仅 `root + file_server`，无 `reverse_proxy`。
- 草稿、未发布 slug、笔记原文、资料 URL、项目/任务信息**永不**写入公开目录。
- 发布时对正文做私有引用拦截（§5.4），`warnings` 在后台可见但不进入公开 HTML。

### 5.8 OpenAPI 快照

- 设计稿：[openapi-p2-draft.json](openapi-p2-draft.json)，包含 P1 全部路径 + P2 路径与模型，`info.version = 0.2.0-p2-draft`，仅作实施目标，**不代表已实现**。
- 实施完成后必须：启动后端 → `curl -s http://127.0.0.1:8000/api/v1/openapi.json > docs/openapi-v1.json`，并用 `python -m json.tool` 校验；设计稿保留或删除由实施者决定，但不得让 `openapi-v1.json` 与运行时不一致。
- 破坏性变更（改字段语义/删字段）不允许就地改 v1 响应，必须新增 `/api/v2`（沿用既有约定）。

---

## 6. 博客静态站

### 6.1 输出契约（公开目录）

配置 `NOBADY_BLOG_DIST_DIR`（本地默认 `backend/var/blog-site`，compose 为共享卷 `/srv/blog`）。

```
index.html                 首页（最近 20 篇已发布）
posts/<slug>.html          文章页
tags/<标签>.html            标签页（文件名用原始标签，链接 href 做 URL 编码）
archive.html               按年月归档
about.html                 关于（来自 NOBADY_BLOG_ABOUT_MD，可为空页）
feed.xml                   RSS 2.0（最近 50 篇）
robots.txt                 Allow: /（不含 sitemap）
assets/blog.css            固定样式（随构建写入，不依赖外链 CDN）
```

- 页面无 JavaScript；代码块仅 CSS 呈现（不做服务端高亮）。
- 内部链接使用相对路径（`/posts/...`、`/tags/...`），站点可挂在任意域名根路径。
- 公开 URL：`{NOBADY_BLOG_BASE_URL}/posts/{slug}.html`；`BASE_URL` 为空时 API 返回 `public_url=null`，前端显示「未配置公开域名」。
- 站点标题/描述/作者来自配置：`NOBADY_BLOG_SITE_TITLE`（默认 `Nobady Blog`）、`NOBADY_BLOG_SITE_DESCRIPTION`、`NOBADY_BLOG_AUTHOR`。原型中的「竹外」命名仍待确认，不写死。

### 6.2 发布/下线流程

```
POST /blog/posts/{id}/publish
  → 校验（字段/私有引用）
  → DB: status=published, published_at 首次写入
  → build_site(): 读取全部 published → 渲染到 dist.tmp-<uuid> → 原子替换 dist
  → 返回 public_url + 渲染计数
```

- 全量重建（个人规模 ≤ 数百篇，耗时预期 < 1s；正文总量上限由 256 KiB/篇约束）。
- 已发布数量超过 2000 篇或单次构建 > 5s 时，后续版本再改为增量/worker 构建（P2 不做）。
- 下线/删除草稿/重建规则见 §5.4；公开站文件与 DB 状态最终一致，失败时以 `POST /blog/rebuild` 修复。

### 6.3 渲染与安全

- 渲染器：`markdown-it-py`（`commonmark` + 启用 `table`/`strikethrough`），`html=False`（原始 HTML 转义为文本）、`linkify=False`；链接校验仅允许 `http`/`https`/`mailto`，图片仅 `http`/`https`。
- 模板：Jinja2 `autoescape=True`；正文 HTML 为唯一受信片段（已由渲染器转义），模板中仅该处用 `markupsafe.Markup` 注入，其余变量一律自动转义，禁止 `|safe`。
- 禁止输出：文章 UUID、笔记 UUID、资料 URL、`source_note_id`、标签以外的任何内部元数据。
- 安全头（Caddy 博客站点块）：`Content-Security-Policy: default-src 'none'; style-src 'self'; img-src https: data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`、`X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer`、`-Server`。
- RSS 仅含标题、链接、摘要、发布时间；不内嵌全文以外的私有字段。

### 6.4 部署与隔离

| 项 | 平台 | 博客 |
|---|---|---|
| 域名 | `APP_DOMAIN` | `BLOG_DOMAIN`（不同主机名） |
| 服务 | Next.js + FastAPI + worker | Caddy 静态站点块（`root` + `file_server`） |
| Cookie | `nobady_session`（host-only） | 无 |
| 数据 | PostgreSQL / Redis / 对象存储 | 仅静态文件目录 |
| 访问 | 默认内网/强鉴权 | 公网只读 |

- `deploy/docker-compose.yml`：新增命名卷 `blogdist`，挂载到 `backend:/srv/blog`（可写）与 `caddy:/srv/blog`（只读）；`NOBADY_BLOG_DIST_DIR=/srv/blog`。
- `deploy/Caddyfile`：新增 `{$BLOG_DOMAIN}` 站点块，只做静态文件与安全头；若要求「不同进程」，可把该站点块拆到独立 `caddy-blog` 容器（compose profile `blog`），P2 采用同一 Caddy 的独立站点块（不经过任何平台进程）。
- 本地开发：`NOBADY_BLOG_DIST_DIR=./var/blog-site`，用 `python -m http.server 8081 --directory backend/var/blog-site` 预览；前端用 `NOBADY_BLOG_BASE_URL=http://127.0.0.1:8081`。
- 备份：`deploy/backup.sh` 本地模式需包含 `blog-site` 目录或至少说明可重建（静态产物可重建，**不强制备份**；DB 中的文章必须备份）。

---

## 7. 安全与威胁面

| 威胁 | 场景 | 缓解 |
|---|---|---|
| 私有内容泄漏到公网 | 文章引用了资料库 URL / 内部 API / 笔记双链 | 发布前拦截 `asset://`、`/api/v1/`；双链转纯文本；公开目录只写白名单字段 |
| XSS | 文章/笔记正文含 `<script>` 或 `javascript:` 链接 | `html=False` 转义；链接/图片协议白名单；Jinja2 自动转义；CSP |
| 路径穿越写盘 | slug/tag 被构造为 `../` 或含路径分隔符 | slug 正则强校验；标签文件名使用原始标签但拒绝 `/`、`\`、`..`、控制字符（链接 href 用 `urllib.parse.quote`）；输出路径统一 `Path.resolve()` 后校验前缀 |
| 草稿被索引 | 搜索引擎抓到草稿 | 草稿不写盘；发布才生成文件；`robots.txt` 允许抓取仅公开内容 |
| 越权/未登录访问 | 直接请求 `/api/v1/work\|kb\|blog` | 全部挂 `get_current_principal`；无公开写端点 |
| 引用悬空/伪造 | 引用不存在或跨模块 ID | 创建时经 service 校验目标存在；`job` 仅允许 `module='tool'`；响应带 `resolved` |
| 备份缺失 | 新表未纳入备份 | 备份脚本按 `pg_dump` 全库导出，天然包含新表；恢复演练需覆盖项目/笔记/文章各一条 |
| 静态站构建失败 | 磁盘满/模板错误 | 临时目录构建 + 原子替换；失败回滚发布状态；`/blog/rebuild` 可修复 |
| 双链标题冲突滥用 | 大量同名标题 | 标题唯一约束，冲突返回 409，前端提示改名 |

---

## 8. 测试与验收

### 8.1 验收标准（DoD）

**工作中心**

- [ ] 建项目 → 建 3 个任务 → 状态 `todo→doing→done` → 项目 `progress=100`、`counts.items_done=3`；项目置 `completed` 后 `completed_at` 非空。
- [ ] 逾期任务：`due_on < 今天` 且未完成 → `overdue=true`；`GET /work/items?overdue=true` 只返回这些任务。
- [ ] 项目级/任务级引用各 1 条：`GET /work/projects/{id}/links?include_item_links=true` 全部返回；重复添加 `409 work_link_exists`；不存在的目标 `404 link_target_not_found`；`module='ext'` 的 job `409 work_link_forbidden`。
- [ ] 删除任务后其引用消失、工作日志保留且 `item_id=null`；删除项目（`force=true`）后任务/引用/日志全部消失。
- [ ] 工作日志按 `from/to` 过滤正确（含端点），项目详情 `log_count` 一致。
- [ ] 工作中心不存在任何执行/扫描端点（路由清单人工核对）。

**知识库**

- [ ] 笔记标题大小写/空白不同视为同名 → `409 note_title_conflict`。
- [ ] 保存含 `[[B]]`、`[[B|别名]]`、`[[不存在]]` 的笔记：出链 3 条，`B` 解析成功、别名展示正确、未解析 `resolved=false`；B 详情反链含该笔记。
- [ ] 重命名 B 后，原链接变为未解析（文档化行为），不产生 500。
- [ ] `[手册](asset://<asset_id>)` 保存后 `kb_note_assets` 有记录；资料详情 `GET /assets/{id}/references` 返回该笔记；删除引用后不再返回。
- [ ] 搜索 `q` 命中标题/正文/标签；`limit/offset` 两页无重复且 `total` 正确。
- [ ] `POST /kb/preview` 返回 HTML 中 `<script>` 被转义，`[[...]]` 渲染为 `.wikilink`。
- [ ] 转博客：首次 `201 created=true`，再次 `200 created=false` 且 `post_id` 相同；随后修改笔记不影响文章正文（快照）。

**博客**

- [ ] 发布后 `index.html`、`posts/<slug>.html`、`tags/*.html`、`archive.html`、`feed.xml`、`robots.txt` 全部生成；文章页包含标题、正文、标签、发布日期。
- [ ] 草稿不产生文件；下线后 `posts/<slug>.html` 消失，首页不再出现。
- [ ] 发布含 `/api/v1/assets/…` 或 `asset://` 的正文 → `409 blog_private_reference`，不写盘、状态仍为 draft。
- [ ] 发布含 `[[B]]` 的正文 → 成功，公开 HTML 中为纯文本「B」，无链接、无笔记 ID。
- [ ] 正文含 `<script>alert(1)</script>` → 公开 HTML 中为转义文本，CSP 生效；链接 `javascript:` 被拒。
- [ ] 已发布文章 PATCH `slug` → `409 blog_slug_locked`；DELETE → `409 blog_post_published`；下线后可改可删。
- [ ] 公开站响应无 `Set-Cookie`；直接访问 `blog.<domain>/api/v1/health` 返回 404（静态站无 API）。
- [ ] 平台 Cookie 不带到 `blog.<domain>`（DevTools 验证），博客域名与平台域名不同。
- [ ] `GET /blog/status` 的 `published_posts` 与公开目录文件数一致；`POST /blog/rebuild` 后一致。

**回归与工程**

- [ ] `ruff check` / `ruff format --check` / `mypy app` / `pytest -q` 全绿（P1 23 个用例无回归）。
- [ ] `pnpm lint` / `typecheck` / `test` / `build` 全绿；路由数包含 `/work/projects/[id]`、`/knowledge/[id]`、`/knowledge/new`、`/blog/[id]`。
- [ ] `alembic upgrade head` 在 sqlite 与 PostgreSQL DDL 均通过；`alembic downgrade` 在测试库可执行（不用于生产回滚）。
- [ ] `docs/openapi-v1.json` 由运行时重新生成，与 P2 端点一致；`docs/api-contract-v1.md` 已更新。
- [ ] `deploy/.env.example`、`backend/.env.example` 登记全部新配置；`docker compose config` 与 `caddy validate` 通过。
- [ ] 备份恢复演练包含项目/笔记/文章各一条，`PRAGMA integrity_check` / `pg_dump` 校验通过（另见 §10 风险）。

### 8.2 测试要点（后端 pytest）

| 文件 | 覆盖 |
|---|---|
| `tests/test_work_projects.py` | CRUD、状态机、`progress` 计算、删除保护、逾期计算（固定时区/日期） |
| `tests/test_work_links.py` | 目标校验、幂等冲突、`work_link_forbidden`、软引用 `resolved`、项目+任务合并查询 |
| `tests/test_work_logs.py` | 日期过滤、任务归属校验、任务删除后日志保留 |
| `tests/test_kb_notes.py` | 标题归一化唯一、标签替换、`asset://` 解析、搜索分页、删除后入链未解析 |
| `tests/test_kb_links.py` | `[[标题]]`/别名/未解析、反链、重命名行为、出边重建去重 |
| `tests/test_kb_preview.py` | HTML 转义、协议白名单、wikilink/asset 渲染 |
| `tests/test_blog_posts.py` | 草稿 CRUD、slug 唯一与锁定、删除保护、转博客幂等 |
| `tests/test_blog_publish.py` | 私有引用拦截、双链转纯文本、发布/下线状态补偿、`published_at` 幂等 |
| `tests/test_blog_site.py` | 输出文件集合、RSS、未发布不出现、路径穿越防护、原子替换 |
| `tests/test_markdown.py` | 表格/代码块/转义/链接校验 |

前端：`vitest` 覆盖 slug 生成、日期/逾期展示、状态文案映射；关键路径用无头浏览器跑一遍（登录 → 建项目 → 建任务 → 写笔记 → 转博客 → 发布 → 打开公开站）。

### 8.3 手工回归脚本（实施完成后执行）

```bash
# 后端
cd backend && uv run alembic upgrade head && uv run uvicorn app.main:app --port 8000
# 登录拿 Cookie
curl -c c.txt -X POST localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"dev-password"}'

# 工作中心
curl -b c.txt -X POST localhost:8000/api/v1/work/projects -H 'Content-Type: application/json' \
  -d '{"name":"演示项目","type":"firmware","goal":"验证 P2"}'
curl -b c.txt -X POST localhost:8000/api/v1/work/projects/<id>/items \
  -H 'Content-Type: application/json' -d '{"title":"提取固件","priority":"high","due_on":"2026-12-25"}'

# 知识库 + 转博客 + 发布
curl -b c.txt -X POST localhost:8000/api/v1/kb/notes -H 'Content-Type: application/json' \
  -d '{"title":"演示笔记","body_md":"正文 [[另一篇]]","tags":["演示"]}'
curl -b c.txt -X POST localhost:8000/api/v1/kb/notes/<note_id>/publish-to-blog \
  -H 'Content-Type: application/json' -d '{"slug":"demo-post"}'
curl -b c.txt -X POST localhost:8000/api/v1/blog/posts/<post_id>/publish

# 公开站（本地）
ls backend/var/blog-site/posts/demo-post.html
curl -sI localhost:8081/posts/demo-post.html | grep -i set-cookie   # 应为空
```

---

## 9. 分期与实施顺序

| 阶段 | 内容 | 完成标志 |
|---|---|---|
| P2.0 | 配置项、`services/tagging.py` 抽取（复用 P1 标签逻辑）、`services/markdown.py`、P2 schemas、测试夹具 | `pytest` 无回归，渲染器单测通过 |
| P2.1 | `0003_work_schema` + `services/work.py` + `api/work.py` + 测试 | 工作中心全部端点通过契约测试 |
| P2.2 | `0004_kb_schema` + `services/kb.py` + `api/kb.py` + 测试 | 双链/反链/搜索/引用/转博客通过 |
| P2.3 | `0005_blog_schema` + `services/blog.py` + `services/blog_site.py` + 模板 + `api/blog.py` + 测试 | 发布/下线/静态产物/RSS/边界校验通过 |
| P2.4 | 前端工作中心（列表/详情/表单/引用弹窗） | 手工验收 §8.1 工作中心项 |
| P2.5 | 前端知识库（列表/详情/编辑器/预览/反链/转博客） | 手工验收知识库项 |
| P2.6 | 前端博客后台 + 公开站部署（Caddy/compose/env/README） | 公网域名可访问、无 Cookie/API |
| P2.7 | 集成回归、OpenAPI 快照、备份演练、发布说明 | 全部 DoD 勾选 |

依赖：P2.1 与 P2.2 的迁移相互独立，可并行开发（P2.2 的转博客入口依赖 P2.3 的 `blog_posts` 表，先建表即可）；P2.4–P2.6 各自依赖对应后端完成；P2.7 最后统一。

详细任务拆解见 [p2-todos.md](p2-todos.md)。

---

## 10. 风险与缓解

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| R1 | 工作中心膨胀成项目管理系统 | 工期被吞噬 | 锁定 4 张表与 §1.3 禁做清单；评审新增字段一律拒绝 |
| R2 | 双链按标题关联，重命名断链 | 使用体验下降 | 文档化 + 编辑时提示「重命名会使 N 条入链失效」；P3 再评估 retarget 工具 |
| R3 | ILIKE 搜索在中文/大数据量下体验差 | 找不到笔记 | 个人规模（<5k 篇）可接受；超过阈值切 `tsvector` + 分词或 Meilisearch（ADR-P2-5） |
| R4 | 公私边界泄漏 | 严重安全事故 | 发布拦截 + 只写白名单字段 + 独立静态根 + 无 Cookie/API + CSP；验收含专项用例 |
| R5 | 静态构建阻塞 API 或半成品 | 发布失败/页面错乱 | 单篇 256 KiB、全量构建 <1s；临时目录 + 原子替换 + 状态补偿 |
| R6 | 引用悬空（资料/笔记被删） | 页面 500 | 软引用 + `resolved` 字段；聚合查询必须容错 |
| R7 | 迁移回滚删表 | 数据丢失 | 迁移只增不改；发布说明写明「回滚先备份，不要 downgrade 生产库」 |
| R8 | 备份未覆盖新表 | 恢复丢数据 | `pg_dump` 全库天然覆盖；恢复演练新增三类样本 |
| R9 | 前端重复实现 Markdown 渲染 | 预览与公开站不一致 | 统一服务端渲染器，前端只注入返回 HTML |
| R10 | 中文标题生成 slug 为空 | 发布失败 | 自动回退 `note-<id8>`，前端引导填写英文 slug |

---

## 11. 关键决策记录（ADR-P2）

### ADR-P2-1 工作中心只做「项目 / 任务 / 日志 / 引用」四件事

- **决策**：4 张表（`work_projects` / `work_items` / `work_links` / `work_logs`），进度实时计算，不建里程碑、工时、指派、审批、活动流水表；不做看板拖拽与甘特图。
- **理由**：单人自用，价值在「记录 + 关联」而非项目管理；每增加一类实体都会带来 UI 与状态组合爆炸。
- **代价**：跨项目视图只能靠筛选；里程碑用 `goal` + 日志近似表达。

### ADR-P2-2 交付物只存引用，跨模块不建外键

- **决策**：`work_links.target_type + target_id` 指向 `lib_assets` / `kb_notes` / `jobs` / `job_artifacts`；`target_title` 存创建时快照；读取时经 service 判断 `resolved`。
- **理由**：避免复制文件、避免模块间数据库耦合与级联删除连锁；目标删除后仍可展示「曾引用什么」。
- **代价**：需要逐类型校验与容错；无法用数据库外键保证完整性。
- **补充**：`job` 仅允许 `module='tool'`，从机制上阻止扫描/扩展类任务进入工作中心。

### ADR-P2-3 双链以「归一化标题」为键，重命名不改写引用方正文

- **决策**：`kb_notes.title_key` 唯一；`kb_links` 存 `target_key`；反链读时连接；重命名只改自身 `title_key`，其他笔记正文不动。
- **理由**：改写他人正文属于隐式批量编辑，风险高且难撤销；Obsidian 式「断链可见」更可控。
- **代价**：重命名会产生红链，需要手动修复（P3 可提供批量 retarget）。

### ADR-P2-4 标签复用全局 `tags` 表，`GET /tags` 增加 `scope`

- **决策**：`kb_note_tags`、`blog_post_tags` 均指向既有 `tags.id`；`GET /tags` 新增 `scope=asset|note|blog|all`，默认 `asset`。
- **理由**：避免同名标签多份；跨模块筛选语义统一；默认值保证 P1 契约不变。
- **代价**：标签"删除"仍需人工治理（P2 不提供删除标签接口）。

### ADR-P2-5 P2 知识库搜索用 ILIKE，不引入分词扩展

- **决策**：`q` 对 `title`、`body_md`、标签名做大小写不敏感子串匹配；不建 `tsvector`、不装 `zhparser/pg_jieba`。
- **理由**：部署镜像保持官方 `postgres:16`，不引入编译扩展；个人数据量下子串匹配足够。
- **代价**：无相关性排序、长文性能随数据量下降；超过约 5k 篇或体验不足时切全文索引（接口不变）。

### ADR-P2-6 博客以数据库为事实源，内置 Python 静态渲染器（偏离 v1.0 的 Astro/Git 方案）

- **决策**：文章存 `blog_posts`；发布时用 `markdown-it-py` + Jinja2 生成固定结构的静态文件到独立目录；不使用 Astro/Node 构建，不走 Git 内容源。
- **理由**：需求要求「从知识库发布」，DB 才是草稿与发布的自然事实源；API 进程不能 fork 外部命令，Node 构建需要额外构建服务/镜像；固定模板足以满足 P2（无评论/搜索/统计）。
- **代价**：模板与样式需自己维护，主题能力弱于 Astro；后续若换 Astro/Hugo，只需按 §6.1 的输出契约对接（数据模型不变）。

### ADR-P2-7 公私边界靠「发布时校验 + 静态白名单输出」双重保证

- **决策**：公开站只渲染 `status=published` 的文章，只输出标题/摘要/正文/标签/时间；发布前拦截 `asset://`、`/api/v1/` 与非法链接协议，`[[...]]` 转纯文本；公开目录独立、Caddy 独立站点块、无 Cookie/无 API。
- **理由**：单点（发布器）控制输出面，比在每个页面做权限判断更可靠。
- **代价**：正文中的站内资源无法直接引用（需外链），发布前需要人工补充。

### ADR-P2-8 slug 发布后不可变；已发布文章必须先下线再删除/改 slug

- **决策**：草稿可任意改 slug；`status=published` 时 PATCH slug → `409 blog_slug_locked`，DELETE → `409 blog_post_published`。
- **理由**：避免公开 URL 失效与 RSS 重复条目；P2 不做 301 重定向表。
- **代价**：运营上多一步「下线 → 改 → 再发布」。

### ADR-P2-9 Markdown 渲染统一在服务端，前端不引入渲染依赖

- **决策**：新增 `services/markdown.py`；笔记预览与博客发布共用；`html=False`，链接/图片协议白名单。
- **理由**：预览与公开结果一致；避免前后端两套渲染器产生 XSS 与样式差异；前端不增加 `react-markdown` 等依赖。
- **代价**：预览需网络往返（300ms 防抖），离线编辑体验略差。

---

## 附录 A：P2 新增错误码

| HTTP | code | 场景 |
|---|---|---|
| 400 | `invalid_params` | 通用参数错误（含标签超限、PATCH 传 `status` 给博客） |
| 404 | `project_not_found` | 项目不存在 |
| 404 | `work_item_not_found` | 任务不存在 |
| 404 | `work_log_not_found` | 工作日志不存在 |
| 404 | `work_link_not_found` | 引用不存在 |
| 404 | `link_target_not_found` | 引用目标不存在（`details.target_type/target_id`） |
| 404 | `note_not_found` | 笔记不存在 |
| 404 | `blog_post_not_found` | 文章不存在 |
| 409 | `invalid_status_transition` | 状态机不允许的转换 |
| 409 | `project_not_empty` | 删除非空项目未带 `force=true` |
| 409 | `work_link_exists` | 重复引用 |
| 409 | `work_link_forbidden` | 引用 `module != 'tool'` 的任务 |
| 409 | `note_title_conflict` | 笔记标题（归一化）重复 |
| 409 | `blog_slug_conflict` | slug 已存在 |
| 409 | `blog_slug_locked` | 已发布文章修改 slug |
| 409 | `blog_post_published` | 删除已发布文章 |
| 409 | `blog_post_not_published` | 下线未发布文章 |
| 409 | `blog_private_reference` | 正文含私有引用/非法链接 |
| 409 | `blog_disabled` | 博客功能未启用时调用发布/下线/重建 |
| 500 | `blog_render_failed` | 静态站渲染/写盘失败 |
| 413 | `payload_too_large` | 正文/说明超过上限 |

## 附录 B：Markdown 支持范围

- 支持：标题 1–6、段落、粗体/斜体、删除线、行内代码、围栏代码块（语言标记仅作 class）、引用、有序/无序列表、表格、分隔线、链接、图片、`[[标题]]` / `[[标题|别名]]`、`[文字](asset://<uuid>)`（仅知识库）。
- 不支持/禁用：原始 HTML（转义为文本）、脚注、任务列表、数学公式、mermaid、自动链接（`linkify=False`）、嵌入 HTML 的脚本/样式。
- 博客发布额外限制：链接/图片必须为绝对 `http(s)`（`mailto:` 仅链接），否则拒绝发布。

## 附录 C：P2 新增配置项

| 配置 | 默认 | 说明 |
|---|---|---|
| `NOBADY_TIMEZONE` | `Asia/Shanghai` | 逾期/日志「今天」的时区 |
| `NOBADY_BLOG_ENABLED` | `true` | 关闭时后台仍可编辑草稿；发布/下线/重建返回 `409 blog_disabled` |
| `NOBADY_BLOG_DIST_DIR` | `backend/var/blog-site` | 静态输出目录（compose：`/srv/blog`） |
| `NOBADY_BLOG_BASE_URL` | 空 | 公开站根地址（如 `https://blog.example.com`），用于 `public_url` |
| `NOBADY_BLOG_SITE_TITLE` | `Nobady Blog` | 站点标题 |
| `NOBADY_BLOG_SITE_DESCRIPTION` | 空 | 站点描述 |
| `NOBADY_BLOG_AUTHOR` | 空 | RSS/页脚作者 |
| `NOBADY_BLOG_ABOUT_MD` | 空 | 关于页 Markdown |
| `BLOG_DOMAIN`（deploy） | `blog.example.com` | Caddy 博客站点块域名 |

> 前端「预览公开站点」的外链直接取 `GET /blog/status` 的 `base_url`，不额外引入前端环境变量。

> `blog_disabled` 已归类为 409，响应体为 `{"error":{"code":"blog_disabled","message":"博客功能未启用"}}`；实施时同步补入 `docs/api-contract-v1.md`。
