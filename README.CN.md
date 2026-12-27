# SWCLI

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[English](README.md) | [简体中文](README.CN.md) | [主线专项验收](docs/verification/main-acceptance.md) | [协作约定](AGENTS.md) | [当前进度](docs/status.md) | [建模路线](docs/modeling-roadmap.zh-CN.md) | [插入菜单覆盖](docs/insert-menu.zh-CN.md)

SWCLI 是一个独立、跨平台的自动化协议、命令行客户端与智能体运行时，用于控制原生 Windows 或基于 Wine 的主机上的 SOLIDWORKS。

项目围绕稳定的自动化契约设计，而不是依赖原始 GUI 操作。主要面向需要可重复执行模型创建、检查、验证、渲染和导出流程的 AI 智能体、CI 系统及工程师。

> [!IMPORTANT]
> SWCLI 是独立的开源项目，与 Dassault Systèmes 或 SOLIDWORKS 没有关联，也未获得其认可或支持。

## 目标宿主

- 安装了原生 SOLIDWORKS 的 Windows
- 通过 Wine 运行 SOLIDWORKS 的 macOS
- 通过 Wine 运行 SOLIDWORKS 的 Linux
- 默认安装并固定 SWCLI 版本的 DockerSW

当前开发与验收以 **SOLIDWORKS 2025** 为基线。其他主版本暂不开发、不验证，也不宣称支持；以后有明确需求再评估。具体功能仍可能限定服务包、内部修订号或宿主运行时，不能把某个 2025 SP 的通过结果推广为全部版本通过。参见[版本基线](docs/roadmap.md#solidworks-version-baseline)。

## 命名

- 项目：**SWCLI**
- 命令：`swcli`
- Python 包：`swcli`
- 常驻服务：`swclid`，通过 `swcli daemon` 管理
- 协议：**SWCLI Protocol**

## 当前状态

SWCLI 目前处于 pre-alpha 阶段，但已实现带版本的本地协议、常驻 daemon 生命周期、原生 Windows 探测、文档打开/检查/保存/关闭、重建诊断、确定性 BMP 渲染、经过验证的 STEP/GLB/PDF/DWG 导出，以及可复用的原生零件建模闭环。公开的类型化命令只通过 daemon 执行，不提供直接调用 COM 的后备模式。

[v0.6.1](docs/releases/v0.6.1.md) 增加[装配引用诊断](docs/verification/assembly-reference-diagnostics.md)。打开文件时用 `document open --explain-load` 解读原生错误和警告，再用 `document diagnose --assembly-references` 查活动装配的加载范围。另支持[离线更新](docs/cli-update.md#离线更新)、批计划进度和步骤间取消。

[v0.6.0](docs/releases/v0.6.0.md) 支持编辑已有草图和特征、按选区拉伸、在隔离副本上试改。装配实体扫描允许每个源体和组件体各有最多 2048 个面。[21 项验收清单](docs/verification/modeling-progress.md)列出实测输入和限制。后续工作见[建模路线图](docs/modeling-roadmap.zh-CN.md)。

MCP stdio 适配器复用现有 daemon 与操作 Schema。daemon 已通过能力发现发布每个受支持操作实际用于请求校验的 JSON Schema。自 `v0.1.0a4` 起还发布 `operation_result_schemas`，并在 worker 返回结果前校验输出契约。a4 新增未保存零件创建、经过验证的矩形与圆草图、定深拉伸与切除、原生体积/面积观测及新文件名零件另存为。自 `v0.1.0a5` 起支持单圆驱动直径的创建、修改，以及原生保存重开后的尺寸发现。`v0.1.0a6` 新增显式矩形中心固定、驱动宽高创建和修改，以及保存后的宽高对发现；这不代表通用尺寸编辑或草图完全定义。

**v0.1.0a7** 还提供只读 `feature list` 和 `feature inspect`，返回准确的短特征句柄。
成功的拉伸和切除创建也会直接从原生创建返回对象提供 `.feature.feature_id`。
还支持受保护的 `feature set-depth`。正式安装包的 Windows 可见/隐藏模式与 DockerSW Wine
门禁均已通过，包括原生保存重开、原有六项导出和镜像晋升。设计与验证边界见
[特征深度计划](docs/design/feature-depth-editing.md) 和
[运行时验证记录](docs/verification/a7-depth-runtime-2026-10-10.md)。

读取已保存零件的面和边持久引用可用 `entity reference-create` / `entity reference-resolve`。它要求完整拓扑可唯一对应，保留原短 ID 失效规则；不承诺任意修改后继续稳定。见[范围与原生校准边界](docs/design/topology-references.md)。

以下两个编辑操作仅适用于当前会话新建的指定几何。CLI、Python SDK 和 MCP 共用相同的限制，修改后须另行保存。

- [双线草图](docs/design/line-constraints.md)先用 `sketch line-constraints` 创建，再用 `sketch line-length` 添加水平驱动尺寸并改为 11 mm。若 SOLIDWORKS 开启了创建尺寸时的数值输入提示，操作会拒绝执行。保存重开后用 `sketch list` 重新获取草图 ID，再用 `sketch line-length-inspect` 读回。
- [工程图独立右视图](docs/design/drawing-view-public.md)先用 `drawing view position` 取得快照，再选择 `drawing view move` 或 `drawing view scale` 其中一项。比例操作将视图从 2:1 改为 1:1，图纸仍为 2:1。只读重开后可核对视图，不能取得写入票据。

用 `swcli batch-check PLAN.json --json` 或 [Python `check_batch`](docs/design/batch-check.md)
离线检查矩形拉伸或文本属性计划。无需打开文档或取得租约，预检不发送请求。

使用 `swcli batch PLAN.json` 可在同一文档租约下顺序执行多项操作。
客户端先校验完整计划，执行时遇到首个错误即停止，并逐项返回结果。已完成的修改不会自动回滚。
参见[批处理示例与失败恢复说明](src/swcli/skills/swcli/references/usage.md#run-an-ordered-batch)。

## Typed Python SDK

0.2.4 提供 `from swcli.sdk import Client`，从同一协议 Schema 生成当前全部操作的方法和
TypedDict 输入／输出类型。SDK 复用 daemon、TLS 和 session／lease／CAS，不隐式启动、重试或
清理文档。使用方法、错误回执和文件传输见随包 [SDK 指南](src/swcli/skills/swcli/references/sdk.md)。

## AI 的 MCP 接入

使用 Python 3.10+ 安装可选依赖（源码目录执行 `python -m pip install ".[mcp]"`），
让 AI 客户端通过 **stdio** 启动 `swcli mcp serve`。握手和工具发现不会启动 SW；
状态查询和 CAD 调用也不隐式启动。需要时显式调用 `daemon_start`，daemon 与 SW
启动可能需要数分钟。Linux/macOS 通过 `--daemon-utils` 或 `SWCLI_DAEMON_UTILS`
指定宿主 daemon utils，不能把客户端 Python 当作 Windows daemon runtime。远程启动由宿主管理。
已有可见 SW 仍需显式 attach；关闭 MCP 不会关闭 daemon/SW，显式停止保留原有文档保护。

能读取 `structuredContent` 的客户端可以使用 `swcli mcp serve --compact`。成功操作的文本只给摘要，完整回执保留在结构化结果中。仅依赖文本的客户端继续使用默认模式。附件仍按原规则传递。

CLI 和 MCP 仅在确认连接阶段未提交请求时提示可以恢复连接后重试。若已尝试写入、清理失败或结果未知，请先核对模型和输出文件。遇到租约或版本冲突，重新读取文档、租约和更新戳。客户端不会自动重放写操作。

```json
{"mcpServers":{"swcli":{"command":"swcli","args":["mcp","serve"]}}}
```

`status`、`daemon_start`、`daemon_stop`、
`capabilities`、`execute` 复用原有会话、租约、CAS、
操作与错误处理。`batch_check` 直接校验请求中的批处理计划，不连接 daemon，也不执行任何步骤。
详细配置和返回结构见随包 [MCP 指南](src/swcli/skills/swcli/references/mcp.md)。
基础 CLI 仍支持 Python 3.9，MCP 入口没有 HTTP 监听，也不提供任意 COM/Python 执行接口。

自 0.2.2 起，MCP 支持直接返回渲染 PNG 预览、导出文件的原始二进制资源（单文件不超过 8 MiB）。
内容由 daemon 通过现有连接回传，不要求 MCP 客户端能访问宿主输出路径；附件状态及仅返回元数据的方式见 MCP 指南。
更大的文件可使用 0.2.3 的 `swcli transfer upload|download`，或配置工作区后使用 MCP 的
`upload_file` / `download_file`。文件分块传输、校验后原子落盘；连接可配置证书校验的 TLS 和令牌文件认证。
配置方法与客户端／宿主目录区别见 [远程连接和文件指南](src/swcli/skills/swcli/references/remote-files.md)。

## 安装

a11 预发行版新增 A4 工程图创建与标准三视图插入，发布提交已通过 Windows
和 DockerSW 完整门禁；Mac 集成/冒烟通过，并保留软件渲染 CI 的已知限制。
详见 [a11 发行说明](docs/releases/v0.1.0a11.md)。

a10 预发行版新增精确单边恒定半径 `feature fillet`，类型化 Windows/Wine
实机门禁已通过。旧 a9 wheel 不包含该命令，详见
[a10 发行说明](docs/releases/v0.1.0a10.md)。

a9 预发行版还支持 `document create --type assembly` 新建未保存装配体，以及
`assembly add-component PATH --document ID` 插入已经打开并保存的零件。
这是最小原生装配接口，不包括配合或引用文件打包；还支持 `.SLDASM`、`.SLDDRW`
原生另存为。这些能力均已包含在下文的正式版 wheel 中。
详见[装配体契约](docs/design/assembly-creation.md) 和
[a9 发行说明](docs/releases/v0.1.0a9.md)及[运行验证记录](docs/verification/a9-runtime-2026-10-23.md)。

### Windows 平台

要求：

- Python 3.9 或更高版本；
- 已安装原生 SOLIDWORKS，且 COM 注册工作正常；
- pywin32；软件包元数据会在 Windows 上自动安装它。

先在 [GitHub Releases](https://github.com/YJBeetle/SWCLI/releases) 确认 v0.6.1 的 wheel 可用，再用以下命令安装固定版本并核对版本号。

```powershell
python -m pip install --upgrade "swcli @ https://github.com/YJBeetle/SWCLI/releases/download/v0.6.1/swcli-0.6.1-py3-none-any.whl"
swcli version --json
```

新选项和兼容范围见 [v0.6.1 版本说明](docs/releases/v0.6.1.md)，实测组合见[验证范围](docs/verification/modeling-progress.md)。请同步升级 CLI、SDK、MCP 和 daemon。旧客户端可能拒绝包含圆锥面的新回执。

软件包会在 Windows 上自动安装 pywin32；`v0.1.0a1` 说明中的 `[windows]` 后缀已不再需要。

**命令行更新**。从 v0.3.1 开始，标准 pip 安装支持 `swcli update`。更早的版本先用 pip 升级。
`swcli update --check` 查看最新稳定版与当前 Python 路径，`swcli update --yes` 才会安装新版。
可加 `--version X.Y.Z` 指定稳定版，或加 `--json` 输出结构化结果。详见[更新与恢复](docs/cli-update.md)。

升级前先停止旧 daemon，安装后明确启动同版本服务。临时文档、草图、尺寸、特征句柄和 lease
会在重启后失效。跨平台客户端安装命令、确切验证证据及限制见
[a9 发行说明](docs/releases/v0.1.0a9.md)。

安装会在 Python scripts 目录中生成 `swcli.exe`。如果新终端找不到 `swcli`，请把该目录加入用户 `PATH`，然后重新打开终端：

```powershell
$scripts = python -c "import sysconfig; print(sysconfig.get_path('scripts'))"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (($userPath -split ";") -notcontains $scripts) {
    [Environment]::SetEnvironmentVariable("Path", "$userPath;$scripts", "User")
}
```

验证软件包安装和宿主探测：

```powershell
swcli version --json
swcli doctor --json
swcli daemon status --json
```

`daemon status` 可能提示服务尚未运行，这不代表安装失败。执行 `document` 或 `part` 前须显式运行 `swcli daemon start`（默认隐藏）或 `swcli daemon start --visible`。启动命令会等待 SOLIDWORKS 就绪。若 SOLIDWORKS 已经运行，请改用 `swcli daemon start --attach-existing`。

当 scripts 目录尚未加入 `PATH` 时，也可使用等价形式 `python -m swcli`：

```powershell
python -m swcli version --json
```

### DockerSW

DockerSW 镜像会安装并固定经过测试的 SWCLI 版本，请勿在容器内重复安装。可用以下命令验证内置客户端：

```bash
swcli version --json
swcli doctor --json
```

在 DockerSW 中，`swcli` 客户端由 Linux Python 运行，daemon/COM worker 则由 Wine 下的 Windows Python 运行。DockerSW 负责这套分离运行时、Wine 配置、SOLIDWORKS 注册和进程生命周期。

### 精确面/边观测

自 a8 起，只读 `entity list/inspect` 可观测准确的面（默认）或边（`--kind edge`），提供随文档状态失效的短句柄。
边结果区分原始参数与未裁剪的直线/圆几何，不宣称边长、闭合性或编辑权限。
旧 a7 wheel 不包含此能力。正式 Windows 安装包的可见/隐藏双模式和 DockerSW 隐藏 Wine 交付门禁均已通过，覆盖六个导出、建模、尺寸、Toolbox 和镜像晋升，见[正式验证记录](docs/verification/a8-formal-runtime-2026-10-11.md)。
具体限制见[实体观测设计](docs/design/entity-observation.md)。
[a9 发行说明](docs/releases/v0.1.0a9.md) 提供安装命令和验证边界。

### 开发工作区

希望源码修改立即生效的贡献者可以使用 editable 安装：

```powershell
python -m pip install --editable .
```

Editable 安装依赖 checkout 始终处于原路径。对于重启后可能无法挂载共享源码盘的虚拟机或部署环境，请勿采用这种方式。在 macOS 或 Linux 上使用同一条命令时，平台条件会自动跳过 pywin32，只安装可移植客户端和协议工具：

```bash
python3 -m pip install --editable .
```

Wine 宿主通常由 DockerSW 或其他宿主集成项目安装。只安装可移植客户端并不会自动配置 Wine、Windows Python、pywin32、SOLIDWORKS 或 COM 注册。

## 快速开始

安装后，可按以下流程只读处理源文件：

```bash
swcli version --json
swcli protocol show request
swcli doctor --json
swcli daemon start --visible --json
swcli document open model.SLDPRT --read-only --json
swcli document inspect --json
swcli document inspect --detail structure --json
swcli document diagnose --json
swcli document render view.bmp --view isometric \
  --width 1024 --height 768 --json
swcli document export model.step --strict --json
swcli document close --json
```

在另一套流程中创建并验证新零件：

```bash
swcli daemon start --json
swcli part create-box box.SLDPRT \
  --width-mm 100 --height-mm 50 --depth-mm 20 --json
swcli document inspect --detail structure --json
swcli document diagnose --json
swcli document close --json
```

修改类操作（例如 `save` 和 `rebuild`）可通过 `swcli document --help` 查看。

在 Windows 上，`doctor` 会报告 Python 架构、已注册的 SOLIDWORKS 版本和可执行文件、已安装版本、pywin32 可用性、活动 `SldWorks.Application` COM 对象信息以及 `swclid` 健康状态。它不会启动、停止或以其他方式修改 SOLIDWORKS 或 daemon。

## 常驻服务

开发或查看日志时，可在前台运行常驻服务：

```powershell
swcli daemon serve
```

服务默认监听 `127.0.0.1:18495`。Supervisor 接收带版本的本地 JSON 请求，由一个派生的 COM worker 独占 `SldWorks.Application` 实例，并在单个 COM apartment 中串行执行操作。`swcli daemon start` 会在后台启动同一套 `serve` 实现，并且可安全重复调用。`swcli daemon status` 会报告 worker 与宿主状态，包括明确的 `host_connected` 字段；`swcli daemon stop` 请求优雅关闭，即使 SOLIDWORKS 已经退出也会成功。worker 空闲时每秒在所属 COM apartment 内探测一次轻量属性：明确的断连 HRESULT 会立即生效，暂时性的 COM call rejection 会重试，未知异常则必须连续发生 3 次才判定宿主断开。SOLIDWORKS 被外部关闭后，daemon 会清除过期宿主、报告 `HostDisconnected` 并拒绝类型化操作，不会静默启动另一个会话。恢复必须显式执行：

```powershell
swcli daemon restart
```

操作超时后会终止 worker 及 daemon 所有的 SOLIDWORKS 进程树，后续请求可以再启动干净的独占宿主；该超时恢复策略与宿主被外部关闭是两个独立情形。

daemon 默认要求独占 SOLIDWORKS。如果用户已经启动 SOLIDWORKS，`swcli daemon start` 会返回 `ExistingHostRequiresAttach`，不会静默共享该实例。此时可以关闭已有实例，或者明确选择交互式共享会话：

```powershell
swcli daemon start --attach-existing
```

显式附着会保留现有实例的可见性，并报告 `owned_by_daemon: false` 和 `shared_interactive: true`；daemon 停止或超时恢复时都不会关闭或强制终止它。自 a8 起，`daemon stop` 可在用户文档仍打开时正常脱离；独占宿主仍须先关闭文档才能停止。由于 COM 调用超时后共享实例的状态未知，swclid 会以 `SharedHostRecoveryRequired` 拒绝后续类型化操作，直到用户检查 SOLIDWORKS 并重启 daemon。类型化命令不会隐式启动或附着宿主。`--attach-existing` 要求已有活动 COM 宿主；不存在时返回 `ExistingHostNotFound`，绝不会退化为创建 daemon-owned 实例。附着的宿主退出后，应先由用户启动 SOLIDWORKS，再执行 `swcli daemon restart --attach-existing`。

开发版还支持在原生 Windows 的目标桌面会话中按 PID 连接。先用 `swcli daemon status --details --json` 查看可用的进程信息，核对目标后替换示例 PID 和端口。

```powershell
swcli daemon start --endpoint 127.0.0.1:19581 --attach-existing --attach-pid 1234 --json
swcli --endpoint 127.0.0.1:19581 document list --json
```

`daemon serve` 也接受这组附加参数。仅支持本机 `127.0.0.1`，不经宿主启动脚本转发。已有服务必须共享指定实例，否则拒绝复用。切换时为不同实例选不同端口，核对实际 PID 并重新获取文档 ID 和租约。同一实例只使用一个服务，各服务的租约互不协调。按 PID 新启的服务断线后不可从托盘更换目标。检查现场后显式停止服务，重新核对 PID 再启动。`daemon restart` 不接受 PID。

Windows 桌面可双击安装目录 Scripts 下的 `swcli-tray.exe`，服务监听 `127.0.0.1:18495`。当前会话没有 SOLIDWORKS 时启动可见的专属实例。只有一个时先显示 PID，确认后才允许所有客户端共享该实例。多个实例时依次显示 PID，点“否”查看下一个，点“取消”退出。确认期间实例列表变化会中止连接。托盘会显示已连接的 PID。CLI 和 MCP 仍需显式选择附加。

托盘分别显示服务和 SOLIDWORKS 状态。出现“已断开”后，先打开 SOLIDWORKS，再右键选择“重新连接 SOLIDWORKS…”，核对 PID 并确认。重连后重新查询文档 ID。共享操作超时仍须先检查文档并重启服务。

TCP 建连使用独立的 3 秒超时，使 daemon 不存在时能够及时报错，同时不压缩 CAD 操作的执行预算。可用 `--connect-timeout` 覆盖该值；`--request-timeout` 只控制连接建立后的 CAD 操作。

连接、请求和启动超时必须为正数、有限值，且在平台计时器支持范围内。`daemon restart` 会在停止现有服务前检查本地启动条件；参数无效不会关闭正在运行的服务。这是前置检查，不保证随后 COM 启动一定成功。

每个类型化 CLI 请求默认使用随机请求 ID。可能重试状态不确定请求的自动化可以明确提供稳定键：

```bash
swcli --request-id export-build-42 document export output.STEP --strict --json
```

在同一个正在运行的 daemon 内，swclid 会缓存最近完成的响应，包括失败和超时。使用相同 ID 重复完全相同的语义请求时，不会再次进入 SOLIDWORKS，而是返回首次终局结果并报告 `replayed: true`；失败后若要再次执行，必须使用新的 request ID。除非显式传入 `--request-id`，CLI 每次调用都会生成新的 UUID。如果复用该 ID 时改变了操作、参数、session、文档、更新戳或 lease，则返回 `RequestIdConflict`。超时预算不属于请求语义，因此重试时可以调整等待时间。能力发现会报告重放缓存的大小与作用域。该缓存容量有限，且 daemon 重启后会丢失，因此它用于保护紧邻的传输重试，并不承诺跨 daemon 故障的持久化 exactly-once 执行。

所有类型化的 `swcli document`、`swcli sketch`、`swcli feature` 和 `swcli part` 命令都使用该服务。默认端点是 `127.0.0.1:18495`，可通过 `--endpoint HOST:PORT` 或 `SWCLI_ENDPOINT` 选择其他 daemon。无法连接 daemon 时会直接报错，绝不会回退到第二套直接 COM 执行模式。本地和远程端点都不会被隐式启动；本地端点不可用时返回带显式启动提示的 `DaemonUnavailable`。0.2.3 支持同一端点的 TLS 和令牌文件认证，完整配置后可监听远程地址。未配置认证时，`daemon serve` 默认拒绝非回环监听；显式 `--allow-remote` 仍只适用于可信网络边界或已认证隧道，该参数本身不增加认证。`doctor` 始终是只读操作。

可以查询已经运行的 daemon 所声明的版本化能力，而不会隐式启动 SOLIDWORKS：

```bash
swcli capabilities --json
swcli capabilities --operation document.export --json
swcli capabilities --full --json
```

成功时，JSON 输出直接符合公开的 capabilities schema。a9 预发行版默认只返回简短摘要：协议与服务版本、操作名称、按文档类型列出的适配器 `export_formats`、重放策略和宿主／恢复状态。`--operation NAME` 只返回指定操作的请求／结果 Schema 与上下文；`--full` 返回完整目录。这些开关需要匹配的 a9 客户端和 daemon，已发布 a8 wheel 尚不包含。`daemon status` 仅返回运行状态，不再携带操作目录。导出扩展名表示适配器支持范围，不证明宿主已安装相应原生转换器。服务端使用同一份操作目录校验请求。daemon 未运行或版本过旧时会明确报错，不会自动启动或静默接受不兼容结构。

`v0.1.0a4` 在操作目录中统一声明 handler、文档选择、lease 守卫、临时前台激活和输出契约。结果 Schema 描述协议响应中的 `result`；类型化 CLI JSON 将它展开，并可能添加 `request_id` 和 `replayed`。适配器输出违反契约时返回 `OperationResultInvalid`；此时 CAD 操作可能已经改变了状态，发起新请求重试前应先检查文档。

## 文档操作

已保存、未修改且以只读方式打开的前台工程图可用 `drawing sheet list` 和
`drawing sheet current` 查询页序与当前页。两者都要求显式文档 ID 和更新戳。
`drawing sheet activate` 还需同会话写租约和当前页的准确名称，切换只影响会话，
不调用保存或重建。参见[工程图页操作示例](src/swcli/skills/swcli/references/usage.md#navigate-drawing-sheets)。

`v0.1.0a4` 新增 `document create`，通过真实 `.PRTDOT` 模板创建**未保存的零件**，不生成几何、不重建、不隐式保存。daemon 登记 `NewDocument` 返回的准确对象，为尚无文件路径的文档分配短期 ID，并设为本 session 的 `current`。a8 发行版支持 `--type part`（默认值）；当前源码还支持通过真实 `.ASMDOT` 模板执行 `--type assembly`。模板解析与 `part create-box` 一致：显式路径、配置的默认模板、已安装模板搜索；模板不可用时返回错误，不弹出模板选择对话框。

```powershell
swcli document create --type part --json
# 或：swcli document create --template C:\Templates\Part.PRTDOT --json
swcli document inspect --detail structure --json
swcli document close --discard
```

通用草图编辑仍待实现；`document save-as` 可为新零件指定文件名，现有 `document save` 则原位保存已有文件名的文档。新建后若后续检查失败，不会自动回滚或悄悄关档；已取得且可读取的文档对象仍会登记，便于明确检查和清理。

`document open` 支持原生零件、装配体和工程图文件，并返回准确的 `OpenDoc6` 错误与警告位掩码。每次打开或创建都会返回 `d-k7m2q9` 形式的短期 ID，并把该文档设为所选 CLI session 的 `current`。文档关闭或 worker 重启后 ID 即失效。`document list` 返回全部打开文档及各自的 `active`、`current` 状态；`document use ID` 用于明确修改 session 的 `current`。

省略 `--document` 时，命令操作 session 的 `current`；`--document ID` 仅为本次命令指定确切文档，`--document active` 仅为本次命令选择 SOLIDWORKS 前台文档，两者都不会改变 `current`。并发客户端可以通过 `--session NAME` 或 `SWCLI_SESSION_ID` 隔离各自的当前文档；不指定时使用共享的 `default` session，方便编写线性脚本：

```powershell
swcli document open model.SLDPRT
swcli document rebuild
swcli document export output.STEP --strict
swcli document close
```

普通零件 STEP 导出可显式使用 `--strict --allow-part-rebuild-1`。仅当已保存的 SLDPRT 没有未保存修改时，额外接受 `NeedsRebuild2=1`。该值记录在回执的 `needs_rebuild` 字段中。导出前后重建状态必须一致。该选项无法保证外部引用已同步，不适用于装配体、工程图或指定 STEP 协议的导出。

`document inspect` 报告所选文档的类型、路径、标题、修改状态、SOLIDWORKS `GetUpdateStamp` 值及重建状态。该更新戳会跟踪模型状态和几何变化，但不是覆盖外观或命名修改的完整 revision。JSON 输出始终采用 UTF-8，使远程 runner 也能可靠读取路径和模型名称。

调用方读取文档后再执行操作时，可以给任意选中文档的命令添加 `--if-update-stamp N`。daemon 会在进入 COM 操作前立即比较原生更新戳；如果文档已经变化，则返回 `DocumentUpdateConflict`，且不执行该操作。省略此选项时保持原有的宽容行为：

```powershell
swcli document inspect --json
swcli document rebuild --if-update-stamp 106 --json
```

需要执行较长多步流程的客户端可以获取短期文档 lease。lease 有效期间，建模、关闭、保存、另存为、重建、渲染和导出操作必须携带它的 token；其他 session 仍可执行检查和诊断。默认 TTL 为 60 秒，可设置为 1 至 3600 秒：

```powershell
$lease = swcli --session agent-a document lease acquire --ttl-seconds 120 --json |
    ConvertFrom-Json
swcli --session agent-a document rebuild --lease $lease.lease.lease_id
swcli --session agent-a document lease release $lease.lease.lease_id
```

`lease status` 返回持有状态和剩余时间，`lease renew` 用于延长本 session 持有的 lease。lease 到期后自动失效，文档关闭时也会被清理；它用于客户端协作，不是身份认证机制。

lease 的边界有意保持狭窄：

- lease 只属于一个 daemon/worker 进程。即使多个 SWCLI daemon 或容器挂载并打开同一文件，它们之间也不会协调；这不是分布式文件锁。
- 持有者未释放就退出时，文档会继续受到保护，直到 TTL 到期。CI 应选择够用但较短的 TTL，并在长操作期间续租。
- lease 保护修改以及视图/产物操作，不阻止读取。其他 session 仍可重新打开同一路径、检查和诊断文档。
- `lease status` 会向其他 session 隐藏 token，但为了协作会报告持有方的 `session_id`；它不是多租户隐私边界。

`document close` 遵循保守的生命周期策略：除非明确传入 `--discard`，否则拒绝关闭已修改的文档。

结构检查还会返回活动配置、全部配置名称、明确的文档单位、按模型定义顺序进行的有界顶层特征遍历，以及零件实体的拓扑摘要。特征名称用于人类阅读，特征类型才是面向机器的判别字段；调用方不能假定编辑后名称或位置仍然稳定。

`document diagnose` 是只读操作，报告 `NeedsRebuild2` 以及每个特征非零的 `GetErrorCode2` 结果。`document rebuild` 默认只重建过期特征，`--force` 则执行完整重建。两者都返回同一种有界诊断结构，便于智能体比较操作前后状态。

`document save` 使用 `Save3` 原位保存所选原生文档。响应包含原始 SOLIDWORKS 保存错误/警告位掩码、每个已置位 bit 的稳定名称，以及保存前后的文档状态。只有 API 调用成功且保存后文档处于 clean 状态，操作才算成功。

`document measure --json`（自 v0.1.0a4 起）读取所选零件全部实体（包括隐藏实体）的原生几何属性，返回体积 mm³、表面积 mm²、零件模型坐标中的体积加权几何中心 mm 及逐实体证据。它不改变选择，不激活、重建或保存文档；其他 session 的 lease 不阻止这项只读操作。`--max-bodies` 默认为 1000，超过上限时明确失败，不会只测一部分并当作总量。总量是**各实体的求和，不是几何并集**：重叠体积及接触/内部表面仍逐实体计入。它不报告基于材料的真实质量，暂不支持装配体/工程图；数值几何属性也不等于设计意图正确。

自 `v0.1.0a4` 起，`document save-as new-part.SLDPRT` 为所选零件指定文件名并保存到**全新目标**。已有目标（包括当前文件名）会被拒绝；原位保存请使用 `document save`。当前源码还支持装配体另存为 `new-assembly.SLDASM`、工程图另存为 `new-drawing.SLDDRW`，扩展名必须匹配文档类型；这是已发布 a8 包之后的增量。暂不支持不改名的副本保存。装配体和工程图另存不会复制或请求保存引用的模型，其原文件必须仍可访问，不等同于 Pack and Go。改名后保留同一文档 ID、session current、lease 和存活的草图句柄。响应检查原生保存结果、采用的路径、未保存状态和最小文件大小，不声称验证专有文件格式或完整几何正确性。标量原生调用不提供 warnings 输出，因此 `save_warnings` 为 `null`。更强验证应关闭重开并检查模型。原生另存为会改变 COM 文档的文件名，不能套用中性格式导出的临时文件重命名策略；失败后可能仍留下已改名的活动文档，请检查返回状态与清理 warnings。

`document render` 会使所选模型适合其视口，并按明确的像素尺寸导出 BMP。默认拒绝覆盖文件，并在返回图像产物前验证 BMP 头和尺寸。渲染始终先写入目标目录内的临时文件，验证通过后才替换正式输出。`--view` 支持与本地化无关的确定性方向：`front`、`back`、`left`、`right`、`top`、`bottom`、`isometric`、`trimetric` 或 `dimetric`；默认值 `current` 保留当前 UI 视角。

`document export` 可将所选零件或装配体转换为 STEP、GLB、STL、3MF 或 AMF，或将所选工程图转换为 PDF/DWG。零件 GLB 及三种打印格式是 a9 预发行版的新增能力，已发布的 a8 wheel 尚不包含。它会清除选择以导出完整文档，默认拒绝覆盖，并验证结果文件签名及非空内容。默认模式是宽容的：即使源文档需要保存、需要重建，或导出过程中状态发生变化，也会完成导出，但只在发现这些问题时返回结构化警告。`--strict` 会在调用 SOLIDWORKS 前拒绝需要保存或重建的源文件，并在导出导致源状态变化时判定失败。两种模式都先写入目标目录内的临时文件，通过文件验证及严格模式检查后才替换正式输出。核心导出操作只按明确的输出扩展名选择格式，不解释源文件命名约定。

导出多语言工程图 PDF 时，请在启动 SOLIDWORKS 前确认其运行环境已安装 Arial Unicode MS（`ARIALUNI.TTF`）。在 Wine 下，将有使用许可的字体安装到运行 SOLIDWORKS 的同一个 Wine 前缀的 `drive_c/windows/Fonts` 目录。缺字可能导致 `SaveAs3` 返回通用错误 1，即使临时 PDF 页数正确，也可能缺少表格或标注。SWCLI 会拒绝交付这类失败产物。错误 1 也可能有其他原因。

GLB 默认使用 SOLIDWORKS 原生转换器。对于已保存且无需重建的独立零件，可用
`document export out.glb --glb-mode gltf-repack` 显式改用原生 glTF 导出后合包。
合包要求单个同目录 BIN、无纹理材质，以及默认场景可达的带索引三角网格。
支持原生导出的单层 `mesh/` 目录和同级的 `mesh.gltf` / `mesh.bin` 文件对。
通过几何、容器和源文档状态校验后才发布目标 GLB。

单层布局已通过 `零件1.SLDPRT` 中文源名的原生验收。BIN 文件主名允许可用 CP936
表示的中日韩统一表意文字（U+4E00–U+9FFF），并可混用 ASCII 字母、数字、连字符和下划线。
SWCLI 从暂存目录枚举实际 BIN，只转换根 `buffers[0].uri` 中与该文件名精确匹配的
CP936 字符串。其余 JSON 必须为 UTF-8。详见[原生验收与支持边界](docs/evidence/glb-part-repack-native-20261130.md)。

网格导出只做有界的容器和基本几何检查，不保证水密性、离散精度、材质或几何等价性。原生转换器是否可用和离散设置由宿主决定；STL 不携带单位声明。装配体 STL 导出临时启用单文件输出，并在发布产物前恢复该偏好；恢复失败时导出失败且不替换已有目标。

当前文档属性批次新增总注释字体、十项显示设置和有限总体绘图标准转换，
分别使用 `document.annotation-font[-set]`、`document.display-options` /
`document.display-option-set`、`document.drafting-standard[-set]`。
本批有界子集已通过原生 Windows 2025 SP5（33.5.0）公开验收，尚未发布，不能视为整页完成；写入要求租约、版本戳和完整旧值。
详见[本批契约](docs/design/document-preferences-batch.md)及[剩余覆盖矩阵](docs/design/document-properties-coverage.md)。

## 草图操作（自 v0.1.0a4 起）

```powershell
swcli document create --json
swcli sketch rectangle --plane front --width-mm 100 --height-mm 50 --json
swcli document inspect --detail structure --json
swcli document close --discard
```

`sketch rectangle` 在零件的 `front`、`top` 或 `right` 原点基准面上新建二维草图，不依赖本地化的基准面名称。宽、高及可选的 `--center-x-mm` / `--center-y-mm`（默认零）均使用**草图局部坐标中的毫米**。响应包含原生 `model_to_sketch_transform`（平移分量单位为米）、经过验证的四条轮廓边界、原生约束状态及 `s-ab12cd` 形式的短草图 ID。ID 绑定本次文档与 worker 内的准确草图特征对象，关档或 worker 重启后失效，不是跨保存、重开或拓扑变化的持久引用。

创建会验证真实中心点及其与两条构造对角线的重合约束。如果原生隐藏模式工具省略中心点，SWCLI 会在本次新建草图中显式创建该点和两条约束；不会放宽中心约束检查，也不会修复带额外原点约束的导入草图。

命令退出草图编辑后才验证最终几何，不添加驱动尺寸，也不保证草图完全定义。已有草图处于编辑状态时明确拒绝，不接管编辑。`--document`、`--lease` 和 `--if-update-stamp` 与文档写操作使用相同守卫；临时激活后台文档不会改变 session 的 `current`。失败时只尝试退出本次操作开启的草图编辑，不回滚已生成的部分几何；退出清理失败会返回 warnings。

`sketch circle --plane front --radius-mm 8` 使用与矩形相同的文档守卫和关闭编辑生命周期，新建完整圆草图。可选的 `--center-x-mm`、`--center-y-mm` 默认为草图局部坐标中的零；`radius` 是半径，不是直径。验证会读取最终原生圆弧的完整圆标志、半径与圆心，拒绝局部圆弧或多余轮廓，并返回可供拉伸的文档内草图 ID。它不添加驱动尺寸，也不保证完全定义。

`swcli sketch inspect SKETCH_ID --json` 可在创建后重新读取登记的二维草图，也可观察
已经被拉伸或切除吸收的草图。返回当前原生约束状态枚举值 `swConstrainedStatus_e`、
编辑/吸收状态和所属特征，直线端点、圆弧/完整圆的圆心半径采用草图局部毫米坐标，
构造线同样返回并标记。原生坐标变换中的平移分量仍为米。
其他类型只返回类型元数据、`geometry: null`，同时明确报告 `geometry_complete: false`
和 warning；这不是完整几何或全约束认证。`--max-segments` 默认 1000，超限失败而非悄悄截断。

这是只读命令，不选取、不进入编辑、不重建/保存/激活文档，不要求写入 lease，支持文档选择和
更新戳检查，保持 session current 和前台不变。只能使用本 worker 登记且仍有效的草图 ID，
不能用名称或序号代替；关闭重开后原 ID 失效。

自 `v0.1.0a5` 起，
`swcli sketch list --document DOCUMENT_ID --json` 可以发现打开或重开的零件内仍存活的
二维草图，包括被特征吸收的草图，返回新的文档/worker 内短句柄及原生约束、归属元数据。
重复列举同一个存活原生草图会复用其 ID；不会复活过期 ID，也不按名称猜对象。
用返回的 ID 调用 `sketch inspect`。列举只读，支持文档/更新戳上下文但不接受 lease，
保持前台和 session current 不变。`--max-sketches` 默认 1000；超限或遍历失败会报错，
不会把部分列表当成功返回。列举本身不发现尺寸，也不覆盖三维草图。

## 驱动直径（自 v0.1.0a5 起）

调用前请核对当前 daemon 的 capabilities；旧版 a4 宿主尚无这些命令：

```powershell
swcli document create --json
$circle = swcli sketch circle --plane front --radius-mm 5 --json | ConvertFrom-Json
$diameter = swcli sketch dimension-diameter $circle.sketch.sketch_id --diameter-mm 16 --json | ConvertFrom-Json
swcli dimension inspect $diameter.dimension.dimension_id --json
swcli feature extrude $circle.sketch.sketch_id --depth-mm 10 --json
swcli dimension set $diameter.dimension.dimension_id --value-mm 20 --json
```

创建要求尚未被特征吸收、没有已有尺寸的单个完整圆。返回的 `m-xxxxxx` 是文档/worker 内准确原生直径及其所属草图的短期句柄，关闭重开即失效。inspect 只读；set **仅修改当前配置**，支持草图被特征吸收后继续修改。它拒绝从动、只读、方程或设计表控制的尺寸及已有草图编辑状态，不强行接管这些参数。

写操作遵守文档、session、lease 和 update-stamp 守卫。验证包含原生值、保持不变的圆心、半径、重建诊断及下游实体测量，但不保证任意设计意图或草图完全定义。失败可能保留部分修改及句柄；恢复原前台文档失败时，会保留修改证据并报告失败，不伪装成成功。

保存重开的零件可先用 `sketch list` 获取新草图 ID，再只读恢复该单圆草图可观察的直径：

```powershell
$found = swcli dimension discover-diameter SKETCH_ID --document DOCUMENT_ID --json | ConvertFrom-Json
swcli dimension inspect $found.dimension.dimension_id --document DOCUMENT_ID --json
```

发现支持被特征吸收的草图，重复观察同一个存活原生尺寸会复用其 ID，保持前台、session current、配置、编辑状态和更新戳不变，不创建尺寸也不开启尺寸显示。显示链为空意味着无法观察，不意味着文件没有尺寸；有歧义、遍历不完整或原生状态不一致时会失败，不发布句柄。当前仅支持当前配置中单个完整圆的直径，不覆盖任意尺寸或持久 ID。获得句柄不代表获得修改、保存源文件的授权，`dimension set` 仍遵守参数归属和写操作守卫。

Windows 已安装 wheel、全新托管可见/隐藏双模式验证，以及独立的 DockerSW 隐藏 Wine 交付通过记录，见 [a5 验证记录](docs/verification/a5-2026-10-07.md)。[a5 发行说明](docs/releases/v0.1.0a5.md) 区分开发候选与正式版本验证；两者都不代表 MacSW 实际运行验证。

## 贯穿孔圆心驱动尺寸

先用 capabilities 确认支持[圆心定位指南](docs/verification/circle-position.md)中的三项操作。使用 daemon 独占的隐藏 SOLIDWORKS 2025 SP5（33.5.0），只打开一个活动的单配置零件。在未保存的新零件中，从前视基准面以原点为中心拉伸 40 × 30 × 10 mm 板。在同一基准面 (4, 5) mm 处画半径 3 mm 的完整圆，再用 `sketch dimension-diameter` 标注 Ø6 mm。下例使用该圆草图及其直径 ID，各更新戳取自上一步返回的 `document.update_stamp`，任一步失败即停止。

```powershell
swcli sketch dimension-circle-position SKETCH_ID --diameter-id DIAMETER_ID --document DOC_ID --if-update-stamp DIAMETER_STAMP --json
swcli feature cut-extrude SKETCH_ID --through-all --document DOC_ID --json
swcli document rebuild --document DOC_ID --json
swcli dimension set-circle-position SKETCH_ID --axis x --value-mm 8 --document DOC_ID --if-update-stamp REBUILD_STAMP --json
swcli dimension set-circle-position SKETCH_ID --axis y --value-mm 7 --document DOC_ID --if-update-stamp X_STAMP --json
```

切孔前一次创建 X、Y 两个驱动尺寸，贯穿切除并重建后每次只改一轴，圆心保持在第一象限且圆周不得触边。保存、关闭并只读重开后，用 `sketch list` 和 `sketch inspect` 重新识别已吸收的圆草图。执行 `swcli dimension discover-circle-position NEW_SKETCH_ID --document NEW_DOC_ID --if-update-stamp OPEN_STAMP --json` 读取直径和两个偏移量。此次读取不提供编辑句柄。

## 矩形定位与驱动宽高（自 v0.1.0a6 起）

这些命令需要匹配且通过 capabilities 发布 a6 操作的 daemon；a5 wheel 不包含它们。正式版本已通过 Windows 可见/隐藏双模式及 DockerSW 隐藏 Wine 门禁。各宿主的证据与限制见 [a6 发行说明](docs/releases/v0.1.0a6.md)。

```powershell
swcli document create --json
$rectangle = swcli sketch rectangle --plane front --width-mm 40 --height-mm 30 --center-x-mm 3 --center-y-mm 4 --json | ConvertFrom-Json
swcli sketch fix-center $rectangle.sketch.sketch_id --json
$size = swcli sketch dimension-rectangle $rectangle.sketch.sketch_id --width-mm 40 --height-mm 30 --json | ConvertFrom-Json
swcli feature extrude $rectangle.sketch.sketch_id --depth-mm 10 --json
swcli dimension inspect $size.dimensions.width.dimension_id --json
swcli dimension set $size.dimensions.width.dimension_id --value-mm 50 --json
swcli dimension set $size.dimensions.height.dimension_id --value-mm 35 --json
swcli document measure --json
```

定位是显式选择：`fix-center` 只固定受支持、尚未被吸收的中心矩形的准确原生中心；宽高创建**不会隐式调用它**。准确已有固定关系会成为经过验证的无操作；额外、被抑制或原点关系会被拒绝，不会被删除。中心坐标为 (0,0) 本身不证明已有原点约束。宽高验证通过不代表通用约束求解或机械设计审批。

返回的 `.dimensions.width` 与 `.dimensions.height` 是准确原生轴尺寸的存活句柄。inspect 只读；set 只修改当前配置，保持另一轴与中心，检查原生读回、重建诊断及适用的下游实体证据。不会覆盖从动、只读、方程或设计表控制，写操作仍遵守文档、session、lease 与更新戳守卫。失败可能留下部分原生尺寸但没有公开句柄对，不保证回滚。

在获准保存原生零件并关闭重开后，先用 `sketch list` 取得新草图，再发现宽高：

```powershell
$found = swcli dimension discover-rectangle --document DOCUMENT_ID SKETCH_ID --json | ConvertFrom-Json
swcli dimension inspect --document DOCUMENT_ID $found.dimensions.width.dimension_id --json
swcli dimension inspect --document DOCUMENT_ID $found.dimensions.height.dimension_id --json
```

请把占位符换成返回的 ID。发现要求唯一可观察的准确原生宽高对，与独立几何及保持不变的配置、编辑状态、更新戳一致。它保持前台和 session current，不选择、激活或改变显示；对同一存活对象重复发现会复用 ID。显示链为空表示无法观察，不证明没有尺寸；不完整或歧义观察不会发布 ID，已关闭文档的旧 ID 始终失效。发现句柄不代表获得修改或保存源文件的授权。确切正式版本证据见 [a6 验证记录](docs/verification/a6-2026-10-10.md)。

## 特征操作（自 v0.1.0a4 起）

```powershell
swcli document create --json
$rectangle = swcli sketch rectangle --plane front --width-mm 100 --height-mm 50 --json | ConvertFrom-Json
swcli feature extrude $rectangle.sketch.sketch_id --depth-mm 20 --json
swcli document inspect --detail structure --json
swcli document save-as new-part.SLDPRT --json
swcli document close --json
swcli document open new-part.SLDPRT --read-only --json
swcli document diagnose --json
```

`feature extrude SKETCH_ID` 从所选零件内登记的、尚未被吸收的二维草图创建单方向定深实体拉伸，深度使用毫米；`--reverse` 反转草图法线方向，`--no-merge` 保留独立实体。它解析准确的原生草图，拒绝缺失、删除、已吸收的草图及已有草图编辑状态，然后重建并诊断模型。响应验证原生深度、方向、合并与终止条件，并报告实体证据，不只是回显输入；它不会验证全部设计尺寸，也不保存原生文档。选择清理和前台恢复遵循文档守卫；失败不代表已创建特征会自动回滚。

### 只读特征发现（自 a7 起）

当匹配的客户端与 daemon 广告这些操作时：

```powershell
$features = swcli feature list --document DOCUMENT_ID --json | ConvertFrom-Json
swcli feature inspect $features.features[0].feature_id --document DOCUMENT_ID --json
```

把 `DOCUMENT_ID` 换成所选零件的 ID。默认列举受支持的实体拉伸和拉伸切除。按特征族查询时，
`--revolves`、`--chamfers`、`--fillets`、`--circular-patterns` 和 `--reference-axes` 只能选一个。
选定范围超过 `--max-features` 时调用失败，避免返回截断的结果。句柄指向准确原生特征，重命名及
重复存活观察会复用 ID，关闭重开后失效。只读操作不激活、选择、回滚或重建，可在不携带
写 token 的情况下读取受租或只读零件，仍支持 `--if-update-stamp`。检查报告原生定义标志
和以毫米计的正向深度参数，不代表允许编辑、实际材料厚度或非定深终止的行程。
切除的原生 `reverse_direction` 与创建命令归一化后的 `--reverse` 不是同一语义。

创建结果可直接检查，不需要按名称反查：

```powershell
$boss = swcli feature extrude SKETCH_ID --depth-mm 20 --json | ConvertFrom-Json
swcli feature inspect $boss.feature.feature_id --json
```

使用与创建相同的目标文档、会话及所需写租约。创建之后重建或验证失败时仍可能返回
已创建句柄；它标识部分修改，不代表模型成功，也不意味着自动回滚。

### 受保护的特征深度修改（自 a7 起）

```powershell
swcli --request-timeout 600 feature set-depth FEATURE_ID --depth-mm 25 `
  --document DOCUMENT_ID --lease LEASE_ID --if-update-stamp UPDATE_STAMP --json
```

用最新观测及目标文档的租约替换 ID 和 stamp。它只修改准确的受支持拉伸/切除特征的
单方向定深参数，不是通用特征编辑。首版要求可写、单配置、非钣金的单实体零件，以及
准确吸收的圆或轴对齐矩形轮廓。a14 开发分支增加简单三角形和六边轴对齐凹 L 形，
要求单个闭合原生轮廓且没有构造线。方程/设计表、受保护特征、已有编辑/命令、选择轮廓和
显式方向引用均拒绝。后台目标会临时激活并恢复此前前台，不改变会话记忆的文档。
命令不会保存零件。

`depth_changed: false` 表示深度已在 1e-6 mm 容差内相等，没有调用 setter、提交或重建；
必要的选择访问仍可能推进 `update_stamp`，下一次条件写入前应重新读取。
失败会保留 `mutation` 和 `selection_checks` 证据，即使 `ok: false`，暂存/提交也可能
已发生；不自动重试或回滚。范围和验证边界见[深度编辑设计](docs/design/feature-depth-editing.md)。
确切的 Windows/Linux Wine 证据见[运行时验证记录](docs/verification/a7-depth-runtime-2026-10-10.md)，
MacSW 验证仍属于独立边界。

## 零件建模

SWCLI 的 JSON stdout 使用 UTF-8。Windows PowerShell 5.1 中，将 CLI JSON 交给 `ConvertFrom-Json` 前应设置原生命令管道的解码方式：

```powershell
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
swcli document inspect --json | ConvertFrom-Json
```

案例会在每次 CLI 调用期间设置 UTF-8，并在成功或失败后恢复调用者原编码。PowerShell 7 通常已默认使用 UTF-8。

[`examples/model-plate.ps1`](examples/model-plate.ps1) 是可读的 Windows 完整案例，
只组合 typed CLI：创建 100×60×8 mm 四孔板（孔半径 4 mm），检查解析体积/表面积和重建诊断，
保存新 SLDPRT、严格导出 STEP、渲染 BMP，并关闭重开验证几何。它需要运行中的 a4 daemon
及匹配的 client，输出目录必须是已存在的新本地目录，不允许覆盖已有产物：

```powershell
swcli daemon start --visible --json
.\examples\model-plate.ps1 -OutputDirectory C:\Models\NewPlate
```

失败立即停止并释放 lease，不悄悄丢弃/保存部分模型，也不重启 daemon。
生成原生可编辑草图和特征，但尚无驱动尺寸/全约束保证；这是本机 Windows 案例，不是远程文件传输或容器启动脚本。

当前 Windows daemon 的 `feature circular-pattern` 支持已验证的单实体夹具，
尺寸为 60 × 30 × 10 mm。输入中心位于 (−19, −12) mm、直径 4 mm、
深 4 mm 的盲孔 Cut 特征 ID，
以及 X = −30 mm、Y = −15 mm 处的竖直轴边 ID。保留 **30°／总数 3**
和 **45°／总数 2**，另接受 **25°／总数 3**。Windows SDK 已验证该组合的创建、保存与重开几何，跨进程轴身份仍待验证。
只接受这三组精确配对，总数包含种子，新增实例均绕全局 +Z 逆时针排列。
请求需要明确的文档 ID、当前更新戳和有效租约令牌。候选限制和专项入口见 [C16](docs/design/circular-pattern-c16.md)。

```powershell
swcli feature circular-pattern $seedId $axisEdgeId --pitch-deg 45 --total-instances 2 --document $documentId --if-update-stamp $stamp --lease $lease --json
```

Python SDK 入口为 `client.feature.circular_pattern(...)`。MCP 通过
`execute` 调用 `feature.circular-pattern`，在 `parameters` 中传入
`feature_id`、`entity_id`、`pitch_deg` 和 `total_instances`，并在请求上下文
传入文档、更新戳和租约。可用 `capabilities` 查看三组精确配对与候选声明。成功回执
核实轴、种子和孔中心。相同输入和请求 ID 会重放原回执。写入失败时，
重试前先检查 `mutation.may_have_changed`。

`feature cut-extrude SKETCH_ID --depth-mm 20`（自 v0.1.0a4 起）从未吸收的二维轮廓创建单方向定深切除，移除轮廓内部材料。与 `feature extrude` 一致，CLI 默认**沿草图法线**，`--reverse` 表示反法线；adapter 会转换 SOLIDWORKS 原生切除相反的默认方向。切除作用于全部相交实体，不猜测已选实体范围，暂不支持拔模、薄壁或钣金法向选项。它重建模型、核对原生深度/方向/终止条件，并要求实体求和体积实际减少，超过 `max(1e-6 mm³, 原体积 × 1e-12)`。没有可测实体或切除后不再有可测实体的零件，不能通过这版验收契约。响应提供前后几何证据，不承诺自动回滚或完整孔形验证；失败时特征可能已创建。


a12 开发版新增 `feature cut-extrude SKETCH_ID --through-all`：仅接受单实体、无其他体的零件，以及未吸收的完整圆或轴对齐矩形草图。它与 `--depth-mm` 必须二选一，沿用默认法线/`--reverse` 方向；已有选区会在创建前被拒绝。协议使用 `end_condition: "through-all"`，禁止同时提供任何 `depth_mm`。成功需确认原生贯穿、单向、非薄壁/拔模、草图平面起始、整实体作用范围、完整健康诊断、重建完成和实际材料减少。贯穿回执的 `depth_mm`、`geometry_verification.actual_depth_mm` 及深度公差为 `null`，不把原生占位长度当成行程；`feature set-depth` 仍拒绝贯穿特征。已发布 a11 不包含此能力，开发版的安装后 Windows/Wine 验收与发布另行记录。

```powershell
$hole = swcli sketch circle --plane front --radius-mm 4 --json | ConvertFrom-Json
swcli feature cut-extrude $hole.sketch.sketch_id --depth-mm 20 --json
swcli document measure --json
```

应在实体与轮廓/深度相交的零件中运行，而不是空文档；文档选择、lease 与更新戳守卫均适用。

`part create-box` 是首个类型化建模操作。它会创建中心矩形草图并拉伸，重建和诊断结果，保存原生零件，再返回实体拓扑与近似轴对齐包围盒。该操作使用明确的 `.PRTDOT` 路径创建文档，而非调用交互式 `NewPart` 命令：`--template` 优先，其次是配置的默认模板，最后在已安装 SOLIDWORKS 根目录下进行确定性搜索。如果找不到可用模板，它会返回结构化错误，而不是等待隐藏的模板选择对话框。

保存前，请求尺寸会以较小的冒烟测试容差与包围盒对比。CLI 中的尺寸明确采用毫米，内部转换为 SOLIDWORKS 系统单位。SOLIDWORKS 将 body box 定义为近似值，因此这项证据不能当作精密测量结果。

已实现的边界和长期执行模型请参阅[架构说明](docs/architecture.md)。

### 单实体简单直孔

[简单直孔](docs/design/simple-hole-candidate.md)仅限固定 40 × 30 × 10 mm 单实体，在 (7, −4, 0) mm 创建直径 6 mm 的贯穿孔。使用 `feature simple-hole`。若被动检查无法读出作用域，可在干净的只读重开件上持租约执行 `feature simple-hole-verify-scope`。该步骤会改变更新戳，后续请求须使用返回的新戳并重新取得实体 ID。

## 供 AI agent 使用

项目自带可移植的 [SWCLI skill](src/swcli/skills/swcli/SKILL.md) 和 [agent 使用指南](src/swcli/skills/swcli/references/usage.md)，说明能力发现、文档/session 选择、并发守卫、单位、导出检查和失败恢复。这是面向**使用 SWCLI 产品**的 agent，不是仓库维护交接说明。通过所用 agent 工具自己的技能机制加载或安装完整的 `swcli` skill 文件夹即可。Python 安装包包含这些文件，但不会修改 agent 配置；Python 3.9+ 可通过 `importlib.resources.files("swcli")` 访问其中的 `skills/swcli`。

## 开发

源码发行包包含中英文 README、架构/路线图/发行说明、可执行案例及验证脚本。
wheel 只安装运行代码、Schema 和可移植产品 skill，不安装仓库的 CI/案例文件。

已完成的开发能力、后续建模与协议工作以及发布验收边界见[产品路线图](docs/roadmap.md)。

```bash
python -m unittest discover -s tests -v
```

无需安装即可直接从 checkout 运行测试，只需把源码目录加入模块路径：

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

CI 在 Windows 2025 上使用 Python 3.9 和 3.14 运行单元测试及安装后 CLI 冒烟，并在 Linux 上构建、安装和检查 wheel/sdist。原生 API 开发校准在本地 Windows 虚拟机中执行，工作文件统一位于 `C:\Workspace`。完整 SOLIDWORKS 功能验证仍在 CI 中执行，手动运行时选择 `native_full=true`；未来推送与源码版本一致且可从 main 到达的 `v<version>` tag 时，自动执行完整验证，通过后使用本次 CI 原始 wheel/sdist 发布 Release。手动完整测试不自动发版，普通分支 push 仍为轻量检查。详见 [tag 发布门禁](docs/tag-releases.md)。Wine 集成由 DockerSW 和 MacSW 负责。详见 [Windows 测试](docs/windows-ci.md) 和 [共享运行时测试](docs/runtime-tests.md)。

## 许可证

SWCLI 采用 [MIT License](LICENSE) 开源。

### a13 开发中的闭合多边形

`swcli sketch polygon --plane front --vertices-mm '[[0,0],[20,0],[0,15]]' --json`
接受 3–64 个草图局部毫米坐标，按输入顺序隐式闭合，支持顺逆时针及凹轮廓。
重复首尾、共线冗余点、自交/接触、过短边及非有限数值会在 CAD 调用前拒绝。
不自动修复、不含孔/弧、不新增驱动尺寸；返回精确草图句柄，可用于现有定深拉伸/切除。
a13 已通过安装后的 Windows/Wine 验收。a14 开发分支增加三角形和轴对齐凹 L 形的
定深编辑，贯穿切除仍按独立的圆和矩形轮廓规则处理。

### 水平长圆轮廓

[Windows 验证记录](docs/verification/public-modeling-sheets-2026-12-12.md)。确认宿主提供 `sketch.contour` 后，在可写零件的前视基准面上新建一个草图。
在同一 `modeler` 会话中，将 `DOC` 设为文档 ID，`LEASE` 设为已取得的租约 ID，
`STAMP` 设为最近一次检查得到的文档更新戳。下例使用草图局部 XY 坐标，直线长 20 mm，半径 5 mm。

```bash
swcli --session modeler sketch contour --plane front \
  --start-mm '{"x":-10,"y":-5}' \
  --segments '[
    {"kind":"line","end_mm":{"x":10,"y":-5}},
    {"kind":"arc","center_mm":{"x":10,"y":0},"end_mm":{"x":10,"y":5},"direction":"ccw"},
    {"kind":"line","end_mm":{"x":-10,"y":5}},
    {"kind":"arc","center_mm":{"x":-10,"y":0},"end_mm":{"x":-10,"y":-5},"direction":"ccw"}
  ]' --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

从左下切点出发，依次给出底边、右侧逆时针半圆、顶边和左侧逆时针半圆，末点必须精确回到起点。
创建成功后，将 `SKETCH` 设为返回的 `sketch.sketch_id`，并用 `document.update_stamp` 更新 `STAMP`。
对同一个未吸收草图，以下两种特征只选一种。要拉伸 10 mm，运行

```bash
swcli --session modeler feature extrude "$SKETCH" --depth-mm 10 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

若已有相交实体，要盲切 5 mm，改用

```bash
swcli --session modeler feature cut-extrude "$SKETCH" --depth-mm 5 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

改深候选仅支持上述居中样件作为首个成体且位于特征树末尾的正向合并凸台，从 10 mm 改至 15 mm。
使用准确的特征 ID、显式文档 ID、租约和刷新后的更新戳，见[验证说明](docs/design/contour-depth-check.md)。
此轮廓仍不支持贯穿切除。失败后先检查文档和可能留下的草图，再决定是否重试。
[轮廓指南](docs/design/mixed-contour-sketch.md) 另列 SDK、MCP 用法和支持更多形状的离线预览。
