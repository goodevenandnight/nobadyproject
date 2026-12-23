# 接口契约 v1（P0 冻结；P2 增量见 §5；P3 增量见 §6）

- 版本前缀：`/api/v1`
- 认证：单用户会话 Cookie（`nobady_session`，HttpOnly / SameSite=Lax）。前端通过同源 `/api/v1` 访问，由 Next 反代到后端。
- 所有响应均为 JSON（文件下载除外）；时间字段为 UTC ISO 8601（如 `2026-01-01T00:00:00+00:00`）。

## 1. 统一错误体

```json
{
  "error": {
    "code": "invalid_params",
    "message": "参数不满足工具 schema",
    "details": "sha512 is not one of ['all', 'sha256', 'sha1', 'md5']"
  }
}
```

| HTTP | code 示例 | 场景 |
|---|---|---|
| 400 | `invalid_params` / `payload_too_large` | 参数或文件不合法 |
| 401 | `unauthorized` | 未登录 / 会话过期 |
| 404 | `tool_not_found` / `job_not_found` / `artifact_not_found` / `asset_not_found` / `project_not_found` / `work_item_not_found` / `work_link_not_found` / `work_log_not_found` / `link_target_not_found` / `note_not_found` / `blog_post_not_found` | 资源不存在 |
| 409 | `job_not_cancelable` / `job_not_archivable` / `project_not_empty` / `invalid_status_transition` / `work_link_exists` / `work_link_forbidden` / `note_title_conflict` / `blog_slug_conflict` / `blog_slug_locked` / `blog_post_published` / `blog_post_not_published` / `blog_private_reference` / `blog_disabled` | 状态冲突 / 唯一性冲突 / 公私边界拒绝 |
| 413 | `payload_too_large` | 超出全局或工具声明的大小上限 |
| 415 | `preview_not_supported` | 该 MIME 类型不支持在线预览 |
| 422 | `validation_error` | 请求结构不合法（FastAPI 校验） |
| 429 | `too_many_attempts` | 登录失败次数超限 |
| 500 | `internal_error` | 未预期异常（不返回堆栈） |

> P2 新增错误码已并入上表，完整语义见 [P2 设计 §附录 A](p2-design.md#附录-ap2-新增错误码)。静态站渲染失败统一返回 `500 blog_render_failed`（发布失败会回滚为草稿并清空 `published_at`）。

## 2. 端点

### 2.1 健康检查

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 进程存活，恒 200 |
| GET | `/health/ready` | 依赖检查；DB 或对象存储失败返回 503 |

```json
{
  "status": "ok",
  "version": "0.1.0",
  "checks": { "database": "ok", "storage": "ok", "redis": "unavailable" }
}
```

> Redis 缺失只降级事件广播（SSE 走 0.8s 轮询），不影响 readiness 判定。

### 2.2 认证

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| POST | `/auth/login` | `{"username","password"}` | `200 {id,username,is_active}` + Set-Cookie |
| POST | `/auth/logout` | - | `204` + 清除 Cookie |
| GET | `/auth/me` | - | `200 {id,username,is_active}` / `401` |

登录限流：窗口内失败超过 `NOBADY_LOGIN_MAX_ATTEMPTS`（默认 10）返回 429。

### 2.3 工具

`GET /tools?category=toolbox|extension`

```json
[
  {
    "name": "hash",
    "title": "文件哈希",
    "description": "计算文件的 SHA-256 / SHA-1 / MD5",
    "category": "toolbox",
    "schema_version": 1,
    "image": "nobady/runner-hash:0.1",
    "network": "none",
    "resources": { "cpu": 0.5, "memory": "128Mi", "timeout": 60, "pids": 32 },
    "inputs": [{ "name": "src", "type": "file", "accept": ["application/octet-stream"], "max_size": 52428800 }],
    "params": {
      "type": "object",
      "properties": { "algorithms": { "type": "string", "enum": ["all", "sha256", "sha1", "md5"], "default": "all" } }
    },
    "outputs": [{ "name": "result", "type": "artifact", "kind": "json" }]
  }
]
```

前端直接按 `params` 的 JSON Schema 渲染表单，新增工具零前端改动。

### 2.4 任务

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/jobs` | `multipart/form-data`：`tool_name`、`params`（JSON 字符串，可省略）、`file`；返回 `202 {job_id,status}` |
| GET | `/jobs?status=&limit=&offset=` | 返回 `{items:[Job], total}` |
| GET | `/jobs/{id}` | 任务详情，含 `params`、`inputs`（sha256/size）、`artifacts`（含 `download_url`） |
| GET | `/jobs/{id}/events` | SSE 实时事件流 |
| GET | `/jobs/{id}/events/history?cursor=&limit=` | 历史事件（JSON 数组） |
| POST | `/jobs/{id}/cancel` | 排队中直接取消；执行中置 `cancel_requested`，worker 终止容器 |

任务状态机（终态不可回退）：

```
queued ──→ running ──→ succeeded
   │           ├──→ failed
   │           ├──→ timeout
   │           └──→ canceled
   └──→ canceled（未开始即取消）
```

创建任务示例：

```bash
curl -b cookies.txt -X POST http://localhost:8000/api/v1/jobs \
  -F tool_name=hash -F 'params={"algorithms":"all"}' -F file=@sample.txt
```

### 2.5 产物

`GET /artifacts/{id}/download`

- S3/MinIO：`307` 跳转到短期签名 URL（默认 600s，`NOBADY_S3_PRESIGN_SECONDS`）。
- 本地存储：直接返回文件流，带 `Content-Disposition`。
- 下载需登录；不暴露存储路径与 bucket 结构。

### 2.6 SSE 协议

```
id: 6
event: log
data: {"id":6,"ts":"...","level":"info","message":"任务完成，产出 2 个文件","data":{"artifacts":["hashes.txt","result.json"]}}

event: done
data: {"status":"succeeded"}
```

- 事件类型：`log`、`done`、`error`。
- 断线重连用 `?cursor=<最后收到的 id>`；服务端以 `job_events.id` 作为游标。
- Header：`Cache-Control: no-cache`、`X-Accel-Buffering: no`；Caddy 对该路径关闭缓冲。

### 2.7 资料库（P1 新增）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/assets` | `multipart/form-data`：`file`（必填）、`title`、`description`、`tags`（JSON 数组字符串） |
| GET | `/assets?q=&tag=&kind=&source_type=&source_job_id=&limit=&offset=` | 列表与检索，返回 `{items, total}`；`source_job_id` 用于回查某任务的归档产物 |
| GET | `/assets/{id}` | 详情，额外返回 `source_url` 与 `meta` |
| PUT | `/assets/{id}/tags` | `{"tags": ["a","b"]}`，整体替换标签 |
| GET | `/assets/{id}/preview` | 在线预览（inline）；图片/PDF/文本/JSON，超限或类型不支持返回 415/413 |
| GET | `/assets/{id}/download` | 与产物下载相同策略（S3 307 签名 / 本地受控流） |
| GET | `/tags` | `[{name, count}]`，按使用次数倒序 |

`Asset` 响应结构：

```json
{
  "id": "…",
  "title": "sample.pdf",
  "kind": "file",
  "source_type": "archive",
  "filename": "sample.pdf",
  "mime": "application/pdf",
  "size": 33398,
  "sha256": "…",
  "description": "来自任务 … 的产物 …",
  "source_job_id": "…",
  "source_artifact_id": "…",
  "tags": ["转PDF"],
  "download_url": "/api/v1/assets/{id}/download",
  "preview_url": "/api/v1/assets/{id}/preview",
  "created_at": "2026-01-01T00:00:00+00:00",
  "updated_at": "2026-01-01T00:00:00+00:00"
}
```

- 上传去重：内容按 sha256 内容寻址；相同内容 + 相同标题的重复上传返回已有条目，`deduplicated=true`，不新增 blob。
- 同内容不同标题允许建多个条目，但底层 blob 只有一份。
- 上传超限返回 `413 payload_too_large`；空文件返回 `400 invalid_params`。
- 搜索 `q` 匹配标题、文件名、描述与标签；`tag` 精确匹配标签名；`GET /tags` 只返回仍被引用的标签（零计数标签不出现）。
- 预览上限由 `NOBADY_MAX_PREVIEW_BYTES`（默认 20MiB）控制。

### 2.8 任务产物归档（P1 新增）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/jobs/{id}/artifacts` | 产物列表（独立于任务详情，便于前端复用） |
| POST | `/jobs/{id}/archive` | `{"artifact_ids": ["…"], "title": "…", "tags": ["…"]}`，省略 `artifact_ids` 表示全部产物 |

```json
{ "assets": [Asset], "created": 1, "deduplicated": 0 }
```

- 仅 `succeeded` 任务可归档，否则 `409 job_not_archivable`。
- 归档只新增 `lib_assets` 条目并引用同一 `blobs`（不复制文件）。
- 以 `source_artifact_id` 幂等：同一产物重复归档返回已有条目（`deduplicated` 计数）。
- 跨任务的 `artifact_id` 返回 `404 artifact_not_found`；批量归档时不允许自定义 `title`。

## 3. manifest 契约（tool.yaml，schema_version = 1）

| 字段 | 必填 | 说明 |
|---|---|---|
| `schema_version` | 是 | 当前仅支持 `1` |
| `min_platform_version` | 否 | 高于平台版本时跳过加载 |
| `name` / `title` / `description` | name/title 必填 | `name` 匹配 `^[a-z0-9][a-z0-9-]{1,63}$` |
| `category` | 否 | `toolbox`（默认）/ `extension` |
| `image` | 是 | 容器镜像，生产建议固定 digest |
| `network` | 否 | P0 仅支持 `none`；`egress-allowlist` 会 fail-closed（P4 实现） |
| `resources` | 否 | `cpu` / `memory`（如 `512Mi`）/ `timeout`（秒）/ `pids` |
| `inputs` | 否 | P0 必须且只能有一个 `type: file` 输入；`max_size` 与全局上限取较小值 |
| `params` | 否 | JSON Schema，用于后端校验与前端表单渲染；支持 `default` |
| `outputs` | 否 | 产物声明，P0 仅用于展示，实际按输出目录收集 |
| `entrypoint` | 是 | 追加到镜像 ENTRYPOINT 的参数；支持 `{{params.x}}` 模板 |
| `dev.entrypoint` | 否 | 仅 `NOBADY_EXECUTOR=local` 使用；可用变量：`{{input_path}}`、`{{in_dir}}`、`{{out_dir}}`、`{{runners_dir}}`、`{{params.x}}` |

执行约定：

- 容器内输入挂载为只读 `/work/in/<input.name>`；输出目录固定 `/work/out`（可写）。
- 后端会校验上传文件的 `Content-Type` 是否匹配 `inputs[].accept`（支持 `*/*` 与 `type/*` 通配）；不匹配返回 `400 invalid_params`，超出 `max_size` 或全局上限返回 `413 payload_too_large`。
- 根文件系统只读，`/tmp` 为 64MB tmpfs；非 root、`--cap-drop ALL`、`no-new-privileges`、无网络。
- 退出码 0 且未超时/取消 → 收集 `/work/out` 下所有普通文件（跳过符号链接与越界路径），按 sha256 内容寻址入库。
- 产物数量与总体积上限：`NOBADY_MAX_ARTIFACT_COUNT` / `NOBADY_MAX_ARTIFACT_BYTES`。

P4 预留（字段可写但未实现）：多输入 `type: artifact`、`report-structured` 输出、`egress-allowlist` 网络、长任务独立队列。

## 4. P1 已落地（向前兼容）

- `POST /assets`（上传）、`GET /assets`、`GET /assets/{id}`、`GET /assets/{id}/preview`、`GET /assets/{id}/download`
- `PUT /assets/{id}/tags`（整体替换）、`GET /tags`
- `GET /jobs/{id}/artifacts`（独立列表，便于资料库引用）
- `POST /jobs/{id}/archive`（产物一键归档到资料库，返回 assets 列表）
- 幂等：归档按 `source_artifact_id` 幂等；上传按 `(sha256, title)` 去重
- 仍未实现（按原计划推迟）：`Idempotency-Key` 头、`Authorization: Bearer <api_token>` + 作用域（P4）、URL 收藏与抓取、集合接口

破坏性变更必须新增 `/api/v2`，不得就地修改 P0 已冻结的响应结构。

---

## 5. P2 增量契约（v0.2.0 已实现）

> 完整字段、状态机、验收与 ADR 见 [p2-design.md](p2-design.md)；运行时快照见 [openapi-v1.json](openapi-v1.json)（已包含全部 P2 端点）。设计目标稿 [openapi-p2-draft.json](openapi-p2-draft.json) 保留作历史对照。

### 5.1 通用

- 全部端点要求会话 Cookie；列表统一 `limit`（默认 20，最大 100）+ `offset`，响应 `{"items": [...], "total": n}`。
- 时间 UTC ISO 8601；`YYYY-MM-DD` 日期字段按 `NOBADY_TIMEZONE`（默认 `Asia/Shanghai`）解释；逾期由服务端计算。
- 分页默认排序：项目 `updated_at DESC`；任务 `due_on ASC NULLS LAST, created_at DESC`；日志 `log_date DESC, created_at DESC`；笔记/文章后台 `updated_at DESC`。
- 文本上限：笔记/文章正文 256 KiB、项目/任务说明 32 KiB、日志 4000 字符、标签 32 字符/实体最多 20 个；超限 `413 payload_too_large`。

### 5.2 工作中心

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/work/summary` | `{active_projects, items_total, items_done, items_doing, items_overdue, links_total, logs_this_week}` |
| GET/POST | `/work/projects` | 列表（`status`/`q`）/ 创建 |
| GET/PATCH/DELETE | `/work/projects/{project_id}` | 详情 / 局部更新（含状态）/ 删除（非空需 `force=true`） |
| GET/POST | `/work/projects/{project_id}/items` | 项目任务列表 / 创建 |
| GET | `/work/items?project_id=&status=&due_before=&overdue=&q=&limit=&offset=` | 全局任务列表 |
| GET/PATCH/DELETE | `/work/items/{item_id}` | 详情 / 更新（含状态）/ 删除 |
| GET/POST | `/work/items/{item_id}/links` | 任务级引用列表 / 添加 |
| GET/POST | `/work/projects/{project_id}/links?target_type=&include_item_links=true` | 项目级引用（可合并任务级） |
| DELETE | `/work/links/{link_id}` | 删除引用 |
| GET/POST | `/work/logs` | 工作日志列表（`project_id`/`item_id`/`from`/`to`）/ 创建 |
| PATCH/DELETE | `/work/logs/{log_id}` | 更新 / 删除 |

- `work_links.target_type ∈ {asset, note, job, artifact}`；`job` 仅允许 `module='tool'`，否则 `409 work_link_forbidden`。
- 引用目标不存在 → `404 link_target_not_found`；重复 → `409 work_link_exists`；目标事后删除 → `resolved=false` + `target_title` 快照，不报错。
- 项目状态：`active ⇄ completed`、`active|completed → archived`、`archived → active`；任务状态：`todo ↔ doing`、`doing → done`、`doing/blocked ↔`、`done → doing`（仅重开）；非法转换 `409 invalid_status_transition`。
- 项目删除：任务/项目级引用/日志级联删除；任务删除：引用级联、日志保留（`item_id=null`）。

### 5.3 知识库

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/kb/notes` | 列表（`q`/`tag`/`folder`）/ 创建 |
| GET/PATCH/DELETE | `/kb/notes/{note_id}` | 详情 / 更新（`tags` 出现即整体替换）/ 删除 |
| GET | `/kb/notes/{note_id}/backlinks` | 反链列表 |
| POST | `/kb/preview` | `{body_md}` → `{html, links, asset_refs}`，不落库 |
| POST | `/kb/notes/{note_id}/publish-to-blog` | 转博客草稿，幂等：首次 `201 created=true`，重复 `200 created=false` |
| GET/POST | `/kb/notes/{note_id}/assets` | 引用资料列表 / 显式添加（幂等） |
| DELETE | `/kb/notes/{note_id}/assets/{asset_id}` | 删除引用 |
| GET | `/assets/{asset_id}/references` | 反查引用该资料的笔记与工作项 |

- 标题按「小写 + 空白压缩」归一化唯一，冲突 `409 note_title_conflict`。
- 出边按 `target_key` 去重（`kb_links` 唯一约束 `(from_note_id, target_key)`）：`[[B]]` 与 `[[B|别名]]` 共用一条边；别名只在渲染 HTML 中体现。
- 详情响应额外返回 `html`（服务端渲染结果），便于前端零依赖展示；`asset_refs` 仅包含仍存在的资料（外键约束）。
- `[[标题]]` / `[[标题|别名]]` 存为出边；未命中返回 `resolved=false`；重命名不改写引用方正文。
- `[文字](asset://<uuid>)` 保存时入 `kb_note_assets`（只增不删）；资料不存在时预览返回 `resolved=false`，保存只登记仍存在的资料（`kb_note_assets` 对 `lib_assets` 有外键）。
- 搜索为大小写不敏感子串匹配（标题/正文/标签），转义 `%` 与 `_`。

### 5.4 博客（后台，私有）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/blog/status` | `{enabled, draft_posts, published_posts, last_built_at, dist_dir, base_url}` |
| GET/POST | `/blog/posts` | 列表（`status`/`q`/`tag`）/ 新建草稿 |
| GET/PATCH/DELETE | `/blog/posts/{post_id}` | 详情 / 更新 / 删除（仅草稿） |
| GET | `/blog/posts/{post_id}/preview` | `{html, warnings}`，按公开渲染规则 |
| POST | `/blog/posts/{post_id}/publish` | 发布并重建静态站；已发布时幂等重渲染 |
| POST | `/blog/posts/{post_id}/unpublish` | 下线；未发布 `409 blog_post_not_published` |
| POST | `/blog/rebuild` | 全量重建，返回渲染计数与耗时 |

- `slug` 规则 `^[a-z0-9](?:[a-z0-9-]{0,126}[a-z0-9])$`；冲突 `409 blog_slug_conflict`；已发布改 slug `409 blog_slug_locked`；删除已发布 `409 blog_post_published`。
- 发布前私有引用检查：`asset://`、`/api/v1/`、`nobady_session`、非绝对 `http(s)` 链接/图片 → `409 blog_private_reference`；`[[...]]` 转纯文本并给出 `warnings`。
- 发布返回 `{post, rendered:{posts,tags,pages}, warnings}`，`post.public_url = {NOBADY_BLOG_BASE_URL}/posts/{slug}.html`（未配置时为 `null`）。
- 博客关闭（`NOBADY_BLOG_ENABLED=false`）时发布/下线/重建返回 `409 blog_disabled`。

### 5.5 公开博客站（非 API）

- 由 Caddy 独立站点块（`{$BLOG_DOMAIN}`）直接提供静态文件，**不经过** Next.js/FastAPI，无 Cookie、无 `/api`。
- 输出：`/index.html`、`/posts/<slug>.html`、`/tags/<标签>.html`（链接 href 做 URL 编码）、`/archive.html`、`/about.html`、`/feed.xml`、`/robots.txt`、`/assets/blog.css`。
- 只包含已发布文章；不含文章/笔记 UUID、资料 URL、`source_note_id` 等内部字段。

### 5.6 标签

- `GET /tags?scope=asset|note|blog|all`：默认 `asset`，与 P1 行为一致；零引用标签不返回；`all` 为合并后的总引用次数。

## 6. P3 增量契约（固件提取）

> 设计与验收见 [p3-design.md](p3-design.md)。**本节不新增端点、不修改既有响应结构**，因此 [openapi-v1.json](openapi-v1.json) 无需重建；P3 仅新增一个 `toolbox` 工具与它的产物契约。

### 6.1 工具

`GET /tools?category=toolbox` 新增 `firmware-extract`：

| manifest 字段 | 值 |
|---|---|
| `name` / `title` | `firmware-extract` / 固件提取 |
| `inputs[0]` | `src`，`type=file`，`accept=["*/*"]`，`max_size=104857600`（100 MiB，与全局上限取小） |
| `network` | `none` |
| `resources` | `cpu=2.0`、`memory=1Gi`、`timeout=900`、`pids=256` |
| `params` | `depth`（1–8，默认 4）、`max_files`（1–10000，默认 2000）、`max_bytes`（1 MiB–512 MiB，默认 128 MiB）、`package_bytes`（1 MiB–128 MiB，默认 64 MiB）、`include_partitions`（boolean，默认 false） |
| `outputs` | `report`（json）、`package`（file）、`summary`（file） |

任务创建、状态机、SSE、取消、归档与下载全部复用 §2.4、§2.5、§2.8 的既有契约。

### 6.2 产物

成功任务固定产出 3 个 artifact（**不会**把解包目录逐文件入库）：

| 名称 | MIME | 说明 |
|---|---|---|
| `report.json` | `application/json` | 结构化报告，`schema_version=1` |
| `summary.txt` | `text/plain` | 人可读的文件树/警告摘要 |
| `extracted.zip` | `application/zip` | 受 `package_bytes` 约束的提取结果包；未打入的文件在报告 `omitted` 中列出 |

`GET /jobs/{id}` 的 `artifacts[]` 与 `GET /artifacts/{id}/download` 行为不变。

### 6.3 `report.json`（schema_version = 1）

```json
{
  "schema_version": 1,
  "tool": "firmware-extract",
  "runner_version": "0.3.0",
  "status": "succeeded|partial",
  "input": {
    "filename": "firmware.bin",
    "size": 1048576,
    "sha256": "…",
    "format": "gzip",
    "description": "gzip 压缩流"
  },
  "engine": { "name": "builtin", "external_tools": { "unsquashfs": true } },
  "limits": {
    "depth": 4,
    "max_files": 2000,
    "max_bytes": 134217728,
    "package_bytes": 67108864,
    "include_partitions": false
  },
  "stats": {
    "nodes": 12,
    "files": 8,
    "directories": 3,
    "partitions": 0,
    "extracted_bytes": 4096,
    "packaged_files": 7,
    "packaged_bytes": 4000,
    "warnings": 0,
    "omitted": 1
  },
  "partitions": [
    {
      "index": 1,
      "scheme": "gpt",
      "offset": 1048576,
      "size": 8388608,
      "type": "Linux filesystem",
      "type_code": "0fc63daf-8483-4772-8e79-3d69d8477de4",
      "name": "rootfs",
      "bootable": false,
      "detected_format": "squashfs"
    }
  ],
  "tree": [
    {
      "path": "firmware.bin.d/rootfs/etc/passwd",
      "parent": "firmware.bin.d/rootfs/etc",
      "kind": "file|directory|partition",
      "size": 30,
      "format": "raw",
      "description": "未识别的二进制数据",
      "status": "extracted|detected|skipped|depth_limited|budget_exceeded|error",
      "depth": 3,
      "container": false,
      "note": null
    }
  ],
  "warnings": [{ "code": "unsafe_path", "message": "归档成员路径不安全，已跳过", "path": "../../etc/passwd" }],
  "omitted": [{ "path": "firmware.bin.d/large.bin", "size": 104857600, "reason": "package_budget" }],
  "duration_ms": 1234
}
```

### 6.4 失败与部分完成

- **任务失败**（`status=failed`、`error_code=tool_failed`）：输入为空、根归档损坏/加密、外部命令在根节点失败、磁盘写入失败等无法继续的情况；`error_message` 含中文原因（截断 2000 字符）。
- **部分完成**（任务 `succeeded`，报告 `status=partial`）：路径穿越/符号链接被跳过、预算触顶、深层归档损坏、外部后端缺失、未知格式等；前端在报告卡片顶部展示警告，任务本身不判失败。
- 解包预算由 runner 强制执行：深度、文件数、解压总字节、提取包字节；触顶后停止继续解包并保留已完成结果。

