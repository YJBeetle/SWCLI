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

这四项的现有初始值均未观察。原 Windows read-r1 报告没有这些 getter 读数，出详图线内部和公开验证也只读了当时的四项。模板可以保存文档属性。因此新建 GB 工程图应先读取并归档它自己的初始值，同时记录模板路径及 SHA256，避免把某一份模板的值称为通用出厂默认。[2025 模板设置](https://help.solidworks.com/2025/english/SolidWorks/sldworks/t_creating_a_template.htm?id=4.6.2.0)。

## 可用的离线准备

`scripts/ci/detailing_slot_probe.py` 只有私有只读 helper 和纯比较函数。调用方须提供已独占的原生 Windows 33.5.0 进程及后台普通图纸，由已持有的进程句柄证明所有权。helper 核活体 PID 和 revision、图纸上下文、实际安装类型库枚举和八个严格 Boolean，通过已验的只读观察检查图纸与前台状态。可对只读重开图纸做同样观察。离线测试确认错误宿主、revision、文档、编辑模式、COM 返回类型和枚举冲突会被拒绝，公开旧合同仍会拒绝新字段。

现行 `run-detailing-lines-calibration.py` 的 internal route 仍要求旧线选项生产 allowlist 为空，本基线已经开放该 allowlist。因此它不是这轮可直接运行的诊断入口。新 helper 不自行启动、附加或写入 SOLIDWORKS。后续如获 Windows 窗口，先在独立私有 runner 重用已验的监督和独占图纸生命周期，将该 helper 接到其只读步骤。无需改变旧 route 或 allowlist。

## 单次 Windows 验证计划

1. 用全新隐藏的独占 Windows SOLIDWORKS 33.5.0，输入明确的 GB A4 DRWDOT，保留原模板哈希。开一份无模型视图的普通工程图，保留一个前台零件。完成宿主 PID、显式文档 ID、图纸路径、版式、编辑状态、dirty/stamp 和八项初始快照。
2. 先做只读阶段。八项都应从安装库按符号解析并以严格布尔返回。缺失、非布尔、读前后突变、未知编辑上下文、Wine 或其他 revision 直接停止；getter 成功才进入后续审批的私有写入阶段。
3. 仅在已授权的私有写入 runner 上做两条边，从观察到的零件槽初始值取反，再以独立重开后的 fresh snapshot 改回。每次用完整八值 CAS、当前 stamp 和 lease 校验，最多一个 setter 和至多一个 dirty 标记。保留真实 native return、七项不变哨兵、setter 后立即读回与最终读回。遇到 `False`、异常或不一致，保留第一个失败和部分修改回执，停止而不重试或回滚。先前两个选项写入 false 返回 True 的实测不能替代零件槽本项的实测。
4. 设置现值、旧快照、无效 lease/stamp、退役 ID、只读或 view-only、非普通图纸状态，以及尝试写三个装配保护项都必须是零 setter，不能改变 dirty、前台或保存文件。对两个成功方向分别保存新 SLDDRW，各关闭并按同一路径只读重开，验证新 ID、原始文件 SHA256 和完整八值。需要继续写入时，再以新 ID 正常重开前一份文件并复核原件。每个阶段 600 秒，整组 1800 秒，保存 template、原图 SHA256、trace 和正常退出凭据。
5. 该门禁只证明八值可观察和一个布尔的存储语义。公开写入仍等本项 Windows 实证。实际新建视图时插入的标记数量属于另一个有模型几何的验证，需用圆弧轴线正对视图、同一配置和方向、关闭其他标记来源的槽零件做开关对照。观察注解按官方 `IView.GetFirstCenterMark` / `ICenterMark.GetNext` 遍历。旧 `GetCenterMarks` 对注解标记可能返回空；不要以手动调用 `AutoInsertCenterMarks2` 代替新建视图的自动行为。槽中心/槽端和方向由另外的放置参数控制。[2025 中心标记](https://help.solidworks.com/2025/english/SolidWorks/sldworks/c_Center_Marks.htm?id=13.7.12.0) · [2025 放置设置](https://help.solidworks.com/2025/English/SolidWorks/sldworks/HIDD_Options_CMARK_CLine.htm?id=f00e87c54af04617bc7e25a257c47ac0) · [2025 注解遍历示例](https://help.solidworks.com/2025/english/api/sldworksapi/Select_All_Center_Marks_Example_VB.htm)。
