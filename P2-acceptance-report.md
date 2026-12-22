# P2 独立验收报告（v0.2.0 / feature/p2-core）

- 验收对象：`feature/p2-core @ fcc930b`（基线 P1 `ac42e21`），工作区干净
- 验收人：测试工程师（独立验收，未修改业务代码、未提交代码）
- 验收日期：2026-12-22
- 验收方式：独立搭环境 + 独立黑盒 HTTP 脚本 + 真实 Chrome 端到端 + 静态配置审阅
- 结论：**有条件放行**。功能与安全验收全部通过，未发现阻断级缺陷；发现 1 个低危测试稳定性缺陷（D-01），建议合并前修复或在 CI 中标记。

> **2026-12-23 更新**：D-01 已在 `feature/p2-core @ 91ed0e8` 关闭（连续 10 次用例通过、全量 83 passed、定点 HTTP 10/10），可正式放行；详见 [D-01 针对性回归报告](D-01-regression-report.md)。

---

## 一、结论摘要

| 维度 | 结果 |
|---|---|
| 工作中心闭环 | 通过（42/42 项） |
| 知识库闭环 | 通过（29/29 项） |
| 博客发布闭环 | 通过（17/17 项） |
| 公开站隔离与泄露 | 通过（6/6 项） |
| 博客禁用 / 构建失败回滚 | 通过（2/2 + 6/6 项） |
| P1 回归（HTTP 闭环） | 通过（9/9 项；P1 专项 pytest 23 passed） |
| 边界与安全补充 | 通过（19/19 项） |
| 独立 HTTP 断言合计 | **135/135 通过** |
| 前端浏览器端到端 | **22/22 通过，控制台错误 0，失败请求 0** |
| 后端质量门禁 | ruff / format / mypy 通过；pytest 83 passed（但存在 D-01 偶发失败） |
| 迁移 | sqlite 26 表；降级到 `0002_library` 后 10 张 P2 表清空；PostgreSQL DDL 26 个 `CREATE TABLE`，含 CHECK 与部分唯一索引 |
| 部署配置 | 仅静态审阅通过；沙箱无 Docker/Caddy，未实跑 |
| 缺陷 | 0 个阻断/严重/一般；1 个低危（测试稳定性） |

**放行意见**：P2 三条闭环、公私边界、P1 兼容性均达到验收标准，可放行；放行前建议修复 D-01，并在目标机补做 Docker Compose + Caddy + PostgreSQL 首跑（尤其 HTTPS/CSP、只读卷、Cookie 隔离）。

---

## 二、环境与预览地址

### 2.1 环境

| 项 | 值 |
|---|---|
| 仓库 / 分支 / HEAD | `/home/trae/nobadyproject` / `feature/p2-core` / `fcc930b` |
| 数据库 | sqlite + aiosqlite（独立库 `/tmp/p2accept/accept.db`，从空库执行 `alembic upgrade head`） |
| 存储 / 执行器 | `local` / `local`（无容器隔离，仅验收用可信输入） |
| 时区 | `Asia/Shanghai`（逾期与「今天」口径） |
| Python / Node | Python 3.13.5（uv 0.12.5）/ Node 22.23.4（pnpm 10.12.4） |
| 浏览器 | Google Chrome 157.0.8103.38（CDP） |
| Docker / Caddy | **均不可用**（沙箱无二进制/daemon；按要求使用 sqlite + local 替代，Docker/Caddy/PG 仅静态审阅 + PG DDL） |
| 服务实例 | 8000 主实例、8003 构建失败回滚实例、8004 博客禁用实例、8081 公开静态站、3000 前端生产构建 |

### 2.2 确切预览地址（含端口与路径）

| 用途 | 地址 |
|---|---|
| 平台登录 | `http://127.0.0.1:3000/login`（账号 `admin` / `accept-password`） |
| 工作中心 | `http://127.0.0.1:3000/work` |
| 知识库 | `http://127.0.0.1:3000/knowledge` |
| 博客后台 | `http://127.0.0.1:3000/blog` |
| 公开站首页 | `http://127.0.0.1:8081/` |
| 公开站文章页示例 | `http://127.0.0.1:8081/posts/ui-136723.html` |
| 后端 API / OpenAPI | `http://127.0.0.1:8000/api/v1/health`、`http://127.0.0.1:8000/api/v1/docs` |

> 桌面 Chrome 已保留登录页、工作中心、知识库、博客后台、公开站首页与文章页标签，可直接查看。

---

## 三、验收方法与规模

1. **独立环境**：从空库执行 3 个 P2 迁移（`0003_work` / `0004_kb` / `0005_blog`），不依赖开发者的 `dist/*` 验证日志。
2. **黑盒 HTTP**：自写脚本 [`acceptance/scripts/accept_http.py`](acceptance/scripts/accept_http.py)，通过真实 HTTP 覆盖三条闭环、安全边界、失败注入与 P1 回归；自写 [`acceptance/scripts/accept_extra.py`](acceptance/scripts/accept_extra.py) 覆盖超大/非法输入。
3. **真实浏览器**：自写 CDP 脚本 [`acceptance/scripts/cdp-ui.js`](acceptance/scripts/cdp-ui.js)，在真实 Chrome 中登录、建项目/任务/日志、写笔记、转博客、发布/下线/再发布，并打开公开站；采集控制台错误与失败请求。
4. **失败注入**：单独实例把博客输出父目录 `chmod 500`，验证构建失败回滚、旧站保留、无临时目录残留、`/blog/rebuild` 修复。
5. **配置审阅**：README、`deploy/Caddyfile`、`deploy/docker-compose.yml`、`.env.example`、`deploy/backup.sh` 与实现对照（Docker/Caddy 不可实跑）。

所有断言与证据在 [`acceptance/logs/`](acceptance/logs/)；截图在 [`acceptance/screenshots/`](acceptance/screenshots/)。

---

## 四、结果总览

### 4.1 独立 HTTP 验收（135 项）

| 模块 | 通过/总数 | 证据 |
|---|---|---|
| 环境与鉴权基座 | 5/5 | `acceptance/logs/http-results.json` |
| 工作中心 | 42/42 | 同上 |
| 知识库 | 29/29 | 同上 |
| 博客 | 17/17 | 同上 |
| 公开站隔离与泄露 | 6/6 | 同上 |
| 博客禁用 | 2/2 | 同上 |
| 静态构建失败回滚 | 6/6 | 同上 |
| P1 回归（HTTP） | 9/9 | 同上 |
| 边界与安全补充 | 19/19 | `acceptance/logs/extra-results.json` |

全量日志：[`acceptance/logs/http-final.log`](acceptance/logs/http-final.log)、[`acceptance/logs/extra-run.log`](acceptance/logs/extra-run.log)。

### 4.2 前端浏览器验收（22 项）

- 登录 → 工作中心建项目 → 项目详情建任务/记日志 → 知识库新建笔记（含红链预览与空标题错误提示）→ 转博客草稿 → 发布 → 下线 → 再发布 → 博客后台 → 公开站文章/首页。
- **控制台错误 0，失败网络请求 0**；工作中心/知识库/公开站均无横向溢出，表头列宽正常（无竖排换行）。
- 证据：[`acceptance/logs/ui-results.json`](acceptance/logs/ui-results.json)、[`acceptance/logs/ui-run3.log`](acceptance/logs/ui-run3.log)。
- 截图：[工作中心列表](acceptance/screenshots/02-work-list.png)、[项目详情](acceptance/screenshots/04-work-project-detail.png)、[知识库编辑/预览](acceptance/screenshots/08-knowledge-editor-preview.png)、[博客编辑器](acceptance/screenshots/10-blog-editor-from-note.png)、[公开站文章页](acceptance/screenshots/14-public-post.png)、[公开站首页](acceptance/screenshots/15-public-index.png)。

### 4.3 工程门禁

| 检查 | 结果 | 证据 |
|---|---|---|
| `ruff check` / `ruff format --check` | 通过（62 files formatted） | `acceptance/logs/gates-backend.log` |
| `mypy app` | 通过（42 个源文件） | 同上 |
| `pytest -q` | 83 passed（另见 D-01 偶发） | 同上 |
| P1 专项 pytest | 23 passed | 同上 |
| `pnpm lint` / `typecheck` | 通过 | `acceptance/logs/gates-frontend.log` |
| `pnpm test` | 14 passed | 同上 |
| `pnpm build` | 通过，20 条路由（含 icon） | 验收执行记录 |
| OpenAPI | 46 paths / 70 schemas，与 `docs/openapi-v1.json` 路径完全一致 | `http-results.json` |
| 工作中心路由 | 11 条，全部 CRUD，无 `run/scan/execute/exec/invoke` | 同上 |

### 4.4 迁移

- sqlite：`upgrade head` 后 26 张表，head=`0005_blog`。
- `downgrade 0002_library`：10 张 P2 表全部移除（剩 16 张含 `alembic_version`），再 `upgrade head` 恢复。
- PostgreSQL DDL：26 个 `CREATE TABLE`，含 `ck_work_links_owner`、`uq_work_links_item`、`uq_work_links_project`。
- 证据：[`acceptance/logs/migration-check.log`](acceptance/logs/migration-check.log)。

---

## 五、逐项验收结果

### 5.1 工作中心（42/42）

- **CRUD**：项目/任务/日志/引用创建、详情、局部更新、列表检索、删除全部符合契约。
- **状态机**：
  - 项目 `active→archived` 写 `archived_at`；`archived→completed` 返回 `409 invalid_status_transition`；`archived→active` 清空 `archived_at`；`active→completed` 写 `completed_at`，`completed→active` 清空。
  - 任务 `todo→done` 写 `closed_at`；`done→todo` 返回 409；`done→doing` 重开清空 `closed_at`；`blocked→done` 返回 409。
- **逾期（Asia/Shanghai）**：`due_on < 今天` 且未完成 → `overdue=true`；当天到期不算逾期；`GET /work/items?overdue=true` 只返回逾期任务；`due_before` 含端点。
- **进度**：实测 1/3=33、2/3=67、3/3=100，`counts.items_done` 同步；不落库、无漂移。
- **引用约束**：项目级/任务级恰有 `project_id`/`item_id` 其一；`target_title` 快照正确；重复 `409 work_link_exists`；目标不存在 `404 link_target_not_found`；`module=ext` 的任务 `409 work_link_forbidden`；非法 `target_type` 422。
- **软引用**：删除被引用笔记后引用保留、`resolved=false`、快照标题仍可展示。
- **删除保护**：非空项目未带 `force` → `409 project_not_empty`；`force=true` 级联删除任务/引用/日志；删除任务后引用消失、日志保留且 `item_id=null`。
- **日志**：`from/to` 含端点、`item_id` 过滤、跨项目关联任务 400、`log_count` 与列表一致。
- **分页与错误体**：25 条任务分页 20/5 无重叠；`limit=101`/`limit=0`/负 `offset` → 422 `validation_error`；所有错误均为 `{error:{code,message,details}}`。
- **零执行端点**：11 条 `/work` 路径人工与 OpenAPI 双重核对，无执行/扫描端点；`POST /work/projects/{id}/run` 返回 404/405。

### 5.2 知识库（29/29）

- **标题归一化唯一**：`"  HELLO   World  "` 与 `"hello world"` 冲突 → `409 note_title_conflict`；重命名为已存在标题同样 409。
- **双链/反链**：`[[B]]`、`[[B|别名]]`、`[[不存在]]` 保存后出链为 2 条（按 `target_key` 去重，与发布说明一致），`B` 解析成功、别名在 HTML 生效、缺链 `wikilink-missing`；`B` 详情与 `/backlinks` 均含 `A`。
- **重命名断链**：重命名 `B` 后 `A` 的旧链接变未解析（红链），接口 200 不报 500，符合 ADR-P2-3。
- **搜索**：标题/正文/标签大小写不敏感子串命中；`%`、`_` 按字面量转义；`' OR 1=1 --` 与 DROP TABLE 注入式查询均 200、结果不变、表仍存在；分页 5 条 2/2 无重叠。
- **标签**：`scope=note/asset/all` 隔离正确；默认仍是 `asset`（P1 行为）；`PATCH tags` 整体替换；清空后零引用标签不再出现。
- **`asset://` 引用**：保存后 `kb_note_assets` 有记录，`GET /assets/{id}/references` 返回笔记；删除引用后反查消失；显式添加幂等 201/200；引用不存在资料时预览 `resolved=false` 不阻断。
- **预览安全**：`<script>` 转义；`[[...]]` 渲染为 `.wikilink`；`asset://` 带 `data-asset-id`；`javascript:` 链接降级为纯文本、无 href。
- **转博客**：首次 201 `created=true`，重复 200 `created=false` 且 `post_id` 相同；修改笔记不影响已生成草稿（快照）。
- **边界**：正文 >256 KiB、标题 >200、folder >255 → 413；标签 >20 或单个 >32 字符 → 400。

### 5.3 博客（17/17 + 公开站 6/6 + 回滚 6/6 + 禁用 2/2）

- **唯一状态入口**：`PATCH status` → `400 invalid_params`；发布/下线仅走 `/publish`、`/unpublish`。
- **发布**：状态 `published`、`published_at` 首次写入、`public_url` 正确、重复发布 `published_at` 不变；返回渲染计数与双链转纯文本 `warnings`。
- **锁定/保护**：已发布改 slug → `409 blog_slug_locked`；提交相同 slug 视为无变更 200；删除已发布 → `409 blog_post_published`；下线后可删。
- **私有引用拦截（6 类全命中）**：`asset://`、`/api/v1/`、`nobady_session`、站内相对链接、`javascript:`、`mailto:` 图片 → 均 `409 blog_private_reference`，状态保持 draft，不写盘。
- **公开渲染**：`[[...]]` 转纯文本、无 `/knowledge/` 链接、无笔记 UUID；`<script>` 转义；https 链接保留；表格正常渲染。
- **静态输出**：`index.html`、`posts/<slug>.html`、`tags/<标签>.html`、`archive.html`、`about.html`、`feed.xml`、`robots.txt`、`assets/blog.css` 全部生成；中文标签 href URL 编码正确。
- **公开站隔离**：仅 published 可见；下线后文章文件消失、首页/RSS 不再出现；无 `Set-Cookie`；`/api/v1/health` 返回 404；`robots.txt` 为 `Allow: /`。
- **泄露检查**：全目录无 `nobady_session`、`/api/v1/`、`asset://`、`source_note_id`、草稿/私有文章标题、笔记/文章 UUID。
- **路径穿越**：slug `../evil`、`a/b`、`A-B` 均 400；含 `/`、`..` 的标签不生成页面、不越界写盘；无 `.tmp-` 残留。
- **失败补偿**：构建失败 → `500 blog_render_failed`，文章回滚 draft、`published_at` 清空；已成功站点内容与首页哈希保持不变、无半成品目录；恢复权限后 `POST /blog/rebuild` 修复。下线时重建失败 → 500、DB 已下线但旧文件残留（与文档化行为一致），`/blog/rebuild` 可修复。
- **`blog_disabled`**：`NOBADY_BLOG_ENABLED=false` 时 publish/unpublish/rebuild 均 `409 blog_disabled`；草稿 CRUD 仍可用。
- **RSS**：仅含 published，链接为配置的绝对地址。

### 5.4 P1 无回归（23 个 P1 用例 + 9 项 HTTP）

- P1 专项 pytest：`test_auth / test_health / test_tools / test_jobs / test_convert / test_library` **23 passed**。
- HTTP：资料上传（同内容同标题去重 `deduplicated=true`）、检索、默认 asset 标签、预览、下载内容一致、空文件 400；`hash` 任务提交 → worker(local) → succeeded → 产物下载 → 一键归档 → `source_job_id` 回查，全部通过。
- `/tags` 默认 `scope=asset` 行为与 P1 一致。

### 5.5 边界与安全（含 19 项补充）

- 未登录访问 `/work`、`/kb`、`/blog` 全部 401 `unauthorized`；伪造会话 Cookie 同样 401。
- Cookie：HttpOnly、`SameSite=lax`、无 `Domain`；博客子域（8081）无 Cookie。
- 超大输入：笔记/文章正文 >256 KiB、项目/任务说明 >32 KiB、日志 >4000 字、标题 >200、摘要 >500、folder >255 → 413；标签超限 → 400。
- 非法枚举/参数：非法项目类型、任务状态、tags scope、`limit=101`、负 `offset` → 422 `validation_error`。
- SQL 注入式搜索、路径穿越、公开站泄露、控制台错误均已覆盖并通过。

### 5.6 前端验收（22/22）

- 三栏/分栏布局、Ant Design 组件、表格列宽正常；1214×860 视口无文档横向溢出、无竖排换行。
- 交互：新建项目/任务、记日志、笔记 300ms 防抖预览、转博客、发布/下线二次确认、公开站跳转均可用。
- 错误提示：空标题保存显示「标题不能为空」；发布前双链警告可见。
- 控制台错误 0、失败请求 0。

---

## 六、缺陷清单

### D-01（低危 / 测试稳定性）：`test_search_and_pagination` 偶发失败，CI 门禁不可重复

| 项 | 内容 |
|---|---|
| 位置 | `backend/tests/test_kb_notes.py:103` |
| 严重度 | 低（P3，测试稳定性；不阻断功能） |
| 复现 | `cd backend && for i in $(seq 1 10); do uv run pytest -q tests/test_kb_notes.py::test_search_and_pagination; done` |
| 实际 | 10 次中 3 次失败（30%）；首次全量 `pytest -q` 也曾出现 `1 failed, 82 passed`。失败断言：`assert by_title["id"] in first_ids \| second_ids` |
| 预期 | 该用例稳定通过，CI 可重复得到 83 passed |
| 根因 | 用例在同一秒内创建 5 条命中笔记；sqlite `func.now()` 为秒级 `CURRENT_TIMESTAMP`，`updated_at` 大量并列（验收库实测 57 条笔记仅 7 个不同时间值）。排序 `updated_at DESC, id` 在并列时按随机 UUID，`by_title` 可能落到第 5 位，不在前两页 4 条内。PostgreSQL 时间戳为微秒精度，生产环境功能风险低。 |
| 影响 | 发布说明中的「83 passed」不能稳定复现；本地 sqlite 下「最新优先」排序在同秒内不准确；API 排序契约本身已按 `updated_at DESC, id` 实现，未发现功能错误。 |
| 建议 | 二选一：① 测试改为 `limit=100` 或遍历全部分页后再断言，避免依赖同秒排序；② 应用层写入带微秒的时间戳（如列默认/`onupdate=datetime.now(UTC)`），让本地与测试排序更贴近「最新优先」。修复后回归 10 次确认稳定。 |

### 观察项（非缺陷）

- **O-01**：1214 px 视口下工作中心/资料表格按设计横向滚动（`scroll.x`），最右列需横向滚动查看；无竖排换行，HEAD `fcc930b` 的列宽修复有效。
- **O-02**：本地公开站由 `python -m http.server` 提供，无 CSP/HTTPS；`deploy/Caddyfile` 已配置 CSP、nosniff、no-referrer，博客站点块只做 `root + file_server`、无 `reverse_proxy`，需目标机实跑验证。
- **O-03**：公开站无评论、搜索、分页、浏览量，属于 P2 明确范围外。

---

## 七、未覆盖与限制

1. **Docker Compose / Caddy / PostgreSQL 未实跑**：沙箱无 Docker daemon 与 Caddy 二进制。已完成 `docker-compose.yml`、`Caddyfile`、`.env.example`、`backup.sh` 静态审阅与 PostgreSQL DDL 生成，但容器健康检查、Caddy TLS/CSP、`blogdist` 只读卷、独立域名 Cookie 隔离需在目标机首次部署验证。
2. **备份/恢复演练未在本次验收重跑**：P2 发布说明声称已演练；本次重点为三条闭环与安全边界，未复跑 `deploy/backup.sh` / `restore-drill.sh`。
3. **多实例静态构建锁**：实现为进程内 `asyncio.Lock`，仅单 backend 实例；多实例部署需分布式锁或独立构建进程（发布说明已列）。
4. **移动端**：仅验收 1214×860 桌面视口；设计目标 1280 宽，移动端适配不在 P2 范围。
5. **越权模型**：平台为单用户，无 RBAC；已覆盖未登录与伪造会话，未覆盖多用户横向越权（P4）。
6. **D-01 的 sqlite 排序精度**：仅影响本地/测试的同秒排序与测试稳定性；PostgreSQL 生产环境未实跑，理论上微秒精度可避免。

---

## 八、放行建议

1. **功能放行**：P2 三条闭环、状态机、引用软删除、公私边界、静态站原子构建、P1 兼容性均通过独立黑盒验收，无阻断缺陷。
2. **合并前**：修复 D-01（或明确标记为已知测试问题并调整 CI 用例），确保 `pytest -q` 可重复全绿。
3. **上线前（目标机）**：
   - 实跑 Docker Compose，确认 backend/worker/frontend healthy、`blogdist` 卷 backend 可写 / Caddy 只读；
   - 用真实域名验证 Caddy 博客站 CSP、HTTPS、`/api` 404、无 Cookie；
   - PostgreSQL 实库执行迁移并复核部分唯一索引/CHECK；
   - 发布含 `asset://` 的文章确认 409、下线后 404、RSS 同步；
   - 复跑备份恢复演练（覆盖项目/笔记/文章各一条）。
4. **回滚**：按 `docs/release-v0.2.0.md` §6 执行；`alembic downgrade 0002_library` 会删 P2 表，必须先备份。

---

## 附录 A：关键复现命令

```bash
# 后端门禁
cd /home/trae/nobadyproject/backend
uv run ruff check . && uv run ruff format --check .
uv run mypy app
uv run pytest -q

# 本次独立验收（环境变量见 acceptance/scripts/env.sh）
uv run python /tmp/p2accept/accept_http.py
uv run python /tmp/p2accept/accept_extra.py

# 前端门禁
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build

# 前端端到端（需 3000/8000/8081 与 Chrome CDP 9222）
node /tmp/p2accept/cdp-ui.js
```

## 附录 B：交付物

| 文件 | 说明 |
|---|---|
| [`acceptance/logs/http-results.json`](acceptance/logs/http-results.json) | 116 项独立 HTTP 断言明细 |
| [`acceptance/logs/extra-results.json`](acceptance/logs/extra-results.json) | 19 项边界与安全补充断言 |
| [`acceptance/logs/ui-results.json`](acceptance/logs/ui-results.json) | 22 项浏览器验收、控制台错误、失败请求 |
| [`acceptance/logs/gates-backend.log`](acceptance/logs/gates-backend.log) | ruff / format / mypy / pytest |
| [`acceptance/logs/gates-frontend.log`](acceptance/logs/gates-frontend.log) | lint / typecheck / vitest |
| [`acceptance/logs/migration-check.log`](acceptance/logs/migration-check.log) | sqlite 升降级 + PostgreSQL DDL |
| [`acceptance/logs/flaky-repro.log`](acceptance/logs/flaky-repro.log) / [`flaky-failure.log`](acceptance/logs/flaky-failure.log) | D-01 复现与失败堆栈 |
| [`acceptance/logs/config-review.log`](acceptance/logs/config-review.log) | Caddy/Compose/环境变量静态审阅 |
| [`acceptance/screenshots/`](acceptance/screenshots/) | 16 张关键页面截图 |
| [`acceptance/scripts/`](acceptance/scripts/) | 本次独立验收脚本 |

> 验收过程未修改 `/home/trae/nobadyproject` 任何受版本控制的文件，未提交代码；`git status` 保持干净，HEAD 仍为 `fcc930b`。
