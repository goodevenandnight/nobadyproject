# 开发规范（P0 冻结）

目标：单人/极小团队长期维护，规则宁少勿多，但必须可执行、可检查。

## 1. 分支与提交

- `main` 为不可直推的保护分支，只接受 PR（或 merge 后的线性提交）。
- 分支命名：
  - `feature/<阶段>-<主题>`：如 `feature/p0-scaffold`、`feature/p1-assets`
  - `fix/<主题>`、`docs/<主题>`、`chore/<主题>`
- 提交信息遵循 Conventional Commits，scope 限定为：
  `backend` / `frontend` / `deploy` / `docs` / `ext` / `ci`

```
feat(backend): 增加任务取消与容器终止
fix(frontend): 修复登录后未跳转工作台
docs(architecture): 冻结 v1.0 决策
```

- 一次提交只做一件事；迁移文件、manifest 变更必须与对应代码同提交。
- 禁止 force push 到 `main`；rebase 自己的 feature 分支后再合并。

## 2. 代码风格

后端（`backend/`）：

- `ruff format`（line-length 100）+ `ruff check`（E/F/I/UP/B/SIM）
- `mypy app`：函数必须标注类型；`disallow_untyped_defs = true`
- 异步优先：API 进程内不做阻塞 IO；文件读写、外部命令走 `asyncio.to_thread` 或 worker
- Pydantic v2 模型放 `app/schemas.py`；ORM 放 `app/models.py`；跨模块复用放 `app/services/`

前端（`frontend/`）：

- TypeScript strict；`pnpm lint` + `pnpm typecheck` 必须通过
- 组件默认 Server Component，需要状态/事件时显式 `"use client"`
- 页面级数据请求统一走 `lib/api.ts`，错误统一 `describeError`
- 样式：Ant Design 组件 + `app/globals.css` 少量布局类，不引入 CSS 框架

## 3. 模块边界（硬约束）

1. **API 进程永不 fork 外部命令**；一切工具执行只发生在 worker → 一次性容器。
2. **runner 永不连数据库、不访问网络**（除 P4 白名单 runner）。
3. 跨模块只经 service 接口调用，禁止直接读写其他模块的表；表名按模块前缀（`tool_/work_/lib_/kb_/ext_`）。
4. 工作中心只存引用（`target_type + target_id`），不复制文件、不内嵌扫描/执行逻辑。
5. 预览、转换等"顺手功能"必须有明确上限（格式数量、体积、超时），不允许无限扩张。
6. 平台与博客物理隔离：不同进程、不同域名/Cookie 域、不同数据库。

## 4. 迁移与 manifest

- 迁移只增不改：已合并的 revision 不允许修改；命名 `NNNN_描述`（如 `0001_initial_core_schema`）。
- 新增迁移后必须在 sqlite（开发）与 PostgreSQL（`alembic upgrade head --sql` 或真实库）各验证一次。
- manifest 变更需递增 `schema_version` 才能引入不兼容字段；平台侧先支持新版本再启用工具。
- 新增工具 = `ext/<name>/tool.yaml` + 镜像，禁止为此修改平台核心代码；镜像需固定 tag/digest。

## 5. 检查清单（PR 合并前）

- [ ] `ruff check` / `ruff format --check` / `mypy app` / `pytest` 全绿
- [ ] `pnpm lint` / `typecheck` / `test` / `build` 全绿
- [ ] 新增配置项已登记到 `deploy/.env.example` 与 `backend/.env.example`
- [ ] 新增接口已更新 `docs/api-contract-v1.md`
- [ ] 涉及权限/文件/命令执行的改动，说明威胁面与缓解措施
- [ ] 无密钥、口令、真实主机名进入仓库
