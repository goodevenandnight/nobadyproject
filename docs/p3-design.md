# P3 设计：工具箱补强 · 固件提取

- 版本：**v1.0（P3 设计冻结）**
- 基线：`feature/p2-core @ 4be12e1`（v0.2.0）；本文档所在分支 `feature/p3-toolbox`
- 上游依据：[架构基线 v1.0](architecture-v1.0.md)（§2.3 固件提取、D5 执行隔离）、[接口契约 v1 §6](api-contract-v1.md)、[开发规范](conventions.md)
- 状态：设计与实现同分支；不新增 API 端点、不修改核心执行器

> 一句话范围：**上传一个固件/镜像，识别它的格式与分区，按预算递归解包，产出结构化报告、文件树摘要和一个可下载的提取包。** 不提供漏洞扫描、利用或破解能力。

---

## 1. 范围与目标

### 1.1 用户可感知的闭环

上传固件 → 在工具箱运行页选择 `firmware-extract` → 任务详情实时看日志 → 看到格式/分区/文件树报告 → 下载 `extracted.zip` → 产物归档到资料库或挂到工作项。

### 1.2 本期必做

| 能力 | 做法 |
|---|---|
| 格式识别 | 按 magic 识别压缩流、归档、文件系统、分区表、设备树、常见固件容器 |
| 分区识别 | 解析 GPT/MBR，报告偏移/大小/类型，可选把分区镜像本身打包 |
| 递归解包 | gzip/bzip2/xz/lzma/zstd/lz4、tar/zip/cpio、SquashFS/ext/CramFS/JFFS2/UBI/UBIFS、DTB、7z |
| 结构与报告 | `report.json`（schema_version=1）+ `summary.txt` |
| 结果包 | `extracted.zip`，受包体积上限约束；大目录不逐文件入库 |
| 前端 | 现有工具箱运行页上传/参数/提交；任务详情页新增报告卡片（概览/文件树/分区/警告/原始 JSON） |
| 安全 | 输入上限、深度/文件数/字节预算、路径穿越与符号链接防护、只读根、非 root、无网络、超时 |

### 1.3 明确不做

- 漏洞扫描、SBOM、模糊测试、漏洞利用生成（属 P5+ 扩展中心）。
- 固件签名校验绕过、加密固件破解、厂商私有格式逆向。
- 解包结果逐文件写入对象存储；不提供在线文件编辑器。
- 多输入/引用历史产物作为输入（P4 契约预留，本期未实现）。
- 出网提取、云端样本上传、自动下载固件。

---

## 2. 架构定位与工具选型

### 2.1 复用既有机制

```text
ext/firmware-extract/tool.yaml  ──manifest──>  平台工具注册表
        │
        ├─ entrypoint（容器）: python3 /usr/local/bin/firmware-extract --input /work/in/src …
        └─ dev.entrypoint（local）: python3 runners/firmware/extract.py --input {{input_path}} …

worker → 一次性容器（只读根/非 root/无网/限额/超时）→ /work/out
        └─ report.json / summary.txt / extracted.zip → 平台校验体积/数量 → 对象存储
```

- **不改核心执行器**：沿用 `backend/app/services/executor.py` 与 `jobs.py` 的容器参数、超时、取消、产物收集逻辑。
- **manifest 契约不变**：`schema_version=1`；只使用现有字段（`inputs`、`params`、`outputs`、`resources`、`network`、`dev`）。
- **产物数量少**：只产出 3 个文件，避免大目录把 `NOBADY_MAX_ARTIFACT_COUNT` 打满；解包内容进入 zip。

### 2.2 工具选型

| 格式 | 提取后端 | 镜像内是否默认提供 |
|---|---|---|
| gzip/bzip2/xz/lzma/zstd/lz4 | Python 标准库 / `zstd`、`lz4` CLI | 是 |
| tar/zip/cpio(newc/crc) | Python 标准库 + 自写 CPIO 解析（含预算） | 是 |
| SquashFS | `unsquashfs` | 是（`squashfs-tools`） |
| ext2/3/4 | `debugfs`（仅 ≤32 MiB 镜像，避免磁盘放大） | 是（`e2fsprogs`） |
| DTB | `dtc -I dtb -O dts` | 是（`device-tree-compiler`） |
| CramFS / JFFS2 / UBI / UBIFS | `cramfsck` / `jefferson` / `ubireader_extract_files` | 否，缺失时识别 + `skipped` |
| 7z/RAR | `7z` | 否，缺失时识别 + `skipped` |

**ADR-P3-1：本期以“内置解包器 + 少量稳定原生工具”为主，不把 unblob/binwalk 作为强制依赖。**

- 理由：架构把 unblob 列为首选，但当前开发/测试环境无 Docker daemon，无法验证第三方 CLI 的镜像构建与输出布局；把核心链路押在未验证的镜像上会违反“每阶段交付可验证闭环”的原则。
- 代价：对冷门/厂商私有格式覆盖不如 unblob；通过报告 `warnings` 明确“未识别/后端缺失”，不做“已解包”的错误承诺。
- 后续：P4/P5 可在同一 manifest 下增加 `unblob` 后端或独立 runner 镜像，不影响平台契约与前端。

---

## 3. 产物组织

一次成功任务固定三个 artifact：

```text
/work/out/
├─ report.json       # 结构化报告（schema_version=1）
├─ summary.txt       # 人可读摘要（文件树 + 警告，最多 4000 行）
└─ extracted.zip     # 提取结果包（受 package_bytes 约束，固定时间戳便于复现）
```

解包目录使用 `<容器路径>.d/` 命名，避免与容器文件本身冲突：

```text
firmware.bin                # 根输入（只出现在报告 tree，不重复打包）
firmware.bin.d/
├─ initramfs.cpio           # 解压出的中间容器（可下载）
├─ initramfs.cpio.d/
│  └─ rootfs/etc/passwd
└─ partition1.img           # include_partitions=true 时
```

- **不逐文件入库**：平台只收集 3 个文件；zip 内文件数量/体积由预算控制。
- **打包优先级**：叶子文件优先，其次中间容器；放不下的文件写入 `report.omitted`，不失败。
- **确定性**：zip 使用固定 `date_time=(1980,1,1,0,0,0)`，便于对比两次运行。

---

## 4. 报告契约

`report.json` 顶层字段（完整示例见 [接口契约 §6.3](api-contract-v1.md#63-reportjsonschema_version--1)）：

| 字段 | 说明 |
|---|---|
| `schema_version` | 固定 `1`，不兼容变更时递增 |
| `status` | `succeeded` / `partial` |
| `input` | 文件名、大小、sha256、识别格式与描述 |
| `engine` | `builtin` + `external_tools` 可用性快照 |
| `limits` | 本次实际生效的深度/文件数/字节/包体积 |
| `stats` | 节点、文件、目录、分区、解压/打包字节、警告/省略计数 |
| `partitions` | GPT/MBR 分区表：index/scheme/offset/size/type/name/detected_format |
| `tree` | 扁平节点列表（前端按 `parent` 还原层级） |
| `warnings` | `code`/`message`/`path`，最多 200 条 |
| `omitted` | 因包体积上限未打入 zip 的文件 |
| `duration_ms` | runner 内耗时 |

节点 `status`：`extracted`（已展开）、`detected`（识别但未展开）、`skipped`（后端缺失/策略跳过）、`depth_limited`、`budget_exceeded`、`error`。

---

## 5. 安全与资源边界

| 威胁 | 控制 |
|---|---|
| 超大输入 | manifest `max_size=100 MiB`，全局 `NOBADY_MAX_UPLOAD_BYTES` 取小；runner 再次硬校验 128 MiB |
| 解压炸弹 | `max_files`（≤10000）、`max_bytes`（≤512 MiB）、`package_bytes`（≤128 MiB）；逐块计数，触顶停止 |
| 嵌套深度 | `depth`（1–8），达到上限只识别不展开 |
| 路径穿越 | 所有归档成员先规范化；拒绝绝对路径、`..`、盘符、控制字符；落盘前 `resolve()` 校验在 tree 内 |
| 符号链接/硬链接/设备文件 | tar/zip/cpio 一律跳过并记录 `symlink_skipped`/`special_file_skipped` |
| ZIP 加密 | 明确失败（`加密 ZIP 暂不支持`），不尝试破解 |
| 7z 路径/链接 | 先 `7z l -slt` 预检大小与链接属性；任一不安全则跳过整个归档 |
| 进程逃逸 | 沿用 D5：一次性容器、`--read-only`、非 root、`--cap-drop ALL`、`no-new-privileges`、`--network none`、`/tmp` 64 MiB tmpfs、cpus/memory/pids 限额、wall-clock 900s |
| 外部命令 | 固定参数、无 shell、`capture_output`、180s 单命令超时；stdout/stderr 截断进日志 |
| 产物越界 | runner 只写 `/work/out`；平台再按 sha256/体积/数量校验并跳过符号链接 |
| 失败可诊断 | 根归档损坏等返回非零退出码 + 中文 `错误:` 行；部分完成写入 `warnings` |

**已知资源缺口**：外部文件系统工具（`unsquashfs`/`debugfs`）在写出阶段无法预知最终体积，预算只能在扫描/入库阶段生效；生产应限制 `NOBADY_JOB_ROOT` 所在磁盘配额，并保持一次性容器。

---

## 6. 前端

- **运行页**：继续使用 `/toolbox/[tool]`，按 manifest JSON Schema 自动渲染 `depth`/`max_files`/`max_bytes`/`package_bytes`/`include_partitions`；上传与提交逻辑不变。
- **任务详情页**：当 `tool_name=firmware-extract` 且存在 `report.json` 时，新增「固件提取报告」卡片：
  - 概览：文件数、解压总量、分区数、警告数、输入/识别/sha256/预算/引擎；
  - 文件树：Ant Design `Tree`，目录优先、懒加载高度 420；
  - 分区：偏移/大小/类型/识别格式表格；
  - 警告与未打包文件；
  - 原始 JSON；右上角直接下载 `report.json` / `extracted.zip` / `summary.txt`。
- 保持现有 Ant Design + 卡片风格；不引入新 UI 框架，不新增路由。

---

## 7. 测试与验收

### 7.1 测试覆盖

| 层 | 用例 |
|---|---|
| runner 单测 | 格式识别矩阵；gzip→cpio initramfs；tar.gz 嵌套；路径穿越 zip；zip 符号链接；2 MiB zip bomb（1 MiB 预算）；文件数预算；深度上限；损坏 gzip 失败；MBR 分区；`include_partitions`；SquashFS 后端缺失 |
| 后端端到端 | 真实 `POST /jobs` → worker（local 执行器）→ `report.json`/`summary.txt`/`extracted.zip`；下载与 JSON 校验；日志含 `[extract]`；路径穿越报告；损坏输入失败；未知格式 partial；非法参数 400 |
| manifest | `GET /tools` 暴露 `firmware-extract`、默认参数、输入上限、`network=none`、三个输出 |
| 前端 | `lib/firmware.ts` 树重建/排序/摘要；`lint`/`typecheck`/`test`/`build` |
| 安全 | 穿越、符号链接、预算、加密 zip（代码路径）、超时与只读/非 root 由执行器测试覆盖 |

### 7.2 验收标准（DoD）

1. 上传一个合成 initramfs（gzip+cpio）能成功产出文件树、报告与提取包，下载 zip 可看到 `rootfs/etc/passwd`。
2. 预算（深度/文件数/字节/包）至少各有一个负例，报告中能看到 `partial` 与对应 warning。
3. 路径穿越与符号链接不会写出 tree 之外，报告给出 `unsafe_path`/`symlink_skipped`。
4. 根归档损坏时任务 `failed` 且 `error_message` 可读。
5. 产物固定 3 个，不随解包文件数增长。
6. 前端任务详情可见报告卡片与下载按钮，控制台无错误。

### 7.3 验证命令

```bash
cd backend
uv run ruff check . && uv run ruff format --check .
uv run mypy app
uv run pytest -q

cd ../frontend
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

---

## 8. 已知限制

1. JFFS2/UBI/UBIFS/CramFS/7z/RAR 默认镜像未装后端，只识别不展开；报告中 `warnings` 标记 `skipped`。
2. `ext` 只对 ≤32 MiB 镜像走 `debugfs`，更大镜像仅识别，避免磁盘放大。
3. 加密/签名固件、厂商私有容器无法解开；工具预期是“尽力而为”，不做破解承诺。
4. 外部工具的写出体积无法在写出前精确限制；预算在扫描/打包阶段生效。
5. 本分支未实跑 Docker 镜像（沙箱无 daemon）；用 `local` 执行器 + 合成样本验证脚本与契约，镜像构建需在目标机首次执行 `docker compose --profile runners build runner-firmware`。
6. `local` 执行器无容器隔离，只用于可信输入与自动化测试；生产必须 `NOBADY_EXECUTOR=docker`。

---

## 9. 实施清单

- [x] `runners/firmware/extract.py` + `Dockerfile`
- [x] `ext/firmware-extract/tool.yaml`
- [x] `deploy/docker-compose.yml` 增加 `runner-firmware` 构建 profile
- [x] 后端 runner 单测 / 任务端到端 / manifest / 安全用例
- [x] 前端 `lib/firmware.ts`、`components/FirmwareReport.tsx`、任务详情接入、单测
- [x] `docs/p3-design.md`、`docs/api-contract-v1.md §6`、`README.md`
- [x] 质量门禁与真实 HTTP 闭环（记录见 README「实际验证结果（P3）」）
