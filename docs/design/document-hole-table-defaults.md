# 工程图孔表边框默认值

本批覆盖工程图的 `hole.box_border` 与 `hole.grid_border`。两项都是文档级线宽。安装内 `swconst.tlb` 按符号解析，调用目标文档 `IModelDocExtension.GetUserPreferenceInteger` 或 `SetUserPreferenceInteger`，选项为 `swDetailingNoOptionSpecified`，值为 `swLineWeights_e`。外框和网格分别使用 `swDetailingHoleTableBorderLineWeight` 与 `swDetailingHoleTableGridLineWeight`。[孔表 API](https://help.solidworks.com/2019/english/api/swconst/dp_tables-hole.htm) [SOLIDWORKS 2025 孔表文档属性](https://help.solidworks.com/2025/English/SolidWorks/sldworks/HIDD_Options_Hole_tables.htm)

| 表格类型 | 官方文档定义与本批边界 |
| --- | --- |
| 孔表 | 工程图，外框和网格各有独立枚举。位置精度、标记样式、合并行为等为后续独立选项。 |
| 修订表 | 工程图，外框和网格各有独立枚举。本批只在门禁读取原值并核对写前、每项写后和重开值。符号形状及平台驱动选项另行校准。[API](https://help.solidworks.com/2025/English/api/swconst/DP_Tables-Revision.htm) [设计帮助](https://help.solidworks.com/2025/English/SolidWorks/sldworks/HIDD_Options_revision_tables.htm) |
| 标题块 | API 为外框、网格列出独立枚举并注明零件和装配体。设计帮助的文档属性页则称适用所有文档类型。实际读写适用性需要分类校准后再选域。[API](https://help.solidworks.com/2024/English/api/swconst/DP_Tables-TitleBlock.htm) [设计帮助](https://help.solidworks.com/2025/english/solidworks/sldworks/HIDD_OPTIONS_TITLE_BLOCK_TABLES.htm) |

文档默认值与模板或表格实例上的实际边框是不同层级。字体由字体路线处理，表格实例由实例路线处理。

## 入口和护栏

- `swcli document hole-table-options --document d-… --json`。只接受工程图，返回带原始值的七项完整快照，含两项孔表、两项 BOM、两项 General 和模板设置开关。
- `swcli document hole-table-option-set hole.box_border normal --document d-… --if-update-stamp N --lease l-… --if-options-json '<options>' --json`。同一套协议也由 SDK 的 `document.hole_table_options` / `document.hole_table_option_set` 和 MCP 通用操作目录使用。
- 原 `document.table-options`、`document.table-option-set` 继续使用五项快照、既有白名单和既有验收证据。孔表候选入口沿用单 setter、完整 CAS、lease、update stamp、只读/仅查看、编辑上下文、目标及前台 peer 身份检查、dirty 回读和首错回执。
- 公开候选仅登记已独立审核的 Windows revision `33.5.0` 工程图两项，各允许 `0→1` 与 `1→1`。其他转换和 revision 返回 `DocumentTableCalibrationRequired`。内部校准开关仅在专用脚本进程内。公开原生门禁已在 `1367e3e` 原 wheel 与 r2 gate overlay 上通过，见 [公开原件审核](../verification/hole-table-public-1367e3e.md)。

## Windows 定向内部验收

已完成的私有门禁使用精确候选 `398587850982876065e122866ffd71419f9f86cd`，结果见 [私有原件审核](../verification/hole-table-private-3985878.md)。在分配的 Windows 环境检出所需精确提交，使用已安装该提交的 Python 环境，并指定受控的空白工程图模板和安装自带的 `swconst.tlb`。专用开关固定只做工程图孔表。无需 GitHub dispatch。

```powershell
.\scripts\ci\windows\calibrate-table-defaults.ps1 -HoleDrawing `
    -DrawingTemplate 'C:\fixtures\blank.drwdot' `
    -Swconst 'C:\Program Files\SOLIDWORKS\swconst.tlb' `
    -OutputDirectory 'C:\evidence\hole-table-candidate'
```

如果用交付 ZIP，在 Windows 先核对外部 SHA-256，再解压并检查内部 `manifest.json` 中的候选 SHA、wheel 与脚本摘要。在独立 Python 环境安装包中的 wheel，然后从解压目录执行上述命令。工程图模板与安装自带类型库由验收环境提供。验收交接应同时记录候选 SHA、wheel SHA、模板 SHA、实际 SOLIDWORKS revision 和输出目录。

输出目录必须是新目录。组内仅启动一个 owned 隐藏 SOLIDWORKS，沿用单阶段 600 秒、整组 1800 秒 watchdog。先创建、保存并只读验证两份独立的无模型引用工程图，再以可写模式打开，前台 peer 保持活跃。目标的两个初值均须为 `thin` / raw `0`。任一初值不符即在首个表格 setter 前停组，报告保留完整原值。

两项各执行一次 `0→1`，随后 `1→1` 同值和旧快照 CAS 拒绝。逐次核目标背景身份、完整快照、修订边框观察、独立 peer 快照和 feature 健康。另验过期 stamp、竞争 lease 和公开关闭状态。目标另存为新文件，关闭原句柄，以新 ID 只读重开，核两项持久值和其它默认值、只读拒绝、三份文件哈希、空文档列表和 owned 进程退出。

验收保留整目录中原始 `wrapper-result.json` 或 `watchdog-failure.json`、`worker.native.stderr.jsonl`、`worker.stdout.log`、`calibration/report.json`、`calibration/trace.jsonl`，以及 `hole-source.SLDDRW`、`hole-peer.SLDDRW`、`hole-edited.SLDDRW`。首错保留业务回执和清理记录，组内无重试、回滚或重启。原件审核应逐请求验证两次目标整数 setter、同值及拒绝零 setter、跨表无额外写入、原始值和读回顺序、单 worker 与完整 cleanup。报告的 `full_acceptance_eligible` 始终为 false。

## Windows 公开门禁

在分配的 Windows 环境使用独立 Python 环境安装公开候选 wheel。将私有原件目录（含 `native/calibration`、`native/wrapper-result.json`、`native-finish.json`、`setup-receipt.json`）作为只读输入。wrapper 在启动 daemon 前核对已审计原件摘要和精确白名单，仅在新的输出目录创建工程图工作副本。

```powershell
.\scripts\ci\windowsccept-table-defaults.ps1 -HoleDrawing `
    -FixtureDirectory 'C:\evidence\hole-private\guest-original' `
    -OutputDirectory 'C:\evidence\hole-public'
```

两项改值走真实 CLI，SDK 和 MCP bridge 使用同一 daemon 读取及对两项发出目标同值请求。核对单 setter、初值同值、反向、thick、旧快照、相邻 BOM 字段 CAS、lease、stamp 和 readonly。每次写入后复读独立 peer，保留原件与副本哈希。另存后关闭旧句柄，显式 resolved 通过 OpenDoc7 以新 ID 重开。确认实际只读、非 view-only 或 Detailing，空图三项计数均为 0，随后确认两个 raw 1。保留 CLI journal、SDK/MCP 回执、原生调用轨迹、SaveAs3 和 OpenDoc6 回执、文件哈希、空文档目录及 daemon 退出。每请求 600 秒，组 1800 秒，遇首错停组。
