# 零件槽中心标记默认值的私有验证准备

基线 `3de10306caafc46558204368e3d48ffd9b1a9ffb`。下一小批仅选普通工程图的**零件槽中心标记布尔默认值**。装配槽、装配孔和装配圆角一起观察，暂不进入写入候选。已合入的零件孔、零件圆角、中心线及孔阵列连接线作为另外四项不变检查。

| 工程图文档选项 | swUserPreferenceToggle_e | 保留的 2025 SP5 枚举值 | 本批 |
| --- | --- | ---: | --- |
| 零件槽中心标记 | `swDetailingAutoInsertCenterMarksForSlots` | 402 | 拟验证两条单字段变更 |
| 装配槽中心标记 | `swDetailingAutoInsertCenterMarksForSlotsAsm` | 449 | 只读检查 |
| 装配孔中心标记 | `swDetailingAutoInsertCenterMarksForHolesAsm` | 447 | 只读检查 |
| 装配圆角中心标记 | `swDetailingAutoInsertCenterMarksForFilletsAsm` | 448 | 只读检查 |

SOLIDWORKS 2025 产品帮助将四项列在工程图 Document Properties → Detailing → Auto insert on view creation。[2025 工程图详图设置](https://help.solidworks.com/2025/English/SolidWorks/sldworks/HIDD_OPTIONS_DETAILING_NEW.htm?id=9c8376d44748461faca7f4583f830216)。逐项的 API 映射使用 `IModelDocExtension.GetUserPreferenceToggle` 和 `SetUserPreferenceToggle`，option 为 `swDetailingNoOptionSpecified`。2025 逐项 API 页无法提取正文，逐项映射以可读的 2024 官方表佐证，再与实际 2025 SP5 类型库导出交叉核对。[官方逐项映射](https://help.solidworks.com/2024/english/api/swconst/DP_Detailing.htm) · [2025 文档级 setter](https://help.solidworks.com/2025/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IModelDocExtension~SetUserPreferenceToggle.html)。

本地保留的 `document-properties-batch-20261106/docprops-batch-read-r1/swconst-enums.json` SHA256 为 `a526d78c856b3efa294c1a5379ee23cec09334fd23ef27c7dcb42784a4751eec`。同一报告的 revision 为 33.5.0，记录 `swconst.tlb` SHA256 `95e36f79890b9dcfb6048218af1f46e2244df60e689a7fba62091e37d47005d6`。重算该轮源 TLB、独立的 VM 安装 TLB 副本和 SDK TLB 归档，三者均匹配。保留的 `swconst-2025-sdk.h` 也给出相同四项编号及 NoOption 0。枚举编号和拥有这些枚举的类型库不能证明文档实际初始值。

在下面这次零件槽探针之前，这四项未有初始值记录。原 Windows read-r1 报告没有这些 getter 读数，出详图线内部和公开验证也只读了当时的四项。模板可以保存文档属性。因此新建 GB 工程图应先读取并归档它自己的初始值，同时记录模板路径及 SHA256，避免把某一份模板的值称为通用出厂默认。[2025 模板设置](https://help.solidworks.com/2025/english/SolidWorks/sldworks/t_creating_a_template.htm?id=4.6.2.0)。

## 可用的离线准备

`scripts/ci/detailing_slot_probe.py` 只有私有只读 helper 和纯比较函数。调用方须提供已独占的原生 Windows 33.5.0 进程及后台普通图纸，由已持有的进程句柄证明所有权。helper 核活体 PID 和 revision、图纸上下文、实际安装类型库枚举和八个严格 Boolean，通过已验的只读观察检查图纸与前台状态。可对只读重开图纸做同样观察。离线测试确认错误宿主、revision、文档、编辑模式、COM 返回类型和枚举冲突会被拒绝，公开旧合同仍会拒绝新字段。

旧 `run-detailing-lines-calibration.py` 的 internal route 要求旧线选项生产 allowlist 为空，独立的 `run-detailing-slot-probe.py` 复用其中的直接解释器和监督代码。它从无 SOLIDWORKS 进程的 Windows 开始，只接受一个新 owned 隐藏宿主；复用普通空图检查、临时前台零件和保留宿主句柄的退出检查。图纸直接来自显式 DRWDOT，保留模板自己的投影。另查原生 A4 尺寸和 GB drafting standard，避免仅以模板名称判定。

统筹安排 Windows 窗口后，将所附候选 wheel 安装到独立 venv。从对应提交的干净 checkout 运行一次。输出路径须是父目录已存在的新目录。wheel SHA256 用封包回执里的值，模板摘要须来自已审查的模板原件。

```powershell
& $gatePython -I scripts/ci/run-detailing-slot-probe.py `
  --output-dir $freshEvidence --source-head $candidateHead `
  --wheel $wheel --wheel-sha256 $wheelSha256 `
  --swconst $swconst --drawing-template $gbA4Template `
  --drawing-template-sha256 $gbA4Sha256 --execute-owned-native
```

模板可选既有实测的官方 `gb.drwdot`（SHA256 `8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783`），或审查后明确提供绝对路径和摘要的 `gb_a4.drwdot`。后者同样必须原生读出 GB、A4 及无模型视图。指定的官方 swconst 路径须与运行宿主安装目录旁的 TLB 指向同一文件。保留整个输出目录。监督回执在 `watchdog.json`，八值、模板版式、文件摘要和宿主退出证据在 `readonly/report.json`。原生轨迹必须正好八次 preference getter、零 setter。父级只有在工作进程退出、监督身份及报告重验通过后才记录成功。本次只读入口不保存任何图纸，预计 2–5 分钟，仍受 600 秒阶段和 1800 秒组预算。

## Windows 只读验收结果

源提交 `0e6f9149599677b5a1f8a11ee7e7513bf8710d62` 在 Windows SOLIDWORKS
33.5.0 的 GB A4 第一角空白图纸上完成。模板为 `gb.drwdot`，SHA-256
`8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783`。

| 值 | 选项 |
| --- | --- |
| 开 | 零件孔中心标记、孔阵列中心标记连接线 |
| 关 | 零件圆角中心标记、中心线、零件槽中心标记、装配槽中心标记、装配孔中心标记、装配圆角中心标记 |

轨迹为八次原生 getter、零 setter、零保存。图纸观察前后状态一致，独占宿主
退出并清空文档目录。报告 SHA-256
`b151b126895142bc7044777832f71e6f5d80d3fbab980738ca8c760da3d22709`，
轨迹 SHA-256 `7b32a579af3feca3e3d5f911b9dbfeb1f0797c1ed28ea83e0e81fbb85ebe600a`。
30 份原件的 SHA256SUMS 摘要为
`fa255551e9adb77b1637f95ce3911d8d56a2fcd374d1dd4ae5cfc167a03409d5`。
验收范围限该模板的文档属性读取。写入、保存重开和视图的自动插入分别待验。

## 后续零件槽写入验证计划

1. 用全新隐藏的独占 Windows SOLIDWORKS 33.5.0，输入明确的 GB A4 DRWDOT，保留原模板哈希。开一份无模型视图的普通工程图，保留一个前台零件。完成宿主 PID、显式文档 ID、图纸路径、版式、编辑状态、dirty/stamp 和八项初始快照。
2. 先做只读阶段。八项都应从安装库按符号解析并以严格布尔返回。缺失、非布尔、读前后突变、未知编辑上下文、Wine 或其他 revision 直接停止；getter 成功才进入后续审批的私有写入阶段。
3. 仅在已授权的私有写入 runner 上做两条边，以实证的零件槽关闭值开始，先设置为开，再用前一份已验证图纸的独立字节副本重新观察并改回。每次用完整八值 CAS、当前 stamp 和 lease 校验，最多一个 setter 和至多一个 dirty 标记。保留真实 native return、七项不变哨兵、setter 后立即读回与最终读回。遇到 `False`、异常或不一致，保留第一个失败和部分修改回执，停止而不重试或回滚。先前两个选项写入 false 返回 True 的实测不能替代零件槽本项的实测。
4. 设置现值、旧快照、无效 lease/stamp、退役 ID、只读或 view-only、非普通图纸状态，以及尝试写三个装配保护项都必须是零 setter，不能改变 dirty、前台或保存文件。对两个成功方向分别保存新 SLDDRW，各关闭并按同一路径只读重开，验证新 ID、原始文件 SHA256 和完整八值。反向用例用新 ID 打开独立工作副本并复核原件。每个阶段 600 秒，整组 1800 秒，保存 template、原图 SHA256、trace 和正常退出凭据。
5. 该门禁只证明八值可观察和一个布尔的存储语义。公开写入仍等本项 Windows 实证。实际新建视图时插入的标记数量属于另一个有模型几何的验证，需用圆弧轴线正对视图、同一配置和方向、关闭其他标记来源的槽零件做开关对照。观察注解按官方 `IView.GetFirstCenterMark` / `ICenterMark.GetNext` 遍历。旧 `GetCenterMarks` 对注解标记可能返回空；不要以手动调用 `AutoInsertCenterMarks2` 代替新建视图的自动行为。槽中心/槽端和方向由另外的放置参数控制。[2025 中心标记](https://help.solidworks.com/2025/english/SolidWorks/sldworks/c_Center_Marks.htm?id=13.7.12.0) · [2025 放置设置](https://help.solidworks.com/2025/English/SolidWorks/sldworks/HIDD_Options_CMARK_CLine.htm?id=f00e87c54af04617bc7e25a257c47ac0) · [2025 注解遍历示例](https://help.solidworks.com/2025/english/api/sldworksapi/Select_All_Center_Marks_Example_VB.htm)。

## 私有 Windows 写入门禁

从干净候选 checkout 和独立 venv 运行一次。安装封包中的候选 wheel，先核 SHA-256。入口只接受已实证的官方 `gb.drwdot`、安装目录内的 `swconst.tlb` 和新的输出目录。先确认 Windows Console 1 独占且无 CAD、SWCLI 和 18495 端口占用。

```powershell
& $gatePython -I scripts/ci/run-detailing-part-slot-write.py `
  --output-dir $freshEvidence --source-head $candidateHead `
  --wheel $wheel --wheel-sha256 $wheelSha256 `
  --swconst $swconst --drawing-template $gbA4Template `
  --drawing-template-sha256 $gbA4Sha256 --execute-owned-native-write
```

- 此门禁从已实证的 GB A4 八值开始。只允许 `auto_center_marks.part_slots` 从关到开，再从开到关。第二条边起于第一份已关闭且摘要验证通过的图纸的独立字节副本。
- 每条边都用实际后台文档 ID、有效 lease、当前 stamp 和八项 CAS。记录 setter 的实际参数、严格布尔返回、立即读回、dirty 后读回和七个不变值。设置现值、冲突快照、陈旧 stamp、已退役 lease 和实际只读目标均要求零 setter、零 dirty 标志调用，且状态一致。便携对照覆盖八个字段各自发生快照冲突，以及拒绝把其他七项当作写入字段。
- 两条边各只调用一次 `IModelDocExtension.SaveAs3`，要求实际返回 `True/0/0`。保存文件为 `part-slot-enabled.SLDDRW`、`part-slot-disabled.SLDDRW`。每份关闭后用 `OpenDoc6` 实际只读重开，校验新的文档 ID、八项、版式、前台和再次关闭后的字节摘要。保留整个输出目录，含供反向输入的 `work/part-slot-enabled-working-copy.SLDDRW`。
- `watchdog.json` 记录真实监督子进程和超时，`private-write/report.json` 记录输入、逐阶段回执、首错及正常清理，`private-write/native-trace.jsonl` 保存带 worker PID 的调用边界。失败停止后续用例，保留部分修改回执及现有原件。要求空 CAD → 唯一 owned PID → 空 CAD、空文档目录以及保留句柄确认退出。阶段 600 秒、整组 1800 秒，预留 3–6 分钟。
- 通过仅对该 Windows 修订、模板和字段的存储与拒绝语义成立。公开 schema、操作目录和产品 allowlist 不载入此门禁。自动插入标记另验。

## 公开候选验收

私有原生结果见 [两条边的证据摘要](../evidence/detailing-part-slot-private-20261130.json)。新增 `document.detailing-part-slot-options` 和 `document.detailing-part-slot-option-set`。原有两键和四键读取保持原合同，新读取返回八值与 `write_enabled`。

公开写入仍限制 SOLIDWORKS 33.5.0 原生 Windows、单张无模型视图的普通 GB A4 第一角图纸、与前台零件区分的明确后台图纸 ID、匹配的七项校准值、八项 CAS、有效 lease 和当前 stamp。文件保存是独立操作。实际插入标记另验。

独立 Windows 原生验收用候选仓库的 `scripts/ci/run-detailing-part-slot-public.py`，参数与私有入口一致，授权旗标用 `--execute-owned-native-public`。脚本启动独占的安装态 CLI/daemon，执行两条边与同值、陈旧 stamp、退役 lease、快照冲突和只读对照。每条边只用一次 `SaveAs3` 并验证 `True/0/0`，然后关闭原件，以 `document open --mode resolved --read-only` 调用 `OpenDoc7`。验收读取 COM 的 `actual_read_only`、`view_only`、`detailing_mode` 和零条模型视图统计，并校验八值及文件 SHA-256。空图的模型视图装入模式观察为 `unknown`，上述实际只读和普通图纸模式标志仍须明确返回。

公开原件保留整个监督目录，包括 `public/public-detailing-part-slot.json`、守卫调用的原始 daemon trace、两个 `public-part-slot-*.SLDDRW`、独立反向工作副本，以及正常退出的原始输出。精确候选 `8ef86545e8707b7ecc04b231a53590c1eaa45fdf` 已通过该公开门禁。
两条写入分别另存为新工程图，实际只读重开后八项值和文件摘要均符合预期。
原始报告 SHA-256 为
`2428977a03eaa6e037c65a9c95b59a8fca07edfef5c6f7e66ad626b09d063ca6`，
34 件原件的清单 SHA-256 为
`e6c536fc8a40fdb1357882d905bf0ed737dc0efee75f51c136701a936e0e50c5`。

### CLI 用法

从普通工程图读取 `options` 和 `write_enabled`。当 `write_enabled` 为 true，
将完整的 `options` 对象原样传给 `--if-options`，并提供这份工程图的有效
lease 和读回的更新戳。

```sh
swcli document detailing-part-slot-options --document "$drawing_id" --json
swcli document detailing-part-slot-option-set auto_center_marks.part_slots true \
  --document "$drawing_id" --if-options "$options_json" \
  --if-update-stamp "$stamp" --lease "$lease" --json
```

## 自动插入独立探针

`scripts/ci/run-detailing-slot-autoinsert.py` 从现有 Windows 私有门禁复用独占宿主、安装态 wheel、显式 GB 模板和真实退出证明。运行参数与私有写入入口相同，授权开关为 `--execute-owned-slot-autoinsert`。该探针只操作本次新建的临时零件及图纸。

零件为 40 × 30 × 10 mm 板，`CreateSketchSlot` 建一条 6 mm 宽、12 mm 两端圆心距的前视草图直槽，再做贯穿切除。记录体积、一实体和上下口四条边的圆心、半径与轴向，保存后两个图纸引用同一 SLDPRT 和配置。两份 GB A4 第一角图纸关闭其余十项自动标注设置，逐项读取确认唯一差异为零件槽开关。

第一组用现行第一角路径 `Create1stAngleViews2`，按变换矩阵观察前视、顶视与第一角左视。只有整组都返回零标记才另用 `CreateDrawViewFromModelView3` 新建前视图做第二组对照。两份图纸在创建视图前均使用同一源文件的实际只读句柄。读取时点为创建返回、显式重建后、保存返回后及关闭并以 `OpenDoc7` 实际只读重开后。标记链使用 `IView.GetFirstCenterMark` / `ICenterMark.GetNext`。用 `GetAttachedEntities3`、原生实体对应及圆弧实体验证非悬空附着。探针不调用中心标记显式插入接口。每份图纸须得到 `SaveAs3 True/0/0`，重开确认为实际只读、普通模式，并在最后关闭后重验文件摘要。

报告分别列出各入口的四个时点计数和首次读到标记的阶段。`confirmed` 表示开组前视取得已绑定目标槽的标记且关组和侧向对照为零。`not-triggered` 表示对应入口的两份对照全部为零。`unexpected-or-unproven` 表示存在异常或附件未能闭环。运行监督成功说明证据组完整，行为结论须单独读取。

[官方草图槽创建](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchManager~CreateSketchSlot.html) · [第一角视图创建](https://help.solidworks.com/2024/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IDrawingDoc~Create1stAngleViews2.html) · [中心标记注解遍历](https://help.solidworks.com/2025/english/api/sldworksapi/Select_All_Center_Marks_Example_CSharp.htm) · [实体对应](https://help.solidworks.com/2019/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IModelDocExtension~GetCorrespondingEntity2.html)

### Windows 结果

提交 `dc654d6dfa8214256bbbc46afbc0754a34e2e38b` 在 SOLIDWORKS 33.5.0 使用原生第一角三视图验证通过。两份图纸均引用同一个实际只读零件和同一配置，其他十项自动标注设置为关。下表顺序为前视、顶视、第一角左视。

| 零件槽 | 视图创建返回 | 显式重建后 | SaveAs3 返回后、关闭前 | OpenDoc7 实际只读重开 |
| --- | --- | --- | --- | --- |
| 关 | 0/0/0 | 0/0/0 | 0/0/0 | 0/0/0 |
| 开 | 0/0/0 | 0/0/0 | 1/0/0 | 1/0/0 |

开组首次在保存返回后可枚举到一个非悬空中心标记。原生附件对应到目标槽左端上缘圆弧，重开后位置与附着保持一致。两份图纸均为真实 `SaveAs3 True/0/0`，重开访问模式和文件摘要均得到确认。证据涵盖此工作流中从保存返回起可枚举的自动标记，首次内部生成时刻仍未知。该轮只执行第一角三视图入口。

原生报告、轨迹、原件摘要和前三轮首错索引见 [自动插入证据](../evidence/detailing-part-slot-autoinsert-20261130.json)。

## 装配槽自动插入独立探针

从已验证的槽零件生成单一固定组件装配。两组均以 `OpenDoc7` 实际只读打开同一份 SLDASM，要求正常解析、单组件、单位旋转与比例、固定的原生平移和同一配置。枚举 `swDetailingAutoInsertCenterMarksForSlotsAsm=449` 为两份 GB A4 第一角图纸的唯一差异。零件槽及其余自动标注来源均为关。

使用 `scripts/ci/run-detailing-assembly-slot-autoinsert.py`，参数与零件槽独立探针相同，显式开关为 `--execute-owned-assembly-slot-autoinsert`。保留原生视图创建返回、重建后、`SaveAs3` 返回和 `OpenDoc7` 实际只读重开后的前、顶、左视读数。用已核几何的零件边、`IComponent2.GetCorrespondingEntity`、`IEntity.GetComponent` 与 `IView.GetCorrespondingEntity` 绑定标记到同一个组件实例。保留整个运行目录及 SLDPRT、SLDASM、两份 SLDDRW 的摘要。

[SOLIDWORKS 装配槽设置](https://help.solidworks.com/2025/english/SolidWorks/sldworks/HIDD_OPTIONS_DETAILING_NEW.htm) · [组件实体对应](https://help.solidworks.com/2025/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IComponent2~GetCorrespondingEntity.html) · [组件所有者](https://help.solidworks.com/2024/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IEntity~IGetComponent2.html)

### 装配槽 Windows 结果

执行提交 `b364e73dcc4f28ca978b853e0bb3b698bd0cee50`。同一个 SLDASM 在两个用例中均以实际只读且正常解析的方式打开，引用同一个组件实例 `straight-slot-1` 和相同配置。原生组件变换为单位旋转、比例 1、Z 向 −5 mm 固定平移，保留该放置并在各次打开时复核。

| 装配槽开关 | 创建返回 | 显式重建后 | SaveAs3 返回后、关闭前 | OpenDoc7 实际只读重开 |
| --- | --- | --- | --- | --- |
| 关，前视 / 顶视 / 左视 | 0/0/0 | 0/0/0 | 0/0/0 | 0/0/0 |
| 开，前视 / 顶视 / 左视 | 0/0/0 | 0/0/0 | 1/0/0 | 1/0/0 |

装配槽枚举 449 是两组唯一差异，零件槽及其他自动标注来源均为关。开组前视在保存返回后首次可枚举一个非悬空中心标记，原生边对应确认附着在该固定组件的槽左端上缘圆弧，重开证据一致。两份图纸均得到真实 `SaveAs3 True/0/0`。图纸重开前先在活动装配核对四条槽边的组件所有者，重开后验证图纸引用同一原生装配。范围限该单组件配置和第一角三视图，SOLIDWORKS 内部生成标记的具体时刻未确定。

[装配槽原生证据和首错索引](../evidence/detailing-assembly-slot-autoinsert-20261130.json)

## 装配孔和装配圆角自动插入对照

入口为 `scripts/ci/run-detailing-assembly-round-autoinsert.py`。按待测项传 `--feature hole` 或 `--feature fillet`，并显式传 `--execute-owned-assembly-round-autoinsert`。每次使用独立的 GB A4 第一角图纸和一个固定组件。各开关组使用同一原生装配文件、组件实例、配置和位姿。图纸创建前和只读重开前，源装配均以 `OpenDoc7` 实际只读打开并正常解析。零件槽、装配槽及其他自动标注来源保持关闭。

在 SOLIDWORKS 2025 SP5.0（33.5.0）用 `Create1stAngleViews2` 得到以下前视中心标记数。顶视和左视四阶段均为 0。

| 目标开关 | 创建返回 | 显式重建后 | SaveAs3 返回后 | OpenDoc7 实际只读重开 |
| --- | ---: | ---: | ---: | ---: |
| 装配孔 447，关 | 0 | 0 | 0 | 0 |
| 装配孔 447，开 | 0 | 0 | 1 | 1 |
| 装配圆角 448，关 | 0 | 0 | 0 | 0 |
| 装配圆角 448，开 | 0 | 0 | 1 | 1 |

孔夹具由半径 3 mm 的圆草图贯穿切除形成。原生参数跨度、端点和修剪长度确认两孔缘为整圆。圆角夹具在 10 mm 厚度边创建真实 2 mm 恒定半径 `Fillet`，两端各有一条与前视对齐的四分之一圆弧。两项开组的标记均为非悬空，且通过组件实体对应、所有者核查和视图实体对应，分别绑定至 `through-hole-1` 的上孔缘和 `corner-edge-fillet-1` 的上圆角边。四份图纸的 `SaveAs3` 均返回 `True/0/0`。保存返回是首次观测到标记的时点，SOLIDWORKS 内部生成时点未确定。

孔执行提交 `7f6d829f2380aab41d1f6a124bd3880e7cfde6a0`。圆角首轮已经观测到相同开关结果，但验签将外层校准与底层 COM 的同一次 `ReleaseSelectionAccess` 计了两次。修正追踪标签后，`eb465ffbc42c4c3125051f30d9290f92ceed18dc` 复验通过。原件、首错和采样范围见 [装配孔和圆角原生证据](../evidence/detailing-assembly-hole-fillet-autoinsert-20261130.json)。

## 公开装配中心标记默认值

`document.detailing-assembly-option-set` 支持 `auto_center_marks.assembly_holes`（447）、`auto_center_marks.assembly_fillets`（448）和 `auto_center_marks.assembly_slots`（449）。这些字段对应 SOLIDWORKS 的工程图文档默认值。 [SOLIDWORKS 出详图选项](https://help.solidworks.com/2025/English/SolidWorks/sldworks/HIDD_OPTIONS_DETAILING_NEW.htm)

用 `document detailing-part-slot-options` 读取八值快照和绘图更新戳。返回的 `write_enabled` 表示零件槽操作资格。装配写入要求本机 Windows SOLIDWORKS 33.5.0、前台为零件、明确指定后台普通 GB A4 第一角单页空白图纸。每次只变更一个装配字段。私有验收分别要求其他两个装配字段为关，零件圆角、零件槽、中心线为关，零件孔和孔阵列连接线为开。 [六条私有写入实证](../evidence/detailing-assembly-defaults-private-write-20261130.json)

```sh
sw-cli document detailing-assembly-option-set auto_center_marks.assembly_holes true \
  --document "$drawing_id" --lease "$lease_id" --if-update-stamp "$update_stamp" \
  --if-options "$observed_eight_options" --json
```

使用 `document save-as` 另存结果。公开门禁入口为 `scripts/ci/run-detailing-assembly-public.py`，授权旗标为 `--execute-owned-assembly-public`，其余参数与公开零件槽门禁一致。门禁从共同源图派生独立工作副本，依次验证三个字段的关→开、开→关。每条边验证完整八值、同值零写、陈旧快照和印戳、失效租约、实际只读和保存后的真实重开。开启边额外核验另一装配字段在当前校准范围下被拒绝。

原件包括 `public/public-detailing-assembly.json`、`public/trace.jsonl`、daemon 启停回执、共同源图、六份新 SLDDRW 与六份独立工作副本。

精确候选 `6ece1f3a94d7da3378c540498e64fb0df730530c` 已通过安装态公开门禁。SOLIDWORKS 33.5.0 的六次 setter 均得到 `True`。共同源图和六份输出的 `SaveAs3` 均返回 `True/0/0`。六份输出实际只读重开后确认目标值及另外七项，原件和独立工作副本的摘要复核一致。五种基本控制各六次，另外三个开启边各拒绝一次并开尝试，合计 33 次控制的原生 setter 为零。唯一 owned CAD 与 daemon 已正常退出。 [公开原生验收证据与原件摘要](../evidence/detailing-assembly-defaults-public-20261130.json)
