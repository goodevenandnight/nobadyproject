# P1 缺陷修复回归复验报告

- **被测仓库**：`nobadyproject`（共享仓库 `/home/trae/nobadyproject`）
- **分支 / 提交**：`feature/p1-mvp` @ **`a50fbab`**（上轮基线 `47d6811`；复验前后 `git status` 均为干净，**未改动业务代码、未提交**）
- **复验日期**：2026-12-22
- **复验类型**：针对上轮 3 个 S2 + 7 个 S3 缺陷的定向回归 + 核心闭环抽查
- **结论先行**：**通过，建议放行**

---

## 1. 结论

| 项 | 结果 |
|---|---|
| D01 上传失败错误在弹窗内可见 | ✅ 通过（错误条在 Modal 内、弹窗保持打开、可关闭后重传成功） |
| D02 资料库 / 任务列表服务端分页（每页 20） | ✅ 通过（API `limit/offset` + 前端受控分页，第 2 页可达） |
| D03 全新克隆 `alembic upgrade head` 自动建库 | ✅ 通过（无 `var/` 目录下自动创建并建 16 张表） |
| S3 七项（登录友好提示 / 控制台 0 错误 / 零计数标签 / 参数默认值 / 归档状态保留 / 统一 413 / manifest accept 校验） | ✅ 7/7 通过 |
| 核心闭环抽查（上传 → 转换 → 下载 → 归档 → 检索） | ✅ 无回归（HTTP + 浏览器双路径实测） |
| 本轮用例总数 | 54 项（HTTP 30 + 浏览器 21 + 全新克隆 3），**全部通过** |

上轮 3 个 S2 全部关闭，7 个 S3 全部关闭；未发现新增缺陷，无阻断级与严重级遗留。

---

## 2. 环境与方法

| 项 | 值 |
|---|---|
| 后端 | FastAPI，`http://127.0.0.1:8000/api/v1`，sqlite `backend/var/nobady.db`，`NOBADY_EXECUTOR=local`，Redis 缺失（降级 0.8s 轮询） |
| 前端 | Next.js dev，`http://localhost:3000`，登录 `/login` |
| 浏览器 | 桌面 Chrome 157（`DISPLAY=:99`）经 DevTools Protocol 驱动真实页面，采集控制台/网络事件 |
| 数据准备 | 资料库 34 条（含 21 条分页用例）、任务 29 个（含 21 个 hash 任务），分页断言按实际 `total` 动态计算 |
| 关键工具 | Python 3.13.5 + httpx（真实 HTTP）；`alembic`；`git archive a50fbab` 导出全新目录做 D03 |

> 说明：首次截图出现弹窗“半透明”，经查是 Chrome 后台标签页动画冻结（`ant-zoom-appear` 停在首帧）导致，`Page.bringToFront` 后动画正常，**非产品缺陷**；已用置前状态重新取证。

---

## 3. D01 上传失败错误在弹窗内可见 —— 通过

| 检查 | 结果 |
|---|---|
| 空文件上传失败 | `POST /assets` 返回 400 `invalid_params`「不能上传空文件」 |
| 错误展示位置 | Modal 内 `.ant-alert-error`，文案「不能上传空文件」，页面级 Alert 为空（不再被遮罩挡住） |
| 弹窗状态 | 保持打开（520×685，opacity=1，遮罩 opacity=1），用户可修改后重试 |
| 重选文件 | 错误自动清除；填写标题后上传成功，弹窗关闭并刷新列表 |

证据：[弹窗内错误](computer:///workspace/nobadyproject-q09oq08k/test-evidence/regression-a50fbab/r04c-upload-modal-error.png)、[上传成功](computer:///workspace/nobadyproject-q09oq08k/test-evidence/regression-a50fbab/r05b-upload-success.png)

---

## 4. D02 服务端分页（每页 20） —— 通过

HTTP 侧（资料库 total=34）：

| 检查 | 结果 |
|---|---|
| `limit=20&offset=0` | 20 条；`offset=20` → 14 条；两页无重叠、`total` 一致 |
| 逐页遍历 | 收集 34 条 = `total`，无遗漏、无重复 |
| 最后一页 | 行数 = `total - last_offset`（14） |
| 越界 offset | 返回 `items=[]`，不报错 |

任务列表（total=29）同样验证：第 1 页 20 条、第 2 页 9 条、无重叠、遍历覆盖 total。

前端侧（真实浏览器）：资料库分页器显示「共 34 条 < 1 [2] >」，第 2 页渲染 14 行；任务列表「共 29 条」第 2 页 9 行；切筛选/搜索自动回到第 1 页。

证据：[资料库第 2 页 + 分页器](computer:///workspace/nobadyproject-q09oq08k/test-evidence/regression-a50fbab/r06b-library-page2-pagination.png)、[任务第 2 页](computer:///workspace/nobadyproject-q09oq08k/test-evidence/regression-a50fbab/r07b-jobs-page2-pagination.png)

---

## 5. D03 全新克隆自动建库 —— 通过

用 `git archive a50fbab` 导出到无 `var/`、无 `.git` 的全新目录后执行 README 原步骤：

```bash
cp .env.example .env && uv sync && uv run alembic upgrade head
```

- 执行前：`backend/var` 不存在（`NO_VAR`）
- 执行后：自动创建 `var/nobady.db`（237,568 B），迁移 `0001_initial → 0002_library` 成功
- 表结构：16 张（15 张业务表 + `alembic_version`），`alembic_version = 0002_library`

---

## 6. S3 七项 —— 7/7 通过

| 编号 | 检查 | 实测结果 |
|---|---|---|
| S3-1 | 后端不可用时登录提示 | 停止 uvicorn（前端代理返回 500 纯文本）后登录，页面显示「服务暂不可用，请稍后重试」，**无 `JSON` / `Unexpected token` 报错** |
| S3-2 | antd / React 19 控制台 0 错误 | 走查登录→工具箱→运行页→任务详情→资料库→详情，控制台 **错误 0 条、警告 0 条**，无 5xx 响应（`@ant-design/v5-patch-for-react-19` 生效） |
| S3-3 | 零计数标签不参与筛选 | 资料打标签「零计数-…」→ `count=1` 可见；清空标签后 `GET /tags` 与前端标签下拉均不再出现 |
| S3-4 | 工具参数默认值回填 | `/toolbox/convert-document` 打开即显示「目标格式 = pdf」，无需手动选择，提交后转换成功 |
| S3-5 | 归档状态刷新保留 | 任务详情归档后显示资料库链接，`Page.reload` 后链接仍在且指向同一条目（后端 `GET /assets?source_job_id=` 支撑，回查 total=1；不存在 id 返回空） |
| S3-6 | 超限统一 413 | 资料库 101MB → **413** `payload_too_large`；任务超工具上限 50MB → **413**；预览 >20MiB → **413**；空文件仍为 400 `invalid_params`（未被误改） |
| S3-7 | manifest `accept` 后端校验 | 转换工具上传 `image/png` → **400** `invalid_params`「文件类型不在工具允许范围内」且 `details.accept` 返回清单；`text/plain; charset=utf-8` 正常受理；hash 工具 `*/*` 接受 png 并成功产出 |

证据：[后端不可用友好提示](computer:///workspace/nobadyproject-q09oq08k/test-evidence/regression-a50fbab/r09-backend-down-login.png)、[默认值 pdf](computer:///workspace/nobadyproject-q09oq08k/test-evidence/regression-a50fbab/r01-tool-default.png)、[归档刷新保留](computer:///workspace/nobadyproject-q09oq08k/test-evidence/regression-a50fbab/r03-job-reload-archived.png)

---

## 7. 核心闭环抽查 —— 无回归

| 步骤 | 实测 |
|---|---|
| 登录 | 200 + HttpOnly Cookie；浏览器正确跳转 `/toolbox` |
| 上传 → 转换 | docx（10,129 B）→ worker 2.9s 完成，产物 `sample.pdf` 26,385 B |
| 下载校验 | 200、`%PDF` 魔数、sha256 与产物声明一致 |
| 归档 | `created=1`，资料 sha256 与产物一致；重复归档 `created=0 / deduplicated=1` |
| 检索 / 预览 | `q=sample`、`tag=回归验证` 均命中；预览 200 `inline` + `%PDF` |
| 浏览器路径 | UI 上传→提交→SSE 成功→UI 归档→刷新状态保留，全链路一致 |
| 质量门禁 | 后端 `uv run pytest -q` → **23 passed in 5.42s**（无回归） |

---

## 8. 遗留项与风险（均非本轮缺陷）

1. **上轮 S4 建议项未纳入本轮范围**（CSRF 显式校验、超时终态 UI 实测、compose 模式备份实跑等），建议按计划在 P2 处理。
2. **备份脚本 compose 模式未实跑**：本轮无 Docker，README 已如实标注；本地 sqlite 模式演练记录见仓库文档。
3. **复验环境无 Redis**：仍为轮询降级，SSE 正常；与上轮一致。
4. **测试数据残留**：本地 dev 库新增 34 条资料 / 29 个任务（含 57MB、21MB 两个超限夹具资料），仅影响本地 sqlite，不影响代码与交付。
5. **MIME 校验基于客户端自报 Content-Type**，属设计边界（服务端仍会做真实格式解析），不作为缺陷。

---

## 9. 放行建议

- 上轮 3 个 S2（D01/D02/D03）与 7 个 S3 全部修复并经独立复验关闭，核心闭环与 23 项后端测试无回归。
- **建议放行 P1 初代版本**；上述第 8 节遗留项作为 P2 待办跟踪即可。
- 本轮未修改业务代码、未提交，仓库仍在 `feature/p1-mvp @ a50fbab` 且工作区干净。

证据与原始结果：`test-evidence/regression-a50fbab/`（截图 + `http_results.json` 30 项 + `browser_results.json` 18 项 + `browser_issues.json` 控制台事件）。
