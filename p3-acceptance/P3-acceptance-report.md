# P3 固件提取工具 · 独立验收报告

- 验收对象：`feature/p3-toolbox @ e71da4b`（基线 `feature/p2-core @ 4be12e1`）
- 验收时间：2026-12-23
- 验收角色：测试工程师（独立复验，不修改业务代码、不提交）
- 验收方式：阅读设计与契约 → runner 独立样本矩阵 → 真实 HTTP（API + worker + sqlite + local 执行器）→ 无头 Chromium 前端 → 基线回归
- 结论：**不放行（Reject）**。核心 gzip/cpio/tar/zip/MBR/GPT 链路与安全负例可用，但存在 1 个高严重度功能缺陷（DTB 解包完全未生效）和 2 个中严重度缺陷（文件树层级、外部后端符号链接静默丢失），需修复并复验后再放行。

## 1. 预览地址（已在云桌面 Chrome 打开两个页签）

- 平台入口：<http://localhost:3000/login>（账号 `admin` / `dev-password`）
- 固件报告示例：<http://localhost:3000/jobs/53a141b3-d845-4c0f-8870-53c82bdc8d54>（gzip+CPIO initramfs，报告卡片 5 个页签、3 个下载按钮）
- 工具箱运行页：<http://localhost:3000/toolbox/firmware-extract>

截图：[任务报告卡片](screenshots/job-report.png) · [云桌面预览](screenshots/desktop-preview.png)

## 2. 环境与边界

| 项 | 实际值 |
|---|---|
| 主机 | Debian GNU/Linux 13（沙箱） |
| 运行时 | Python 3.13.5、uv 0.12.5、Node v22.23.4、pnpm 10.12.4、Google Chrome 157.0.8103.38 |
| 后端 | sqlite + 本地磁盘存储 + `NOBADY_EXECUTOR=local`；Redis 未启动（SSE 自动降级为轮询，工作正常） |
| 数据隔离 | 验收库/存储/job 目录均指向 `/tmp/p3accept/api`，未写入仓库 `backend/var`，未改动任何业务文件 |
| Docker | **不可用（无 daemon）**。`runner-firmware` 镜像未构建、未实跑；容器隔离参数仅做静态审查 |
| 外部工具 | 仅有 `zstd`、`zip`；`unsquashfs`/`debugfs`/`mksquashfs`/`dtc`/`7z`/`cramfsck`/`jefferson`/`ubireader_extract_files`/`lz4`/`cpio` 均缺失，且 apt 源不可达无法安装 |
| 因此 | SquashFS/ext/CramFS/JFFS2/UBI/UBIFS/DTB/7z 的**真实解包**未验证；只验证了识别、`skipped` 语义，以及用桩后端验证 runner 的外部后端代码路径（不冒充真实工具结果） |

预览服务进程：后端 `127.0.0.1:8000`、worker、前端 `127.0.0.1:3000`，验收期间保持运行。

## 3. 通过/失败总览

| 层 | 用例数 | 通过 | 失败 | 说明 |
|---|---:|---:|---:|---|
| runner 独立样本矩阵 | 41 | 33 | 8 | 8 个失败归并为 D1–D5 五个根因 |
| 真实 HTTP API 闭环 | 21 | 20 | 1 | 失败项即 D4（`include_partitions=true` 节点类型） |
| 前端无头 Chromium | 16 | 16 | 0 | 控制台错误 0，失败请求 0 |
| 补充探针（未计入上表） | 9 | 7 | 2 | 空内容 gzip(D6)、参数交叉校验(D7) 失败；其余通过 |
| 后端回归 | 102 | 102 | 0 | 基线 84 + P3 新增 18，全部通过 |
| 前端门禁 | — | 通过 | 0 | lint / typecheck / 16 tests / build 20 路由 |

原始证据：[runner_results.json](evidence/runner_results.json) · [api_results.json](evidence/api_results.json) · [ui_results.json](evidence/ui_results.json)

### 3.1 已验证通过的关键项

**识别与提取**
- `initramfs.cpio.gz`：`input.format=gzip`，树含 `initramfs.cpio.d/rootfs/etc/passwd`，zip 可解出 passwd/busybox/空文件，固定 3 个产物。
- 嵌套 `tar.gz`（tar 内再套 tar.gz）、cpio newc、gzip/bzip2/xz/lzma/zstd（真实 `zstd -d`）均成功。
- MBR/GPT：`index/scheme/offset/size/type/type_code/name/bootable/detected_format` 与样本一致；GPT 分区 `Linux filesystem`、`offset=20480`、`detected_format=squashfs` 正确。
- `include_partitions=false` 不打包分区镜像但展开分区内容；`true` 会打包 `<img>.partN`（存在 D4 类型标注问题）。
- 损坏 gzip/zip/tar/cpio、空文件、129 MiB 超限输入均以非零码失败且中文错误可读；加密 ZIP 明确失败「加密 ZIP 暂不支持」。
- 增量：路径穿越/绝对路径/盘符/反斜杠全部被拒（`unsafe_path`），zip/tar 符号链接与设备/FIFO 被跳过并告警；2 MiB zip 炸弹在 1 MiB 预算下 `partial + budget_exceeded` 且零字节落盘；`max_files=3` 精确产出 3 个文件；`package_bytes=1 MiB` 时 `omitted=1`；`depth=2` 出现 `depth_limited`；未知格式 `partial + unknown_format`；中文路径与文件名无损。

**报告与产物一致性**（41 个样本逐项校验）
- `schema_version=1`、`tool`、`runner_version`、`input.sha256/size/filename` 与上传文件一致；`limits` 与入参一致。
- `stats.nodes/files/directories/partitions/extracted_bytes/warnings/omitted/packaged_files/packaged_bytes` 与 `tree`、`partitions`、zip 条目逐项对账（唯一例外是 D4）。
- 树路径唯一、无 `..`/绝对路径；每个 zip 条目都能在树中找到且大小一致；zip 解压后无越界；`summary.txt` 的节点数与警告数与报告一致（9/9、4/4、4/4）。
- 两次运行 `extracted.zip` 字节级一致（固定 1980-01-01 时间戳生效）。
- API 三个 artifact 下载两次，`sha256` 与 `GET /jobs/{id}` 记录一致，大小一致。
- 多文件任务（1200 文件场景与 `many.zip`）产物仍固定 3 个，未逐文件入库。

**任务闭环与安全**
- `GET /tools` manifest 与契约 §6.1 一致（`network=none`、100 MiB、5 个参数默认值、3 个输出）。
- 事件历史与 SSE 回放均含「开始执行工具」「[extract]」「任务完成」「event: done」。
- 失败任务 `failed/tool_failed` + 中文原因 + 无产物；失败任务归档返回 409 `job_not_archivable`（明确 4xx，无 500）。
- 运行中任务取消成功（`canceled`）；2s 超时探针得到 `timeout` 终态且无产物（临时把测试库 manifest 超时改为 2s 后已恢复 900）。
- 未登录 401、`depth=0` 与未知参数 400 `invalid_params`、>100 MiB 上传 413 `payload_too_large`。

**前端**
- 登录 → 工具箱 → 上传 `initramfs.cpio.gz` → 提交 → 跳转任务详情 → 成功。
- 「固件提取报告」卡片 5 个页签：概览、文件树（9）、分区（0）、警告（0）、原始报告；文件树展开后可见 `rootfs/etc/passwd`、`busybox`。
- 点击 `extracted.zip` 真实下载成功且可解压出 passwd；`report.json`/`summary.txt` 按钮存在。
- 控制台错误 0 条，异常 HTTP 0 条，失败请求 0 条。

**回归与契约口径**
- 在 `4be12e1` 用同一 venv 运行测试：**84 passed**；当前分支：**102 passed**（84 + P3 新增 18），P1/P2 无回归。
- P1 真实闭环复跑：markdown → `convert-document` → `succeeded` → `regression.html`（Pandoc 正常）。
- 后端门禁：`ruff check`、`ruff format --check`、`mypy app`（42 文件）通过；前端 `lint/typecheck/test(16)/build(20 路由)` 通过。
- `git diff 4be12e1..e71da4b` 未修改任何 `backend/app/**`，仅新增 runner/manifest/前端组件/测试/文档；运行时 OpenAPI 路径集合与 `docs/openapi-v1.json` 完全相同（46/46），「无新增/变更接口」口径成立。

## 4. 缺陷清单

### D1【高】DTB 永远不会被解包，且静默成功

- 位置：`runners/firmware/extract.py` 的 `detect_bytes`（`Detection("dtb", …, "firmware")`，`container` 默认 `False`）与 `_analyze` 早退分支；`_handler_for` 中的 `dtb` 分支不可达。
- 复现：上传任意合法 DTB（magic `d0 0d fe ed`）。
- 预期：调用 `dtc -I dtb -O dts`（设计 §1.2/§2.2，镜像已安装 `device-tree-compiler`），产出 `<name>.dts` 并进入树/提取包；`dtc` 缺失时至少 `skipped + warning`。
- 实际：报告 `input.format=dtb`，树只有根节点 `status=detected`，`status=succeeded`、`warnings=[]`，既不产出 `.dts` 也不提示。镜像里装了 `dtc` 却永远用不到。
- 影响：P3 明确承诺的 DTB 能力完全失效，且属于误导性的“成功”。

### D2【中】归档缺少显式目录条目时，报告树 parent 悬空，前端层级丢失

- 位置：`_write_stream` 只 `mkdir` 不建节点；仅 tar/zip/cpio 的显式目录成员会 `_add_node`；前端 `frontend/lib/firmware.ts` 的 `buildFirmwareTree` 在父节点不存在时把节点当作根。
- 复现：构造只含 `a/b/c.txt`（无 `a/`、`a/b/` 条目）的合法 zip，上传。
- 预期：树中补齐 `a`、`a/b` 目录节点（或至少保证 `parent` 可解析），前端层级为 `a > b > c.txt`。
- 实际：树只有 `implicit.zip.d/a/b/c.txt`，`parent=implicit.zip.d/a/b` 不在树中；前端把 `c.txt` 直接显示在根层，`a`、`b` 完全消失；`stats.directories` 也少计。
- 影响：常见“程序生成 / 无目录条目”的 zip、cpio、tar 都会触发；报告契约与 UI 层级不一致。已用真实 API + 浏览器复现（任务 `7c48377c…`，树面板只显示 `implicit.zip.d`、`implicit.zip`、`c.txt`）。

### D3【中】外部后端产出的符号链接被静默丢弃，不记录 `symlink_skipped`

- 位置：`_ingest_directory` 中 `if source.is_symlink() or not source.is_file(): continue` 与 `dirnames` 过滤，均无 warning；`_analyze` 最终把节点标为 `extracted`。
- 复现：用桩 `unsquashfs` 产出 `etc/passwd`、`readme.txt` 与 `link -> /etc/passwd`（真实 `unsquashfs` 输出符号链接的代码路径相同；本环境无 `unsquashfs`，故用桩验证）。
- 预期：跳过并写 `symlink_skipped`（设计 §5 对 tar/zip/cpio 明确要求“跳过并记录”；外部后端跳过同类对象时至少应保持同一口径），报告 `partial`。
- 实际：链接既不进树也不进 zip，`warnings=[]`，`status=succeeded`。
- 影响：真实 rootfs 中 `/bin/sh`、`/lib` 等符号链接非常常见；当前实现会静默丢失链接及其指向信息，且用户无法从报告得知。

### D4【中低】`include_partitions=true` 时分区节点 `kind=file`，与 `stats.partitions`/契约不一致

- 位置：`_extract_partitions` 的 include=true 分支直接 `_analyze(dest, part_path, …)`，`_analyze` 固定 `kind="file"`，没有像 include=false 分支那样回写 `kind="partition"`。
- 复现：上传 `gpt.img`，参数 `{"include_partitions": true}`。
- 预期：`tree` 中存在 `kind=partition` 的 `disk.img.part1`，前端显示「分区」标签，`stats.partitions == kind=partition 节点数`。
- 实际：`stats.partitions=1`，但树中所有节点 `kind` 只有 `file`；报告契约 `kind: file|directory|partition` 与统计口径不一致。API 用例 API-16 失败。

### D5【低】合法重复成员 ZIP 导致整个任务失败

- 位置：`_write_stream` 对已存在路径抛 `FirmwareError`，`_extract_zip` 不按成员降级处理，根节点再次抛出。
- 复现：zip 内写入两条同名 `dup.txt`（ZIP 规范允许，解压通常后者覆盖）。
- 预期：跳过/覆盖重复成员并写 warning，任务保持 `succeeded/partial`。
- 实际：`错误: 归档内路径重复，已跳过: dup.zip.d/dup.txt`，任务 `failed`（exit 3）。

### D6【低】内容为空的合法压缩流被判失败

- 位置：`_extract_stream` 未传 `allow_empty=True`，`_write_stream` 对 0 字节直接抛错。
- 复现：上传 `gzip.compress(b"")`（合法 gzip）。
- 预期：产出 0 字节文件节点（或识别后跳过并 warning），不应失败。
- 实际：`错误: 归档成员为空: empty`，任务 `failed`。tar/zip/cpio 的空成员反而被允许，语义不一致。

### D7【低】`max_bytes < package_bytes` 未在 API 层拦截，任务以 `tool_failed` 收场

- 位置：manifest 两个参数各自有 min/max，无跨字段约束；runner 的 `_validate_limits` 才报错并 exit 3。
- 复现：`params={"max_bytes":1048576,"package_bytes":67108864}`。
- 预期：创建时 400 `invalid_params`（参数不满足约束）。
- 实际：202 创建成功，随后 `failed / tool_failed / 错误: package_bytes 不能大于 max_bytes`，占用一次任务且错误码不精确。

### 观察项（不计为缺陷）

- 分区表声明的 `size` 大于镜像实际长度时，报告把 `size` 截断为“镜像内可用字节”（样本声明 102.4 MB，报告 73.4 MB）；建议在文档说明该口径。
- `package_bytes` 按**未压缩内容**计算，zip 实际体积可能因 DEFLATE 开销略高于上限（约 0.03%），与 manifest 描述“文件内容的总字节上限”一致，但与“包体积”字面含义有差异。
- 外部文件系统工具在写出阶段无法预知体积（设计已列为已知缺口），生产仍需依赖一次性容器 + 磁盘配额。

## 5. 未验证 / 无法验证（如实说明）

1. **Docker 镜像与容器隔离**：沙箱无 Docker daemon，`runner-firmware` 未构建；`--read-only`、非 root、`--network none`、`cap-drop`、cpus/memory/pids 限额只做了 `backend/app/services/executor.py` 静态审查，未实跑。
2. **真实外部后端解包**：`unsquashfs`、`debugfs`、`dtc`、`7z`、`cramfsck`、`jefferson`、`ubireader_extract_files`、`lz4` 缺失且无法安装。SquashFS/ext/CramFS/JFFS2/UBI/UBIFS/7z 只验证了“识别 + 缺失时 skipped/partial”，未验证真实产物；D3 用桩后端验证了代码路径，但不等价于真实工具输出。
3. **真实 900s 超时**：用 2s 缩放探针验证了终态与清理，未等待 900s。
4. **PostgreSQL/MinIO/Caddy/Redis**：按用户要求使用 sqlite + local；这些组件未启动，属部署环境验证范围。
5. **P2 三闭环 UI 全流程**：未逐页回归；以 84 个基线后端用例 + 前端 16 个单测 + 20 路由构建通过作为回归依据，且 P3 未改动 P2 页面（仅任务详情增加一行报告卡片）。

## 6. 放行结论

**不建议放行。** 理由：

1. D1 使设计与 README 承诺的 DTB 解包能力完全失效，且报告谎报成功——属于功能缺失而非体验问题，必须修复或正式从范围/文档中移除。
2. D2 会在常见归档上产出错误的文件树与前端层级，直接影响“报告可信度”这一核心价值。
3. D3 会静默丢弃真实 rootfs 中高频出现的符号链接，与设计对链接“跳过并记录”的可诊断口径不一致。
4. D4–D7 可随同批修复；若产品坚持先发，至少需把 D1 从承诺中移除，并将 D2/D3/D4 写入已知问题并在 UI 上提示“树可能不完整”，但这会削弱 P3 的验收口径。

建议修复顺序：D1 → D2 → D3 → D4 → D6 → D5/D7。修复后至少复跑：41 项 runner 矩阵、21 项 HTTP、16 项 UI，并补一个“真实 `unsquashfs`/`debugfs` + 镜像实跑”的用例后再给放行结论。

## 7. 复现命令摘要

```bash
# 质量门禁
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run pytest -q
cd frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build

# 基线回归（4be12e1）
git archive 4be12e1 | tar -x -C /tmp/p3base
cd /tmp/p3base/backend && /home/trae/nobadyproject/backend/.venv/bin/python -m pytest -q   # 84 passed

# runner 直接复现 D1（DTB）
printf '\xd0\x0d\xfe\xed' > /tmp/board.dtb && truncate -s 4096 /tmp/board.dtb
python3 runners/firmware/extract.py --input /tmp/board.dtb --output /tmp/out-dtb \
  --depth 4 --max-files 2000 --max-bytes 134217728 --package-bytes 67108864
# 实际：status=succeeded，树仅根节点，无 .dts、无 warning

# 复现 D2（隐式父目录）
python3 - <<'PY'
import zipfile
with zipfile.ZipFile('/tmp/implicit.zip','w') as z: z.writestr('a/b/c.txt','hello')
PY
python3 runners/firmware/extract.py --input /tmp/implicit.zip --output /tmp/out-implicit \
  --depth 4 --max-files 2000 --max-bytes 134217728 --package-bytes 67108864
# 报告 tree 中 a/b 缺失；前端文件树把 c.txt 显示在根层

# 复现 D4（API）
curl -b cookies.txt -F 'tool_name=firmware-extract' \
  -F 'params={"include_partitions":true}' -F 'file=@gpt.img;type=application/octet-stream' \
  http://127.0.0.1:8000/api/v1/jobs
# GET /jobs/{id} → stats.partitions=1，但 tree 中无 kind=partition
```

---

附：验收期间仓库 `git status` 保持干净（`feature/p3-toolbox`，`e71da4b`），未提交、未修改业务代码；本报告与证据仅写入预览工作区 `p3-acceptance/`。
