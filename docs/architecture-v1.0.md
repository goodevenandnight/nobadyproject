# nobadyproject 技术可行性评估与架构建议

- 文档版本：**v1.0（决策冻结版）**
- 状态：**已获用户认可并冻结**；第 8 节 5 个问题已全部拍板（团队全权决策）
- 适用范围：从原型到首版上线的技术方案基线；P0 脚手架已按本文落地（见 `README.md`）
- 对应仓库：`goodevenandnight/nobadyproject`（默认分支 main；P0 脚手架在 `feature/p0-scaffold` 分支）

### 变更记录

| 版本 | 变更 |
|---|---|
| v0.1 | 初版评估：6 模块（含「扫描中心」）+ 8 项技术决策 + P0–P5 分期 |
| v0.2 | **去掉「扫描中心」**；新增**「工作中心」**承载工作相关内容；SBOM 扫描、模糊测试等扫描/分析能力**本期不做**，改为后续通过**「扩展中心」**接入。同步更新模块清单、目标架构、数据模型、分期计划、风险登记与待确认问题；模块命名对齐产品原型口径 |
| **v1.0** | **决策冻结**：用户认可 v0.2 并授权团队自行决策，第 8 节 5 个问题全部关闭（结论见 1.1 / 第 8 节）；按 P0 范围落地脚手架（`backend/`、`frontend/`、`deploy/`、`docs/`、`runners/`、`ext/`）；新增 3 条 P0 实施期决策（ADR-P0-1~3，见 8.1），其中「任务队列以 Postgres 行为准 + Redis 仅做事件广播」与「目录结构以 `backend/`+`frontend/` 替代原 `apps/`+`services/`」为对本文的偏差，已说明理由 |

> 口径说明：本文模块命名以产品原型的模块划分为准（工具箱 / 工作中心 / 资料库 / 知识库 / 扩展中心 / 博客）。若原型后续另有定义，以原型为准并在本文同步。

---

## 0. 结论摘要

**整体可行，但必须收敛范围。** 用户描述的各类能力在今天都有成熟的开源实现，真正难的不是"能不能做"，而是三件事：

1. **工具执行的安全隔离**——文件解析器、固件解包器本身就是高危攻击面（ImageMagick / FFmpeg / libarchive / binwalk 均有历史 RCE 或解包逃逸漏洞），一旦把"上传即解析"放到公网就是给自己开洞。
2. **范围爆炸**——模块多、每个都能无限展开，平铺开发会长期停在"每个都半成品"。v0.2 的模块边界调整本身就是收敛范围的动作：**扫描类能力整体后移**，先把"能干活、能存东西、能记录工作"的骨架跑通。
3. **扩展契约要早定、能力要晚做**——扩展中心是本平台的长期价值所在（后续想法都从这里长出来），但它的机制必须早定型，接入的具体能力（SBOM、模糊测试）必须晚实现。

**核心建议（一句话版）**：`模块化单体（Python/FastAPI + Next.js）+ 独立工具执行器（一次性容器）+ Postgres/pgvector + S3 兼容对象存储 + Redis 任务队列`，部署为"公网静态博客"与"私用平台"两个隔离面；先做「文件转换 → 资料归档」这一条垂直切片打通全链路，再依次挂载工作中心、知识库、扩展中心。

| 维度 | 结论 |
|---|---|
| 技术可行性 | 可行，无原理性障碍；风险集中在隔离与资源 |
| 架构形态 | 模块化单体 + 独立 runner，**不上微服务 / 不上 K8s** |
| 首发形态 | 单机 Docker Compose（1 台 VPS 或家用工作站） |
| 模块划分 | 工具箱、工作中心、资料库、知识库、扩展中心、博客 + 平台底座（**无扫描中心**） |
| 最该先做 | 平台底座（鉴权/任务/存储/审计）+ 文件转换 + 资料库 |
| 本期不做 | SBOM 漏洞扫描、模糊测试（作为扩展中心的预留能力，只定契约不实现） |
| 最大风险 | 上传文件解析逃逸；其次是把平台当公网扫描器导致的滥用与法务风险（扩展接入后出现） |

---

## 1. 需求拆解与模块边界

### 1.1 假设（与用户原话冲突时以原话为准，此处先标注）

| 编号 | 假设 | 影响 |
|---|---|---|
| A1 | 单人（或极小团队）自用为主，非多租户 SaaS | 不做租户隔离、计费、复杂 RBAC，直接省掉 30% 复杂度 |
| A2 | 博客对外公开，其余模块默认私有 | 决定"两个部署面 + 域名/凭证隔离"的架构 |
| A3 | 部署在单台云 VPS 或家用工作站/NAS，预算敏感 | 选型优先"组件少、运维轻"，排除 K8s |
| A4 | 使用者具备一定安全背景，但仍不允许把任意解析暴露在公网 | 决定沙箱是 MVP 必备而非"以后再说" |
| A5 | 工具来源以开源 CLI 为主，允许调用系统命令 | 决定采用"容器 + 命令编排"而非全自研解析 |
| A6 | **「工作中心」= 承载"工作"这条线：项目/工作项、执行记录、交付物关联、回顾汇总**，不是"工具执行入口"，也不做多人协作与审批流 | 决定工作中心是"轻量工作项 + 关联"，而非第二个 Jira；需用户确认（见 Q3） |
| A7 | **扫描类能力（SBOM 漏洞扫描、模糊测试）本期不实现**，仅保留扩展契约与可行性结论 | 决定分期计划与风险登记：相关风险改为"提前登记、接入时启用" |
| A8 | 默认不把笔记/资料发送到外部 LLM 或云服务 | 决定 RAG 走本地模型；如允许外发需显式开关 |

### 1.2 模块清单（对齐产品原型口径）

| 模块键 | 原型模块名 | 核心能力 | 可见性 | 优先级 |
|---|---|---|---|---|
| `core` | 平台底座 | 登录鉴权、任务队列、对象存储、审计日志、工具注册表 | 私有 | P0（一切前置） |
| `tool` | **工具箱** | 文件格式转换、编码/哈希/加解密、SSH/SFTP 传输、固件包提取、YARA/strings/entropy 等零散工具 | 私有 | P1 / P3 / P4 |
| `work` | **工作中心**（新增） | 项目与工作项、状态流转、执行记录与工作日志、交付物关联（资料/笔记/任务产物）、周期回顾 | 私有 | P2 |
| `lib` | 资料库 | 文件/链接收藏、标签与集合、去重、预览、全文检索 | 私有 | P1 |
| `kb` | 知识库 | Markdown 笔记、双向链接、全文检索、（后期）RAG 问答 | 私有 | P2（RAG 延后） |
| `ext` | **扩展中心** | 声明式工具适配器注册、开放 API/Token、Webhook、定时任务；**承载后续所有扫描/分析能力的接入** | 私有 | P4（机制）/ P5（接入能力） |
| `blog` | 博客 | 文章发布、归档/标签、RSS、SEO | **公网** | P2 |
| ~~`scan`~~ | ~~扫描中心~~ | **已移除**：SBOM 漏洞扫描、模糊测试等能力改为扩展中心的预留适配器，本期不实现 | — | 不做 |

**与 v0.1 的映射**：v0.1 的「M5 安全分析 / 扫描中心」被删除，其技术评估结论保留在第 2.8 节（作为扩展中心的预留能力分析）；v0.1 的「M6 扩展对接」升级为「扩展中心」并提前到 P4 落地机制；新增「工作中心」。

> 设计要点：**工具箱与扩展中心共用同一套"任务 + 执行器 + 产物"底座**。工具箱是"平台自带、开箱可用"的适配器集合；扩展中心是"可注册、可增长"的同一套机制的对外形态。二者在架构上不是两套东西——这是本方案能收敛复杂度的关键。
>
> 边界铁律：**扫描类功能一律不进工作中心**。工作中心记录"我在做什么、产出了什么"，扩展中心负责"用什么能力产出"。避免工作中心再次长成第二个扫描中心。

---

## 2. 模块技术可行性逐项评估

难度口径：集成难度（接起来要多少工作量与踩坑量），不含 UI 打磨。

### 2.1 工具箱 — 文件格式转换

**推荐路线**：不做自研解析，统一封装成熟 CLI，配一张"输入 MIME × 输出格式 → 具体命令"的注册表。

| 场景 | 方案 | 备注 |
|---|---|---|
| 文档互转 | LibreOffice headless（`soffice --convert-to`）、Pandoc | Pandoc 管 md/docx/html/epub/tex，LibreOffice 管 doc/xls/ppt/pdf |
| 图片 | ImageMagick 7 / `vips`（libvips 更快更省内存） | 建议优先 libvips，ImageMagick 仅做兜底 |
| 音视频 | FFmpeg | 必须限制时长/分辨率/输出大小 |
| 压缩包 | 7-Zip（p7zip）、libarchive、`unzip`、`zstd` | 统一走封装层，防 zip bomb |
| PDF | qpdf、MuPDF（`mutool`）、poppler-utils | PDF→图片、拆分/合并/加密 |
| 电子书 | Calibre（`ebook-convert`） | 镜像较大，单独 runner 镜像 |

- **集成难度**：低。核心工作量在"格式矩阵 + 参数校验 + 超时/体积限制 + 产物命名"，不在转换本身。
- **主要风险**：
  1. 解析器本身漏洞多（图片/视频/PDF 解码是经典 RCE 面）→ **必须沙箱执行**（见 D5）。
  2. 资源放大：高压缩比输入、超长视频、超大画布 → 需 cgroup 限额 + 硬超时 + 输出尺寸上限。
  3. 字体/语言环境导致输出错版（LibreOffice 需预装中文字体）→ 镜像内固化字体包。

### 2.2 工具箱 — SSH 连接与文件传输

**推荐路线**：`asyncssh`（异步、纯 Python，便于与 FastAPI 同栈）作为主路径；大批量/断点续传用 `rsync -e ssh` 走系统命令；密钥、known_hosts、跳板机配置统一入 DB 并加密。

| 能力 | 方案 |
|---|---|
| 命令执行/交互 | `asyncssh` 或 `paramiko`；交互式终端需 WebSocket + xterm.js（后期再做） |
| 单文件/目录传输 | SFTP（asyncssh）；大目录用 rsync over ssh（支持断点与增量） |
| 认证 | 仅私钥（ed25519）；私钥用主密钥加密存储（age / libsodium sealed box），禁止明文落库 |
| 主机校验 | 强制 known_hosts（首次需人工确认指纹），防中间人 |
| 跳板/多跳 | ProxyJump 等价实现，配置化 |

- **集成难度**：中。协议不难，**难在凭据生命周期与审计**（谁在什么时间连了哪台机、传了什么文件）。
- **主要风险**：
  1. 平台变成横向移动跳板——若平台被攻破，攻击者拿到全部主机私钥。缓解：私钥加密 + 主密钥不与 DB 同机存放 + 强制审计 + 高危操作二次确认。
  2. 出网需求破坏隔离：runner 默认 `--network none`，SSH 类任务必须走**单独的白名单出网 runner**（见 D5），不能给通用工具开网。
  3. 长连接/大文件传输与 Web 请求生命周期不一致 → 一律走异步任务 + 进度事件。

### 2.3 工具箱 — 固件包提取

**推荐路线**：`unblob` 为主（现代、支持格式多、内置安全限制与"提取预算"），`binwalk v3`（Rust 重写版）作补充，`jefferson`（JFFS2）、`ubireader`（UBI/UBIFS）、`sasquatch`（非标准 squashfs）、`7z`、`dtc`（设备树）作为专项兜底。

| 步骤 | 做法 |
|---|---|
| 识别 | `unblob` 的格式识别 + entropy 分析；输出"文件树 + 每层偏移/格式"报告 |
| 提取 | 递归解包，限制递归深度、总文件数、总解压体积（防解压炸弹） |
| 落盘 | 解包结果作为 artifact 存入对象存储，前端展示树形结构 + 单文件下载 |
| 后续 | 解出的 rootfs 可作为"扩展中心接入扫描能力"之后的输入（本期只做提取与归档，不做扫描） |

- **集成难度**：中。
- **主要风险**：
  1. **路径穿越/符号链接攻击**：归档内的 `../../etc/x`、绝对路径、symlink 指向宿主 → 必须在容器内解包且只读挂载，容器销毁即清理。
  2. 磁盘爆炸：嵌套压缩包可放大到 TB 级 → 硬配额（体积/文件数/inode）+ 超时。
  3. 专有/加密固件无法解开（如带签名校验的厂商镜像）→ 能力预期要写清"尽力而为"，不做破解承诺。
  4. 部分工具（binwalk 旧版）依赖 Python 2 时代生态，镜像需固定版本，避免长期不可维护。

### 2.4 博客

**推荐路线**：**纯静态生成 + 静态托管**，与平台进程完全解耦。

| 选型 | 说明 |
|---|---|
| 生成器 | Astro（推荐，支持 MDX + 可嵌 React 组件 + 默认零 JS）或 Hugo（最快、单二进制） |
| 部署 | 对象存储 + CDN，或 Caddy/Nginx 静态目录；也可直接 GitHub Pages / Cloudflare Pages |
| 内容源 | 仓库内 `content/blog/*.md` + front-matter，走 Git 流程，天然有版本历史 |
| 增强 | 评论用 giscus（GitHub Discussions）或 Waline；RSS 自动生成；图片走对象存储 |

- **集成难度**：低（这是全套需求里最确定的一块）。
- **主要风险**：
  1. **隔离失效**：最忌讳博客与私用平台同进程/同域名/cookie 域重叠 → 必须不同子域 + 不同部署单元（详见 D7）。
  2. 搜索/评论等动态能力引入后端 → 优先用第三方托管方案，避免自建。
  3. 博客内容与知识库笔记的边界若不清晰，会出现"两套 Markdown"的重复维护。

> 决策：**博客内容走 Git（仓库内 Markdown），知识库笔记走 DB**。理由：博客要可回溯、可公开、可静态化；笔记要随时改、要全文/语义检索、不需要发布流程。二者不共用存储，避免互相拖累。

### 2.5 资料库

**推荐路线**：对象存储（S3 兼容，MVP 可先本地卷 + 同一 S3 接口抽象）+ Postgres 元数据 + 内容寻址去重。

| 能力 | 做法 |
|---|---|
| 上传/收藏 | 文件或 URL；URL 抓取走沙箱 runner（防 SSRF，禁内网段） |
| 去重 | 按 `sha256` 内容寻址，重复文件只存一份，多条目引用同一 blob |
| 组织 | 标签（多对多）+ 集合（人工归档）+ 来源/时间/类型筛选 |
| 预览 | 图片/PDF/文本/代码在线预览；Office 预览走工具箱转 PDF；缩略图异步生成 |
| 检索 | 文件名/标签/正文抽取文本（Tika 或自写提取器）+ 全文索引（见 D4） |
| 分享 | 私有默认；可生成带过期时间的签名链接（不暴露存储路径） |

- **集成难度**：中低。
- **主要风险**：
  1. 存储只增不减 → 需要配额看板、冷数据归档策略、定期校验 sha256。
  2. 预览等"顺手功能"会不断侵蚀工期（每种格式一套预览）→ MVP 限定 4 类预览。
  3. 权限模型若一开始做太细（按文件 ACL），后期迁移成本高 → MVP 只做"私有/分享链接"两档。

### 2.6 知识库

**推荐路线**：Markdown 笔记（DB 存储正文 + 版本快照）→ 双向链接 `[[note]]` → 全文检索；**RAG/向量检索作为可插拔增值功能，而非 MVP 必需**。

| 层 | 方案 |
|---|---|
| 编辑 | CodeMirror 6 或 TipTap（所见即所得）；MVP 用 Markdown 源 + 实时预览足够 |
| 组织 | 目录树 + 标签 + 双链（`kb_links` 表，反链查询） |
| 全文检索 | Postgres `tsvector` + 中文分词（`zhparser` / `pg_jieba` 扩展）；量大或质量不足时换 Meilisearch |
| 语义检索/RAG | `pgvector`（HNSW）+ 本地 embedding 模型（`bge-m3` / `bge-small-zh`，CPU 可跑）；切块 + 引用溯源 |
| 导入 | Obsidian vault / Notion 导出 / Markdown 批量导入（映射 front-matter 与双链） |

- **集成难度**：中（编辑器与导入器是隐性成本）。
- **主要风险**：
  1. **RAG 容易做成"看起来很酷但没人用"**：检索质量取决于切块与语料质量，个人语料少时收益低 → 建议先把"全文检索 + 双链"做好，向量检索等确实有问答需求再上。
  2. embedding 模型带来额外内存/运维（尤其 CPU 推理慢）→ 小模型 + 异步批处理，别阻塞请求。
  3. 若调用外部 LLM API，笔记内容会出本机 → 敏感笔记需要"禁止外发"标记（默认不外发，见 A8）。

### 2.7 工作中心（新增模块）

**定位**：平台的"工作主线"。回答三个问题——**我在做什么（项目/工作项）、做到哪了（状态与记录）、产出了什么（交付物）**。它是横向聚合层，本身不生产内容，只做编排与关联。

| 能力 | 做法 | 优先级 |
|---|---|---|
| 项目 / 工作项 | `项目 → 工作项` 两级即可；工作项含标题、描述、状态（`todo/doing/blocked/done`）、优先级、标签、截止日 | P2 必做 |
| 视图 | 列表 + 简易看板（按状态分列）；不做甘特图、不做拖拽排序持久化的复杂交互 | P2 |
| 执行记录 / 工作日志 | 一行一条：做了啥、耗时、关联对象；可自动写入"平台任务完成"事件（工具箱执行完自动落到当天记录） | P2 |
| 交付物关联 | 工作项 ↔ 资料库条目 / 笔记 / 工具箱产物（多对多引用，不复制文件） | P2 |
| 周期回顾 | 按周/月汇总：完成项、产出物数量、耗时分布；纯查询视图，不建额外汇总表 | P2 末 |
| 提醒 / 日历 | 截止日提醒（站内 + 可选 webhook） | P3 可选 |

- **推荐技术路线**：**自研轻量（推荐）**。Postgres 三张表（`work_projects` / `work_items` / `work_logs`）+ 一张关联表（`work_item_links`），状态机在服务层，前端只做列表与看板视图。
- **备选（不推荐首发）**：外挂现成系统（Vikunja / Plane / Gitea Issues / OpenProject）+ SSO 跳转。缺点是**无法与资料库/笔记/工具产物做原生关联**，而这恰恰是本模块的核心价值；且多一个需要运维的组件。
- **集成难度**：低（数据模型简单，无外部依赖）。
- **主要风险**：
  1. **范围膨胀**：一旦开始做工时统计、燃尽图、审批流、多层子任务，就会变成"自己的 Jira" → 明确只做"项目/工作项/记录/关联"四件事。
  2. **边界模糊**：工作项描述 vs 知识库笔记 vs 资料库条目容易互相替代 → 约定：**工作项是"可完成、有状态"的最小单位；笔记是"可复用知识"；资料是"文件与链接"**。三者互相引用，不互相承载。
  3. **与扫描能力混淆**：工作中心最容易被要求"顺手把扫描结果显示在这里" → 只做引用链接（跳转到扩展中心的运行结果），不内嵌扫描逻辑。
  4. 自动化写入（工具任务完成自动记一条日志）若默认开启会产生大量噪声 → 默认关闭，按工具开关控制。

### 2.8 扩展中心（机制先行，扫描能力后置）

扩展中心是"后续所有想法"的接入面。v0.2 明确：**本期只落地机制，不实现扫描类能力**。

#### 2.8.1 机制分层

| 层级 | 形态 | 成本 | 何时做 |
|---|---|---|---|
| L1 内部模块化 | 代码内的 domain module + 明确 service 接口 + 领域事件 | 极低（本就该有） | P0 起 |
| L2 声明式适配器 | 一个 YAML manifest + 一个容器镜像即可注册新工具：`name / image / 输入类型 / JSON Schema 参数 / 输出 artifact 类型 / 资源需求 / 网络策略 / 超时` | 低 | P1 起（工具箱首个工具就用它） |
| L3 开放集成 | REST API + API Token、Webhook（任务完成回调）、定时任务（cron）、事件订阅 | 中 | P4 |
| L4 代码插件 | Python entry-point 插件 / 用户自定义脚本（限沙箱内执行） | 高（版本兼容、安全） | 确有需求再做 |

- **集成难度**：L2 低、L3 中、L4 高。
- **主要风险**：
  1. **过早做通用插件框架**是典型过度设计：接口会在前 5 个工具里被推翻 3 次 → 先用 manifest 扛住，等模式稳定再抽象。
  2. 用户自定义脚本 = 在自己机器上执行任意代码 → 只能跑在一次性容器里，且默认无网、无宿主挂载。
  3. manifest 若无版本与校验（`schema_version`、`min_platform_version`），升级时会集体失效。
  4. **契约定型 vs 能力接入的时序错配**：若等扫描能力接入时才回头改 manifest 结构，会返工大量 UI 与调度代码 → 因此 P4 必须先把"多输入、大产物、长任务、出网策略"这四种形态在契约里留好位置（本期不实现，但字段预留）。

#### 2.8.2 预留能力 A：SBOM 生成与漏洞扫描（本期不实现）

> 结论保留自主 v0.1 的评估；**接入时机 = 扩展中心 L2/L3 稳定后（P5）**。

| 环节 | 工具 | 说明 |
|---|---|---|
| SBOM 生成 | **Syft**（镜像/目录/压缩包 → CycloneDX/SPDX）、**cdxgen**（源码/多语言生态更强） | 输出标准格式，便于长期沉淀 |
| 漏洞匹配 | **Grype**（配 Syft）、**Trivy**（一体化，含配置/IaC 扫描）、**OSV-Scanner**（源码依赖） | 建议 Syft+Grype 为主，Trivy 作镜像/配置补充 |
| 数据源 | NVD、OSV、GHSA、发行版 advisory；EPSS + CISA KEV 做优先级 | 需要定期同步，注意离线/代理场景 |
| 持续管理（可选） | **Dependency-Track**（自带 API + 策略 + 通知） | 若想要"资产台账 + 持续监控"，可直接部署它，平台只做入口，省掉大量自研 |
| 报告治理 | 平台侧做：去重、按严重度/可利用性排序、与上次基线 diff、误报标记 | 平台真正的差异化价值，不是再写一个扫描器 |

- **集成难度**：低（标准 CLI + JSON 输出，天然适合 manifest 化）。
- **主要风险**：结果治理比扫描难（误报淹没）；漏洞库更新需出网；输入形态（镜像/固件 rootfs/源码）适配不当会得出"0 漏洞"的假结论。
- **与工作中心的衔接**：扫描结果以"交付物引用"形式挂到工作项，不在工作中心内嵌报告逻辑。

#### 2.8.3 预留能力 B：模糊测试（本期不实现）

> **全套需求中集成难度最高的一项**；接入时机最晚（P5 之后），且必须先完成资源配额与独立队列。

| 层 | 方案 |
|---|---|
| 引擎 | AFL++（含 QEMU 模式覆盖无源码二进制）、libFuzzer、honggfuzz、Atheris（Python）、Jazzer（Java） |
| 编排参考 | **ClusterFuzzLite**（OSS-Fuzz 的轻量版，支持本地/CI 跑批量 fuzz 并留存语料与崩溃）——优先复用，避免自研调度 |
| 崩溃处理 | 去重（ASAN 栈哈希/覆盖率指纹）、复现、最小化（`afl-tmin`/`creduce`）、**CASR**（自动分类与可利用性分析） |
| 平台职责 | 管理 campaign：目标镜像/命令行、语料集、超时与资源配额、进度与统计、崩溃列表与下载 |

- **集成难度**：**高**。难点不在启动 `afl-fuzz`，而在目标如何构建并插桩、语料如何管理复用、崩溃如何稳定复现去重、长任务如何不把主机拖死。
- **主要风险**：资源黑洞（吃满所有核）；目标构建是真正门槛（**因此限定"用户自备已插桩二进制或现成镜像 + 命令行"，不做自动构建**）；崩溃复现不稳定；法律与伦理边界（只允许自有/授权目标）。

### 2.9 可行性汇总

| 模块 | 推荐主方案 | 集成难度 | 风险等级 | 是否本期 |
|---|---|---|---|---|
| 工具箱 · 文件转换 | LibreOffice/Pandoc/libvips/FFmpeg + 命令注册表 | 低 | 中（解析器 CVE） | 是（P1） |
| 工具箱 · SSH/SFTP | asyncssh + rsync，私钥加密 + 审计 | 中 | 中高（凭据/跳板） | 是（P4） |
| 工具箱 · 固件提取 | unblob + binwalk v3 + 专项工具 | 中 | 中（解包逃逸/磁盘） | 是（P3） |
| 工作中心 | 自研轻量：项目/工作项/记录/关联（PG 三表 + 关联表） | 低 | 中低（范围膨胀） | 是（P2） |
| 资料库 | S3 对象存储 + Postgres 元数据 + sha256 去重 | 中低 | 低中 | 是（P1） |
| 知识库 | Markdown + 双链 + Postgres 全文检索（+后期 pgvector） | 中 | 中（RAG 收益） | 是（P2，RAG 后置） |
| 博客 | Astro 静态生成 + 静态托管 | 低 | 低 | 是（P2） |
| 扩展中心 · 机制 | manifest 适配器 + 开放 API/Token/Webhook | 中 | 低中 | 是（P4） |
| 扩展中心 · SBOM 扫描 | Syft + Grype/Trivy（+可选 Dependency-Track） | 低 | 中（结果治理） | **否（P5+）** |
| 扩展中心 · 模糊测试 | AFL++/libFuzzer + ClusterFuzzLite + CASR | 高 | 高（资源/构建） | **否（P5+）** |

---

## 3. 关键技术决策建议

格式：**决策 / 理由 / 放弃的方案 / 代价**。这些是可以直接写进 ADR 的结论。

### D1 架构形态：模块化单体 + 独立执行器

- **决策**：一个仓库、一个后端应用（模块化单体，模块键 `tool / work / lib / kb / ext`）、两类进程（API/Web 进程 + 任务 worker 进程）、N 个工具 runner 容器镜像。**不拆微服务，不上 K8s。**
- **理由**：
  1. 核心价值恰恰是"跨模块组合"（资料库的文件 → 工具箱转换 → 产物归档 → 挂到工作项；笔记 ↔ 工作项 ↔ 资料互相引用），微服务会把这件事变成分布式事务与网络故障。
  2. 单人维护，组件数直接等于长期运维负担。Postgres + Redis + 对象存储 + app + worker 已经 5 个组件。
  3. 模块边界靠代码纪律（目录 + 只经 service 接口调用 + 禁止跨模块直接读写对方表）而非网络边界，重构成本更低。
  4. 真正需要"物理隔离"的只有工具执行——所以单独抽 runner，这才是必须分离的那一刀。
  5. **去掉扫描中心后，单体边界更清晰**：`work` 是聚合读模型（只引用别人 ID），不持有执行逻辑；未来扩展中心接入的重能力只需要新增 runner，不需要动模块划分。
- **放弃**：微服务、K8s、Serverless。
- **代价**：模块间边界靠约定维持，需要 lint/评审约束；重资源模块只能靠"独立 runner + 独立队列"而非独立服务——但这已足够。

### D2 后端技术栈：Python 3.12 + FastAPI

- **决策**：FastAPI + Pydantic v2 + SQLAlchemy 2.0 + Alembic + arq（Redis 队列）。
- **理由**：目标工具生态（unblob、binwalk、各解析库、后续 Syft/Grype/Atheris 封装）几乎全是 Python/C 生态；FastAPI 的 async 适配"提交长任务 + SSE 推送进度"；Pydantic 天然适配 manifest 的 JSON Schema 校验。
- **放弃**：Go（二进制/SSH 更佳，但工具链要写大量胶水，可作后期数据面补强）、Node/NestJS（离工具生态最远）。
- **代价**：固定依赖与镜像（`uv lock`），CPU 密集任务必须走 worker，绝不阻塞 API 进程。

### D3 前端技术栈：Next.js（TS）+ Ant Design

- **决策**：TypeScript + Next.js（App Router）。平台 UI 走 CSR 为主；博客用 Astro 单独构建（同 monorepo）。
- **理由**：一个语言/一套工具链同时覆盖平台与博客；Ant Design 适合工具平台密集表单/表格/树形文件列表；工作中心的列表/看板也属常规组件。
- **放弃**：纯 Vite SPA（可行，但博客另需生成器）；Vue（同样可行，若更熟 Vue 则整体换 Nuxt3 + Element Plus，架构不变）。
- **代价**：Next.js 版本迭代快，需锁版本；平台 UI 不需要 SSR，别被 SSR 复杂度拖住。

### D4 存储方案：Postgres(+pgvector) + S3 + Redis，检索分三阶段

| 数据类型 | 方案 | 说明 |
|---|---|---|
| 二进制文件/产物 | S3 兼容对象存储（`StorageProvider` 抽象） | MVP 可先本地磁盘实现同一接口；量上来或要异地备份时切 MinIO/Cloudflare R2/云 OSS。**不要**把大文件塞进数据库 |
| 元数据 | PostgreSQL 单库 | 表按**模块语义前缀**命名（`tool_` / `work_` / `lib_` / `kb_` / `ext_`），迁移即隔离 |
| 任务队列/锁/缓存 | Redis | 队列 + 进度广播 + 分布式锁（同一 runner 并发控制） |
| 全文检索 | 阶段一：Postgres `tsvector` + 中文分词扩展；阶段二：Meilisearch | 个人数据量（<10 万文档）PG 够用；中文分词质量不够再换 |
| 向量检索 | `pgvector`（HNSW） | **有必要，但不着急**：它是知识库 RAG 的前置，而非资料库/工作中心的必需；用同一 PG 避免新增组件 |

- **判断依据**："向量检索是否必要"取决于是否要做语义问答。全文检索 + 标签在个人知识库里 80% 场景已够。建议做成**模块开关**（`知识库 → 语义索引` 默认关闭）。
- **放弃**：Elasticsearch/OpenSearch（JVM + 运维重）、独立向量数据库（Milvus/Qdrant，单机是新增负担）、MongoDB（与关系型元数据/事务不匹配）。

### D5 工具执行隔离：一次性容器 + 严格 profile

**决策**：所有工具调用都在**一次性容器**内执行，worker 只负责编排，从不 import 工具代码到自己的进程。**扩展中心接入的任何新能力强制走同一约束，无例外。**

| 约束 | 取值/做法 |
|---|---|
| 生命周期 | 一次任务一个容器，`--rm`，结束即销毁 |
| 网络 | 默认 `--network none`；需出网的任务用**专用 runner 镜像 + 白名单出口**（SSH、URL 抓取、后续漏洞库更新） |
| 文件系统 | 根只读 `--read-only`，`/tmp` 用 tmpfs 限容；仅挂载独立 job 工作目录（`rw`，任务结束删除） |
| 权限 | 非 root 用户（固定 uid）、`--cap-drop ALL`、`--security-opt no-new-privileges`、seccomp 默认 profile |
| 资源 | `--cpus`、`--memory`（含 swap 关闭）、`--pids-limit`、`--ulimit nofile`、wall-clock 超时 |
| 输入输出 | 输入只读挂载；产物写入 job 目录 → worker 校验（体积/数量/路径）→ 存入对象存储 |
| 审计 | 记录镜像 digest、命令行、退出码、资源峰值、产物哈希 |

- **加强项（按需）**：处理不可信恶意样本时用 **gVisor（runsc）** 作 runtime；或对高风险解析启用 `nsjail`/bubblewrap。
- **明确风险点**：worker 若直挂 `docker.sock`，等于把宿主 root 交给它 → 建议 **rootless Podman**，或用"极薄的执行代理"只暴露 `run/wait/logs/stop` 四个动作。
- **镜像策略**：每个工具族一个镜像（`runner-convert`、`runner-firmware`、`runner-net`；扩展接入后再加 `runner-sbom`、`runner-fuzz`），定期重建 + 依赖漏洞扫描（自己也要吃自己的狗粮）。

### D6 扩展机制：manifest 适配器优先（扩展中心的契约核心）

- **决策**：新工具 = `ext/<name>/tool.yaml` + 一个 Dockerfile，**不改平台核心代码**。工具箱自带工具与扩展中心注册工具使用**完全相同的契约**。
- manifest 建议字段（示意，非最终实现）：

```yaml
schema_version: 1
min_platform_version: "0.1"
name: firmware-extract
title: 固件包提取
category: toolbox            # toolbox | extension
image: nobady/runner-firmware:1
network: none                # none | egress-allowlist
resources: { cpu: 2, memory: 4Gi, timeout: 1800 }
inputs:
  - { name: src, type: file, accept: ["application/octet-stream"], max_size: 2Gi }
params:
  type: object
  properties:
    depth: { type: integer, default: 6, maximum: 12 }
    extract_limit: { type: integer, default: 5000 }
outputs:
  - { name: tree, type: artifact, kind: directory }
  - { name: report, type: artifact, kind: json }
entrypoint: ["unblob", "-e", "/work/out", "--depth", "{{params.depth}}", "/work/in/src"]
```

- **理由**：这是"以后能不断加想法"的最低成本形态——平台只认 manifest 契约，UI 表单由 JSON Schema 自动渲染，执行由统一调度器完成。
- **为后续扫描能力预留的契约位**（本期只保留字段，不实现）：
  1. `inputs[].type` 需支持 `artifact`（引用已有产物，如"扫描上次解包的 rootfs"）；
  2. `outputs[].kind` 需支持 `report-structured`（结构化报告 + 严重度字段，供统一渲染）；
  3. `resources.wall_clock` 与 `resources.cpus` 上限要能表达"小时级长任务"，并允许绑定独立队列；
  4. `network` 需支持 `egress-allowlist` 与"更新型任务"（定期拉取漏洞库）标记。
- **放弃**：一开始就做 Python 插件热加载 / 任意脚本上传（接口未定型 + 安全面过大）。
- **代价**：manifest 需要版本化与校验，否则升级会集体失效。

### D7 部署形态与安全边界：两个部署单元

```
公网面（可被全网访问）              私用面（不直接暴露 / 或强鉴权）
─────────────────────            ──────────────────────────────
blog.example.com                 app.example.com 或 tailnet-only
静态文件，只读，无后端             FastAPI + Next.js + worker + runners
无 cookie 依赖、无 DB 连接         Postgres / Redis / 对象存储
CDN 缓存                          Tailscale/WireGuard 内网访问（推荐）
```

- **决策**：
  1. 博客**只做静态**，独立域名/子域，独立部署目录，与平台**不共享进程、不共享 cookie 域、不共享数据库**。
  2. 私用平台默认**不暴露公网**，通过 Tailscale/WireGuard 访问；若必须公网，则：独立子域 + 全站登录 + TOTP + 登录限流 + IP 白名单（可选）+ 关闭注册。
  3. 反向代理 Caddy（自动 TLS + 安全头），不要自己拼 Nginx 配置。
  4. 备份：Postgres 每日 `pg_dump` + 对象存储 `rclone` 异地增量 + 主密钥单独离线备份；**恢复演练**纳入验收。
- **理由**：博客是"被扫描器天天打"的资产，平台是"持有私钥与工作资料"的资产，风险等级不同，物理隔离成本几乎为零。
- **放弃**：博客与平台同域同进程；公网裸奔 + 只靠一个密码。

### D8 质量基线（脚手架最小集）

| 层 | 工具 |
|---|---|
| 后端 | `uv`（依赖与虚拟环境）、`ruff`（lint + format）、`mypy`（类型）、`pytest`（单测）、`alembic`（迁移） |
| 前端 | `pnpm` workspace、ESLint + Prettier、`vitest`、`playwright`（E2E 仅测关键路径） |
| 仓库 | 单仓（monorepo）、约定式提交、`main` 保护 + PR、CI 跑 lint/type/test/build |
| 交付 | `docker compose` 一键起环境、`.env.example` 全量登记配置键、README 写清启动方式 |

> 提醒：仓库当前无任何依赖与构建配置，**MVP 前必须先落地这套基线**。启动命令以实际生成的配置文件为准，文档不预设。

---

## 4. 目标架构

### 4.1 组件图

```mermaid
flowchart TB
  subgraph PublicNet["公网面（静态）"]
    U1["访客"] --> CDN["Caddy / CDN<br/>blog.example.com"]
    CDN --> S1["静态站点产物<br/>Astro 构建 / 对象存储"]
  end

  subgraph PrivateNet["私用面（Tailscale / 强鉴权）"]
    U2["你"] --> PX["Caddy<br/>TLS + 安全头"]
    PX --> WEB["Next.js UI<br/>工具箱/工作中心/资料库/知识库/扩展中心"]
    PX --> API["FastAPI 应用<br/>模块化单体"]
    WEB --> API
    API --> PG[("PostgreSQL<br/>元数据 + pgvector")]
    API --> RD[("Redis<br/>队列 / 进度")]
    API --> OBJ[("对象存储<br/>S3 兼容 / 本地卷")]
    RD --> WK["Worker<br/>任务编排 + 调度"]
    WK -->|"docker/podman run"| R1["runner-convert"]
    WK --> R2["runner-firmware"]
    WK --> R3["runner-net<br/>（白名单出网）"]
    R1 --> JOB["job 工作目录<br/>（临时，任务后清理）"]
    R2 --> JOB
    R3 --> JOB
    WK --> OBJ
    WK --> PG
    WK -.->|"P5 扩展接入后"| RX["runner-ext<br/>SBOM / fuzz（本期不实现）"]
  end

  API -.->|"产物引用"| WORK["工作中心读模型<br/>工作项 ↔ 资料/笔记/产物"]
```

> 读图要点：**工作中心（WORK）不是独立服务**，它是同一后端应用内的聚合模块，通过引用 ID 关联其他模块的数据；**扩展中心（RX）本期不存在**，虚线表示预留位置——这正是"机制先行、能力后置"的落地形态。

### 4.2 组件职责

| 组件 | 职责 | 不该做的事 |
|---|---|---|
| Web（Next.js） | 页面、表单（由 JSON Schema 渲染）、SSE 进度、文件预览、工作项列表/看板 | 直接访问 DB、执行业务逻辑 |
| API（FastAPI） | 鉴权、参数校验、领域逻辑、任务投递、产物签名 URL、跨模块聚合查询 | 执行任何外部命令、解析不可信文件 |
| Worker | 调度、容器生命周期、资源配额、产物校验与入仓、失败重试 | 直接解析用户文件 |
| Runner 镜像 | 纯执行环境：收到输入与参数，输出产物与日志 | 访问 DB/网络（除白名单 runner）、持久化状态 |
| Postgres | 元数据、任务状态、审计、工作中心关联关系 | 存大文件 |
| 对象存储 | blob 与产物（内容寻址） | 存权限逻辑 |
| Redis | 队列、进度广播、并发锁 | 存长期数据 |

**边界铁律**：`API 进程永不 fork 外部命令`；`runner 永不连数据库`；`跨模块只经 service 接口`；`工作中心只引用、不内嵌执行与扫描逻辑`。

### 4.3 一次工具执行的时序

```mermaid
sequenceDiagram
  participant U as 用户
  participant W as Next.js
  participant A as FastAPI
  participant Q as Redis 队列
  participant K as Worker
  participant R as Runner 容器
  participant O as 对象存储
  U->>W: 上传文件 + 选工具 + 填参数
  W->>A: POST /api/v1/jobs（multipart 或已上传 artifact id）
  A->>O: 存储输入（sha256 内容寻址）
  A->>Q: 投递任务
  A-->>W: 202 {job_id}
  W->>A: GET /api/v1/jobs/{id}/events（SSE）
  Q->>K: 取任务
  K->>K: 校验 manifest 参数 / 资源配额 / 并发锁
  K->>R: docker run（只读根、无网、限额、挂 job 目录）
  R-->>K: 输出产物 + 日志 + 退出码
  K->>O: 校验后存产物（体积/数量/路径）
  K->>K: 更新任务状态 + 审计事件
  K-->>A: 状态变更（Redis pub/sub）
  A-->>W: SSE 推送 completed + 产物列表
  W->>U: 展示结果 / 下载 / 归档到资料库 / 挂到工作项
```

### 4.4 数据模型（表清单级，不是最终 DDL）

按模块语义前缀分组；**工作中心只存 ID 引用，不复制内容**。

| 分组 | 表 | 关键字段 | 说明 |
|---|---|---|---|
| core | `users` / `sessions` | id, username, password_hash(argon2), totp_secret | 单用户也保留结构，未来可扩 |
| core | `blobs` | id, sha256(uniq), size, mime, storage_key, ref_count | 内容寻址，去重基础 |
| core | `jobs` | id, tool_name, module(tool/ext), params(jsonb), status, timings, error | 统一任务表，全模块共用 |
| core | `job_inputs` / `job_artifacts` | job_id, blob_id, role | 输入与产物 |
| core | `job_events` | job_id, ts, level, message | 日志（也可只入对象存储） |
| core | `audit_events` | actor, action, target, ip, ts, detail(jsonb) | 不可变审计 |
| core | `api_tokens` | id, name, hash, scopes, last_used_at | 外部对接（扩展中心 L3） |
| core | `settings` | key, value | 平台配置（敏感值加密） |
| ext | `ext_tools` | name, category(toolbox/extension), manifest(jsonb), schema_version, image_digest, enabled | 适配器注册表（**工具箱与扩展共用**） |
| ext | `ext_webhooks` / `ext_schedules` | target_url, events, secret; cron, tool, params | 开放对接（P4） |
| tool | `tool_ssh_hosts` | id, host, port, username, key_blob_id, known_hosts, tags | SSH 目标（私钥加密） |
| lib | `lib_assets` | id, title, kind(file/url), source_url, blob_id, created_at | 资料条目 |
| lib | `lib_asset_meta` | asset_id, key, value | 灵活元数据 |
| lib | `tags` / `lib_asset_tags` / `collections` / `collection_items` | — | 标签与集合 |
| kb | `kb_notes` | id, title, body_md, folder, created_at, updated_at | 知识库笔记 |
| kb | `kb_links` | from_id, to_id | 双链/反链 |
| kb | `kb_chunks` | note_id, chunk_no, content, embedding(vector) | 语义检索（可选开启） |
| **work** | `work_projects` | id, name, goal, status, started_at, archived_at | 项目（轻量，无多层结构） |
| **work** | `work_items` | id, project_id, title, body_md, status(todo/doing/blocked/done), priority, due_at, closed_at | 工作项（可完成、有状态的最小单位） |
| **work** | `work_item_links` | item_id, target_type(asset/note/artifact/job), target_id | **交付物关联：只存引用** |
| **work** | `work_logs` | id, item_id?, date, minutes, summary, source(manual/auto) | 工作记录/日志 |
| 预留 | `ext_scan_reports` / `ext_findings` / `ext_fuzz_campaigns` / `ext_crashes` | — | **扩展接入后启用（P5+），本期不建表** |

> 命名约定改造说明：v0.1 用 `m3_/m5_` 编号前缀，去掉扫描中心后编号失去意义，v0.2 改为**模块语义前缀**（`tool_/work_/lib_/kb_/ext_`），迁移、备份、未来拆分都可按前缀切开。

### 4.5 接口约定（对外契约）

- 版本前缀：`/api/v1`；错误体统一 `{"error": {"code", "message", "details"}}`。
- **异步优先**：任何可能超过 2 秒的操作都返回 `202 Accepted + {job_id}`，前端订阅 `GET /api/v1/jobs/{id}/events`（SSE）；日志增量用 `?cursor=`。
- 任务状态机：`queued → running → succeeded | failed | canceled | timeout`（不允许从终态回退）。
- 产物下载：`GET /api/v1/artifacts/{id}/download` 返回短期签名 URL（不暴露存储路径）。
- 工具列表与参数 schema：`GET /api/v1/tools?category=toolbox|extension` 直接产出 JSON Schema，前端自动渲染表单（新增工具零前端改动）。
- 工作中心：`/api/v1/work/projects`、`/api/v1/work/items`、`/api/v1/work/items/{id}/links`、`/api/v1/work/logs`；**只提供引用型 CRUD，不提供"执行"类端点**。
- 外部对接：`Authorization: Bearer <api_token>` + 作用域（`jobs:write`、`assets:read`、`work:read`…）。
- 幂等：创建类接口支持 `Idempotency-Key` 头（防重复投递）。

### 4.6 目录结构（P0 落地版）

```
nobadyproject/
├─ backend/                 # FastAPI 应用 + worker（同镜像、不同入口）
│  ├─ app/
│  │  ├─ api/               # auth / health / tools / jobs / artifacts 路由
│  │  ├─ services/          # storage / manifest / executor / jobs / audit
│  │  ├─ models.py          # core 表模型（users/sessions/blobs/jobs/...）
│  │  └─ worker.py          # 任务领取与容器编排
│  ├─ alembic/              # 迁移（versions/0001_initial.py）
│  ├─ tests/                # pytest（sqlite + local 执行器）
│  └─ Dockerfile
├─ frontend/                # Next.js：登录 + 主框架 + 工具箱 + 占位页
├─ runners/
│  └─ hash/                 # 示例工具镜像（python:3.12-alpine）
├─ ext/
│  └─ hash/tool.yaml        # 适配器 manifest 示例（L2 契约）
├─ deploy/
│  ├─ docker-compose.yml
│  ├─ Caddyfile
│  └─ .env.example
├─ docs/                    # 架构、接口契约、规范、P1 待办
└─ README.md
```

> 与 v0.2 建议稿的差异见 8.1 ADR-P0-2：暂不引入 `apps/` + `services/` + `packages/` 三层；博客（P2）落地时再按需追加，不在 P0 制造空目录。

---

## 5. 安全边界与威胁模型（摘要）

| 威胁 | 场景 | 缓解 |
|---|---|---|
| 上传文件解析逃逸 | 恶意 PDF/图片/固件触发解析器 RCE | 一次性容器 + 只读根 + 非 root + cap-drop + 限额；高风险启用 gVisor |
| 解包路径穿越 | 归档内绝对路径/`..`/symlink 写入宿主 | 容器内解包、仅挂 job 目录、产物落盘前做路径规范化校验 |
| 解压炸弹 | 嵌套压缩致磁盘/inode 耗尽 | 深度/文件数/总体积硬上限 + tmpfs 配额 + 超时 kill |
| SSH 凭据泄露 | DB 被拖走 → 全部主机沦陷 | 私钥加密（主密钥独立存放）+ 最小化主机范围 + 全量审计 + 高危操作二次确认 |
| 平台沦为跳板/扫描器 | 公网暴露 + 无审计 → 被用来打第三方 | 默认内网访问、只允许自有授权目标、出网白名单、完整审计、不提供匿名端点 |
| 博客连带私用数据 | 同域共享 cookie/进程 | 物理隔离：独立子域 + 静态托管 + 无后端 |
| SSRF（URL 收藏/抓取） | 请求内网元数据服务 | 抓取走独立 runner，禁内网网段与 169.254/元数据地址 |
| 工作资料越权/外泄 | 工作项含敏感项目信息、附件路径被猜解 | 全部私有；附件一律走签名 URL；工作项不生成公开分享链接 |
| 供应链（适配器镜像） | 扩展中心注册的第三方镜像含后门 | 仅允许自建镜像或镜像 digest 固定 + 首次注册需人工确认 + 定期重建与扫描 |
| 数据不可恢复 | 误删/磁盘损坏 | blob 内容寻址 + sha256 校验 + 每日备份 + 定期恢复演练 |

> 与 v0.1 的差异：原"扫描器被滥用""模糊测试拖垮主机"两类威胁在**本期不适用**（无扫描能力），已移至第 7.2 节作为"扩展接入后启用"的前置风险。

---

## 6. 分期实施建议

原则：**每个阶段交付一条"用户可感知的完整链路"**，而不是"每个模块的 20%"。**扫描类能力不在本期任何阶段内**。

### P0 底座（先决条件，后续全部依赖）

范围：monorepo + uv/pnpm 工作区、ruff/mypy/pytest、ESLint/vitest、CI、Docker Compose（app/worker/pg/redis/objstore）、Alembic 迁移、单用户登录 + TOTP、`StorageProvider` 抽象、统一 `jobs` 表与队列、SSE 进度、审计日志、manifest 加载器、健康检查与备份脚本。

**完成定义（DoD）**：能登录；能提交一个"回显任务"并在 UI 看到实时日志与状态流转；容器以受限参数启动；备份脚本可跑通并能恢复。

### P1 第一条垂直切片：文件转换 + 资料归档（验证全部机制）

范围：`runner-convert`（docx/md→pdf、图片转换、压缩包解压）、工具列表与 JSON Schema 表单、任务详情页、产物下载、产物一键归档到资料库、sha256 去重、标签、基础列表/筛选。

**DoD**：上传 docx → 转 PDF → 预览 → 归档 → 打标签 → 可搜索；全程无进程阻塞；恶意大文件被限额拦下。

> 这一阶段把"上传 / 存储 / 队列 / 隔离执行 / 产物 / UI / 审计"八个机制一次性打通。之后所有工具都是"加 manifest，不加架构"，后续扩展接入也复用同一套。

### P2 内容与工作主线：博客 + 知识库 + 工作中心基础

范围：
- `blog`：Astro 静态站（首页/文章/标签/归档/RSS）+ 静态部署 + 域名 TLS；
- `kb`：Markdown 笔记、目录树、双链与反链、全文检索（PG 分词）、Obsidian 导入；
- `work`：项目/工作项 CRUD、状态流转、简易看板、工作日志、"工作项 ↔ 资料/笔记/工具产物"引用关联、周/月回顾视图。

**DoD**：博客通过公网域名访问且与平台无共享进程/cookie；笔记可写可搜可跳转；一个真实工作项能串起"目标 → 记录 → 产物 → 完成"，且从工作项能一跳回到对应资料或产物。

> 口径校验：工作中心在此阶段只做"记录与关联"，**不做任何扫描/分析入口**，避免重新长出扫描中心。

### P3 工具箱补强：固件提取 + 批量能力

范围：`runner-firmware`（unblob/binwalk + 专项工具）、解包结果文件树浏览与单文件下载、批量任务（多文件排队）、资料库预览扩展。

**DoD**：上传一个固件能产出可浏览的文件树与提取报告；解包预算（深度/体积/文件数）生效；产物可直接归档并从工作项引用。

> 原 P3 中的 SBOM/漏洞扫描**移出**：改为扩展中心接入（P5+）。固件提取本身是"工具"，不是"扫描"，保留在本期。

### P4 网络与扩展中心机制：SSH/SFTP + 适配器开放

范围：
- `tool`：SSH 主机与密钥管理（加密 + 审计 + 指纹确认）、SFTP/rsync 传输任务与进度、`runner-net`（白名单出网）；
- `ext`：manifest 动态注册与版本校验（`schema_version` / `min_platform_version`）、适配器启用/停用、API Token + 作用域、Webhook 回调、定时任务（cron）；
- 契约预留：多输入（含 `artifact` 引用）、结构化报告输出、长任务与独立队列、出网策略字段。

**DoD**：能对一台受控主机完成上传/下载并可审计；**新增一个工具只需加 manifest + 镜像，不改代码**；外部可通过 API 触发任务并收到 Webhook；预留字段在契约中已存在且被校验（即使暂无实现）。

### P5 扩展中心接入能力 + 智能化（扫描从这里开始）

范围：SBOM 生成与漏洞匹配适配器（Syft + Grype/Trivy，可选 Dependency-Track）、结构化报告页（按严重度排序/去重/基线 diff/误报标注）、"固件 rootfs → SBOM → 漏洞"链路；模糊测试编排（限"已有插桩二进制或现成镜像 + 命令行"，ClusterFuzzLite + CASR）；知识库语义索引与 RAG（引用溯源、默认不外发）。

**DoD**：对上传镜像/固件产出 CycloneDX SBOM 与漏洞列表，二次扫描能给出 diff；扫描结果以"交付物引用"挂到工作项；fuzz 任务在 CPU 打满时不影响 Web 响应；问答附带来源片段。

### 6.1 原型（P0+P1）建议范围

若"从原型开始推进"，原型 = **P0 + P1**，页面清单：

1. 登录（含 TOTP）
2. 工作台（最近任务、存储用量、快捷工具）
3. 工具箱（工具卡片 → 参数表单 → 提交）
4. 任务中心（列表/详情/实时日志/产物下载/取消）
5. 资料库（上传/列表/详情/标签/搜索/预览）
6. 设置（凭据、API Token 占位、限额）

不在原型内：博客、知识库、工作中心、SSH、扩展中心、任何扫描/模糊测试（按 P2+ 挂载）。

### 6.2 依赖关系（关键先决条件）

```
P0 底座 ──┬─→ P1 转换+资料（依赖：StorageProvider、jobs、manifest、sandbox runner）
          ├─→ P2 博客（依赖：仅 CI 与静态托管，可与 P1 并行）
          ├─→ P2 工作中心（依赖：lib/kb 的引用接口 + jobs 状态事件）
          ├─→ P3 固件提取（依赖：artifact 体系、signed download、预算控制）
          ├─→ P4 SSH（依赖：secrets 加密与审计）／扩展中心（依赖：manifest 版本化、token/webhook）
          └─→ P5 扫描与 fuzz（依赖：P4 扩展契约 + 独立队列与资源配额 + 报告渲染）
```

---

## 7. 风险登记与"明确不做"

### 7.1 本期主要风险

| 风险 | 影响 | 应对 |
|---|---|---|
| 范围爆炸（模块平铺） | 长期无可用产品 | 强制垂直切片；扫描能力整体后移；工具一律 manifest 化 |
| 沙箱逃逸/解析器 CVE | 宿主沦陷、数据泄露 | 一次性容器 + 限额 + 定期重建镜像 + 高风险上 gVisor |
| 工作中心膨胀成项目管理系统 | 工期被吞噬，主线延迟 | 锁定"项目/工作项/记录/关联"四件事；明确不做工时统计报表、甘特、审批、多层子任务 |
| 工作中心 / 资料库 / 知识库边界重叠 | 数据重复、用户不知该往哪存 | 约定"工作项可完成有状态、笔记是可复用知识、资料是文件与链接"，互相引用不互相承载 |
| 扩展契约定型过晚 | 接入扫描时返工 UI 与调度 | P4 必须落地版本化契约，并预留多输入/结构化报告/长任务/出网四个字段位 |
| 单人维护成本 | 停更 | 组件数最小化（PG/Redis/对象存储 + app/worker） |
| 公网暴露 | 被扫描/滥用/法务 | 默认内网、强鉴权、审计、只允许授权目标 |
| 备份未演练 | 数据永久丢失 | 定期恢复演练作为 DoD 项 |

### 7.2 扩展接入后启用的前置风险（本期登记，不实现）

| 风险 | 说明 | 接入前必须满足 |
|---|---|---|
| 扫描器被滥用/法务 | 平台具备扫描能力后可能被用作攻击跳板 | 只允许自有/授权目标、完整审计、出网白名单、不提供匿名端点 |
| 模糊测试资源黑洞 | fuzz 吃满所有核导致平台不可用 | 独立队列 + cgroup 硬限额 + 全局并发上限 + 可外接节点 |
| 漏洞结果噪声 | 误报淹没使用意愿 | 基线 diff + 人工标注（accepted/false positive）+ EPSS/KEV 排序 |
| 漏洞库更新出网 | 需要定期同步 NVD/OSV | 专用更新型 runner + 镜像内预置 DB 兜底 |
| 报告渲染耦合工作中心 | 容易把扫描逻辑塞进工作中心 | 只做引用跳转，不内嵌 |
| 第三方适配器镜像供应链 | 注册的镜像可能含后门 | 仅自建或 digest 固定 + 首次注册人工确认 |

### 7.3 明确不做（避免误期待）

- **扫描中心**（v0.2 已移除）：不设独立扫描模块，扫描/分析能力一律以扩展中心适配器出现
- 本期不做 SBOM 漏洞扫描、模糊测试、自动漏洞利用（exploit）生成
- 工作中心不做多人协作、审批流、工时报表、甘特图、多层子任务
- 多租户 SaaS、计费、复杂 RBAC
- 微服务化、Kubernetes
- 自研 fuzzer / 自研漏洞库
- 自动为任意项目构建 fuzz 目标
- 通用插件热加载与任意脚本执行的默认开放
- 在线多人协作编辑、移动端 App

---

## 8. 关键问题与冻结结论（v1.0 已关闭）

| # | 问题 | 冻结结论 |
|---|---|---|
| Q1 | 私用平台是否必须公网直连 | **否**。默认仅 Tailscale/WireGuard 内网访问；若需公网，走 Caddy 反代 + 全站登录 + 登录限流 + 关闭注册（脚手架已预留 `NOBADY_COOKIE_SECURE` 与 Caddyfile） |
| Q2 | 部署载体与资源 | **单台 Linux 主机 + Docker Compose**，按 8C16G / 500G 起步，无 GPU；工具资源上限由 manifest 的 `resources` 逐工具约束 |
| Q3 | 工作中心范围 | **最小范围**：项目 + 工作项（状态流转）+ 工作日志 + 交付物引用；不做工时报表、甘特图、审批流、多层子任务（P0 仅建导航占位，P2 实现） |
| Q4 | 扩展中心接入层 | **L2（manifest 适配器）+ L3（API Token / Webhook / 定时任务）**；L4 自定义脚本不做。P0 已落地 L2 契约与加载器 |
| Q5 | 技术栈 | **Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic / TypeScript + Next.js（App Router）+ Ant Design**；确认按此冻结 |

> A8 仍然有效：默认不把笔记/资料发送至外部 LLM 或云 API，MVP 不接外部 LLM

### 8.1 P0 实施期决策（ADR-P0）

| 编号 | 决策 | 理由 | 与 v0.2 的关系 |
|---|---|---|---|
| ADR-P0-1 | **任务队列以 Postgres `jobs` 表为唯一事实源**，worker 用 `FOR UPDATE SKIP LOCKED` 轮询领取；Redis 只做进度事件广播（SSE 唤醒），不可用时降级为纯 DB 轮询 | 单机、单 worker 场景下比引入 arq 少一个故障点；任务状态天然可审计、可人工修复；Redis 挂掉不影响任务执行正确性 | 对 D2「arq（Redis 队列）」的**偏差**：arq 推迟到需要多队列/重试策略时再引入，接口层已隔离（见 `backend/app/services/executor.py`） |
| ADR-P0-2 | **目录结构采用 `backend/` + `frontend/` + `runners/` + `ext/` + `deploy/` + `docs/`**，不采用原 `apps/` + `services/` + `packages/` 拆分 | 当前只有 1 个 API 服务与 1 个 Web 应用，`apps/`+`services/` 会产生无收益的层级；博客尚未落地，等 P2 再以 `frontend-blog/` 或 `apps/blog` 追加，届时再评估是否引入 workspace 包 | 对 4.6 的**偏差**，已在 4.6 更新为落地版 |
| ADR-P0-3 | **执行器抽象支持 `docker` 与 `local` 两种模式**，默认 `docker`；`local` 仅供无 Docker 的本机开发与自动化测试使用 | 沙箱/CI 常无 Docker，需要可验证的最小闭环；`local` 明确标注为不可信输入禁用，避免被误用于生产 | 对 D5 的**补充**：生产默认仍是一次性容器 + 严格 profile，`local` 不改变安全边界结论 |

> 遗留到 P1 的决策项：TOTP 二次验证、SSE 的 `cursor` 持久化、对象存储签名 URL 的有效期策略、日志归档到对象存储的粒度。

---

## 9. 附录：选型速查

| 能力 | 首选 | 备选 | 备注 |
|---|---|---|---|
| 后端框架 | FastAPI | Litestar / Django | 生态与异步 |
| 前端 | Next.js + Ant Design | Nuxt3 + Element Plus / Vite SPA | 按团队熟悉度 |
| 博客 | Astro | Hugo | 静态优先 |
| DB | PostgreSQL 16 | — | 加 pgvector、中文分词扩展 |
| 队列 | arq（Redis） | SAQ / Celery / Dramatiq | 轻量优先 |
| 对象存储 | 本地卷→MinIO/R2/S3 | Garage | 保持 S3 接口抽象 |
| 容器执行 | Docker（rootless Podman 更佳） | gVisor（runsc）/ nsjail | 一次性容器 |
| 文档转换 | Pandoc + LibreOffice + libvips + FFmpeg | Calibre | 一工具一镜像 |
| 固件提取 | unblob + binwalk v3 | jefferson/ubireader/sasquatch | 限制预算 |
| **工作中心** | **自研轻量（PG 三表 + 关联表）** | Vikunja / Plane / Gitea Issues | 外挂系统难与产物原生关联 |
| 反代 | Caddy | Nginx | 自动 TLS |
| 编排 | Docker Compose | — | 不上 K8s |
| 检索（全文） | PG tsvector | Meilisearch | 按数据量升级 |
| 向量 | pgvector | Qdrant | 单机不引新组件 |
| SBOM（P5+） | Syft + Grype | Trivy / OSV-Scanner / Dependency-Track | 经扩展中心接入 |
| 模糊测试（P5+） | AFL++ / libFuzzer + ClusterFuzzLite | honggfuzz / Atheris / Jazzer | CASR 做崩溃归类 |

---

### 下一步（不在本文档范围内）

1. 用户就第 8 节 5 个问题给结论（重点 Q3 工作中心范围、Q4 扩展接入层）→ 更新为 v1.0 并冻结决策。
2. 与产品原型口径对齐：以本文模块键（`tool/work/lib/kb/ext/blog`）复核原型的信息架构与页面归属，确保原型中不再存在"扫描中心"入口。
3. 基于 P0+P1 范围产出：目录脚手架、`docker-compose.yml`、`tool.yaml` 样例、初版 DDL、OpenAPI 骨架、原型页面线框。
4. 确定分支/提交规范与 CI 门禁后，进入开发。
