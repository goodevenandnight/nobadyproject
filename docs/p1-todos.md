# P1 待办与接入点（给全栈工程师）

> **实施状态（2026-12-22，`feature/p1-mvp`）**：资料库模型与迁移、产物归档、`runner-convert`（Pandoc + LibreOffice）、资料库上传/列表/详情/检索/标签/预览、任务详情 SSE、工具箱运行页均已完成；DoD 除「备份脚本与恢复演练」外已在沙箱验证（无 Docker，使用 `local` 执行器）。TOTP、API Token、URL 收藏抓取、集合接口、SSE 事件归档仍留待后续阶段。

P0 已交付可运行底座。P1 的目标是一条**用户可感知的垂直切片**：上传 docx → 转 PDF → 预览 → 归档到资料库 → 打标签 → 可搜索，全程不阻塞 API。

## 1. 先跑通（10 分钟）

```bash
cd backend && cp .env.example .env && uv sync && uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
uv run python -m app.worker        # 另开终端
cd ../frontend && pnpm install && pnpm dev
# 登录 admin / dev-password（backend/.env）
```

验证闭环：工具箱 → 运行「文件哈希」→ 任务页看到状态流转与产物下载。

## 2. 代码接入点

| 要做的事 | 改哪里 |
|---|---|
| 新增 API 端点 | `backend/app/api/*.py`，在 `api/router.py` 注册；业务逻辑写 `services/` |
| 新增表 | `backend/app/models.py` + `alembic revision --autogenerate`（检查生成文件） |
| 新增工具 | 只加 `ext/<name>/tool.yaml` + `runners/<name>/`（Dockerfile），不要改核心代码 |
| 对象存储读写 | `services/storage.py` 的 `StorageProvider`；内容寻址用 `jobs.get_or_create_blob` |
| 执行器行为 | `services/executor.py`（Docker 参数、超时/取消、local 模式） |
| 前端请求 | `frontend/lib/api.ts` + `lib/types.ts` |
| 新增页面 | `frontend/app/(console)/<模块>/page.tsx`，导航在 `app/(console)/layout.tsx` |

## 3. 后端待办

优先级从高到低：

1. **资料库数据模型**：新迁移建 `lib_assets` / `lib_asset_meta` / `tags` / `lib_asset_tags` / `collections` / `collection_items`；`lib_assets.blob_id` 复用 `blobs`。
2. **产物归档接口**：`POST /jobs/{id}/archive` → 生成 `lib_assets` 条目（引用同一 blob，不复制文件）。
3. **`runner-convert` 工具族**：Pandoc（md/docx/html/epub）、LibreOffice headless（doc/xls/ppt/pdf）、libvips（图片）；manifest 声明输入/输出与超时；镜像内预装中文字体。
4. **SSE cursor 语义**：当前以 `job_events.id` 为游标，补充 `Last-Event-ID` 支持与事件保留策略（如 7 天归档到对象存储）。
5. **TOTP**：`users.totp_secret` 字段已预留，登录流程加二次验证；同时补登录失败审计查询。
6. **API Token**：`api_tokens` 表 + `Authorization: Bearer` 依赖 + 作用域校验（P4 前可先只做 `jobs:write`）。
7. **产物校验增强**：压缩包解包预算（深度/文件数/总体积）、MIME 白名单、产物病毒扫描（可选）。
8. **备份与恢复**：`pg_dump` 每日 + MinIO `mc mirror` 异地 + 主密钥离线备份；恢复演练写入验收。
9. **对象存储签名 URL**：确认 MinIO 反代/外部访问时的 endpoint 配置（后端签名地址需对浏览器可达）。

## 4. 前端待办

1. 资料库页面：上传、列表/筛选、标签、详情、预览（图片/PDF/文本/代码四类）。
2. 任务详情页：接 SSE（`EventSource` 需带 Cookie，同源即可）替代轮询，展示实时日志与取消按钮。
3. 工具箱表单增强：文件类型/大小前置校验、参数默认值、JSON Schema 的 `array`/`object` 类型支持。
4. 统一请求错误提示与 401 自动跳登录（当前在 `(console)/layout.tsx` 内处理）。
5. 工作台首页（最近任务、存储用量、快捷工具）——放到 P1 末尾。

## 5. 基础设施待办

- CI 增加镜像构建与 `docker compose config` 校验；预提交钩子跑 ruff/eslint。
- 部署改为 rootless Podman 或执行代理（当前 worker 直挂 `docker.sock`）。
- 日志：API/worker 结构化日志 + 关键事件（任务失败、登录失败）告警。
- 备份脚本与恢复演练（见后端第 8 项）。

## 6. P1 验收（DoD）

- [ ] 上传 docx → 转 PDF → 预览 → 归档 → 打标签 → 可搜索，全程 API 无阻塞
- [ ] 超过工具上限的文件被拒绝，任务记录失败原因
- [ ] 任务失败/超时/取消三种终态均可在 UI 看到明确信息
- [ ] 产物下载走签名 URL（S3）或受控流（本地），不暴露存储路径
- [ ] 新工具接入只需 manifest + 镜像，无平台代码改动
- [ ] 备份脚本可执行，且完成一次恢复演练

## 7. 不要做（P1 范围外）

- 扫描类能力（SBOM/模糊测试）、模糊测试编排
- 工作中心完整实现、知识库/RAG、博客
- 多租户、RBAC、审批流、微服务化
