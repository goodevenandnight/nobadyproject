# 接口契约 v1（P0 冻结）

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
| 404 | `tool_not_found` / `job_not_found` / `artifact_not_found` / `asset_not_found` | 资源不存在 |
| 409 | `job_not_cancelable` / `job_not_archivable` | 任务已进入终态 / 任务未成功或无产物，不能归档 |
| 413 | `payload_too_large` | 超出全局或工具声明的大小上限 |
| 415 | `preview_not_supported` | 该 MIME 类型不支持在线预览 |
| 422 | `validation_error` | 请求结构不合法（FastAPI 校验） |
| 429 | `too_many_attempts` | 登录失败次数超限 |
| 500 | `internal_error` | 未预期异常（不返回堆栈） |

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
