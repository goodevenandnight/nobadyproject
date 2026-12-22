# D-01 针对性回归报告

- 回归对象：`feature/p2-core @ 91ed0e8`（修复提交 `0a9bafe`，`91ed0e8` 为发布说明补充）
- 回归日期：2026-12-23
- 回归人：测试工程师（独立回归，未修改业务代码、未提交代码）
- 环境：sqlite + local（沿用上一轮独立验收环境），时区 `Asia/Shanghai`

## 1. 修复内容审阅

- `backend/app/models.py`：P2 十张表的 `created_at` / `updated_at` 增加应用层 `default=utcnow`、`onupdate=utcnow`（微秒精度），保留 `server_default=func.now()` 兼容既有库与手写 SQL。
- `backend/tests/test_kb_notes.py`：`test_search_and_pagination` 改为逐页取全量，断言不重不漏且覆盖 `total`，不再依赖同秒记录的页内位置。
- 未改变 API 响应结构、排序契约或迁移；P1 表仍为数据库秒级时间戳（发布说明已明确为遗留说明，不在 D-01 范围）。

## 2. 回归结果

| 检查 | 结果 |
|---|---|
| 单独连续运行 `test_search_and_pagination` | **10/10 通过**（10 次均 passed，0.29–0.38s） |
| 全量 `pytest -q` | **83 passed**（17.20s） |
| 知识库 + P1 定向 pytest（kb_notes / kb_links / library / jobs / convert） | **26 passed** |
| 新代码 HTTP 定点回归（KB 搜索/分页/反链/转义 + P1 上传/任务/产物/归档） | **10/10 通过** |
| 新写入笔记时间戳精度 | 含 6 位小数（微秒），修复生效 |
| 搜索分页 | 5 条记录 3 页取全，`total=5`，不重不漏，前两页无重叠 |
| P1 核心闭环 | 资料上传/去重/预览/下载、hash 任务 `succeeded`、产物下载、归档与 `source_job_id` 回查均通过 |

## 3. 结论

- **D-01 已关闭**：修复方式同时解决“sqlite 同秒排序不稳定”和测试依赖页内位置两个问题；连续 10 次与全量 83 passed 均稳定。
- **可正式放行**：D-01 关闭后无新增缺陷；上一轮验收的功能与安全结论继续有效。
- 遗留（非阻塞）：Docker Compose / Caddy / PostgreSQL 未在本沙箱实跑，仍需目标机首跑；既有 sqlite 数据保留秒级历史时间戳，新写入为微秒精度，P1 表时间戳精度见发布说明已知问题 9。

## 4. 证据

- [`d01-10x.log`](acceptance/logs/d01/d01-10x.log)：连续 10 次用例结果
- [`full-pytest.log`](acceptance/logs/d01/full-pytest.log)：全量 83 passed
- [`targeted-pytest.log`](acceptance/logs/d01/targeted-pytest.log)：知识库 + P1 定向 26 passed
- [`spot-run.log`](acceptance/logs/d01/spot-run.log) / [`spot-results.json`](acceptance/logs/d01/spot-results.json)：HTTP 定点回归 10/10
- [`d01-spot.py`](acceptance/scripts/d01-spot.py)：定点回归脚本

> 共享仓库 `/home/trae/nobadyproject` 仍为 `feature/p2-core @ 91ed0e8`，工作区干净，无代码修改与提交。
