# Linear 与 General 工程图字体字段诊断

首批覆盖原生 Windows SOLIDWORKS 33.5.0 的两个已验 GB 样件。Linear 使用一张没有模型视图的普通工程图，其中有两个水平线性尺寸。D1 继承 Linear 文档默认，D2 保留 Courier New 20 pt 局部格式。General 使用 1×2 工程图表格，整表与左格继承 General 默认，右格保留同样的局部字体。两份旧 Windows 原件分别证明了字体名写入。此次字号和样式仍是独立诊断，现有公开操作契约沿用已发布版本。

| 字段 | 独立目标 | 原生证据 |
|---|---|---|
| `height_mm` | 3.5 → 4.5 mm | 写 `CharHeight=0.0045`，验证毫米为活动单位 |
| `height_points` | 3.5 mm → 22 pt | 写 `CharHeightInPts=22`，验证点为活动单位 |
| `bold` | false → true | 只写 `Bold` |
| `italic` | false → true | 只写 `Italic` |
| `underline` | false → true | 只写 `Underline` |
| `strikeout` | false → true | 只写 `Strikeout` |

字号保存两种表示和单位位。其他字段严格保持，样式写入的活动高度与单位也严格保持。Linear 另读 `IDisplayData` 的实际米制高度。点字号记录真实观测，产品无需预设点到显示米制高度的换算。General 核整表和两格完整格式。两者的样式验收均基于原生格式与继承状态。 [SOLIDWORKS 2025 ITextFormat 字段](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ITextFormat_members.html) · [IDisplayData 文本高度](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IDisplayData~GetTextHeightAtIndex.html)

每次运行只做一项并复制干净固定输入。对旧四范围和选定范围分别做独立完整 CAS，另验 stale stamp、同值和实际只读为零赋值与零 setter。仅调用一次选定文档 setter，守住另一已验证子范围、总范围和已能读取的 BOM、孔表、修订表、标题栏字体原始值。阶段依次保留基线、赋值缓冲、setter 后、保存前与独立只读重开，并从首次赋值开始记录调用次数与首错。在第二个自有 SOLIDWORKS 中核实保存内容和完整局部覆盖。失败保留所在阶段和原始回执，下一项使用独立目录和宿主。

先排两个范围的毫米与点共四项，再各排一次 bold。italic、underline、strikeout 仍使用独立进程和恢复点，可与后续窗口分开。首个成功案例仅支持相应的字段、单位、字体、样件形状和已录行为。准备公开候选时以实际工程图和对象资格、既有 lease/stamp、完整 CAS 及明确失败回执约束，并另跑真实安装态 CLI/daemon 门禁。

## 后续尺寸和表格

1. 尺寸先做 Angle，再做 Radius、Diameter。各建一个无模型视图的纸面草图工程图，放两个同原生类型的尺寸，分别开启和关闭文档字体继承。先查实际安装 `swconst.tlb` 并对照官方 API 枚举、`IDisplayDimension.Type2`、`IDimension.GetType`、注解往返、全文本段和局部覆盖，再以单变量写入、另存和独立只读重开证明因果。链式、坐标、角度连续、倒角和弧长分别处理，先收只读基线。 [官方 Angle 文档字体 API](https://help.solidworks.com/2025/english/api/swconst/DP_Dimensions-Angle.htm) · [Radius 文档属性](https://help.solidworks.com/2025/english/Solidworks/sldworks/HIDD_Options_Radial_DIM.htm) · [Diameter 文档属性](https://help.solidworks.com/2025/english/Solidworks/sldworks/HIDD_Options_DIAM_DIM.htm)
2. 表格先建独立的 Revision 夹具，其次做 Hole 和 BOM。Revision 使用单页工程图，以最小可写数据行核两种继承角色。Hole 使用带有可追踪孔面的最小零件与工程视图。BOM 使用小装配与同一配置的已解析工程视图。各自钉住表格原生类型、行列和单元格身份，并核保护模型引用和其余表格默认值。Title Block 单独核表单编辑模式、成员时序与单元格身份。 [SOLIDWORKS 表格类型](https://help.solidworks.com/2025/english/SolidWorks/sldworks/c_tables_overview.htm)
3. Weldment Cut List、Bend、Punch、Weld 和其余表格先确认实际安装类型库是否有独立 `GetUserPreferenceTextFormat` 绑定，再准备合适的合成模型或钣金展开视图。若只找到总表格设置，保留为只读调查。 [SOLIDWORKS Weldment Cut List API 示例](https://help.solidworks.com/2025/english/api/sldworksapi/Insert_Weldment_Cut_List_Table_Example_VB.htm) · [文档默认字体 getter](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~GetUserPreferenceTextFormat.html)
