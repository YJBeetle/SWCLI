# SWCLI 原生建模路线

[产品路线](roadmap.md#native-modeling-roadmap) · [开发进度](status.md) · [操作清单](operations.zh-CN.md) · [插入菜单覆盖](insert-menu.zh-CN.md) · [历史与验收索引](roadmap-history.md#建模里程碑与验收索引)

## 当前进度

[v0.7.0 开发范围核对](verification/scope-070.md)整理了相对 v0.6.1 的增量和验证限制。开发版共 236 项操作，224 项直接 CLI 命令。新增[活动文档方程读取与单行替换](verification/equation-edit.md)。公开 SDK 已实测[放样切除分别与三角孔、长圆槽组合阵列](verification/radial-pattern.md#多边形孔与长圆槽)，以及[双向弯曲面局部形变后的只读重定位](verification/entity-counts.md#局部形变后显式重定位)。重定位需显式启用，原生引用和三个采样点必须唯一指向同一面。双配置放样编辑可[同时核验下游四实例阵列和独立中心贯穿孔](verification/loft-edit-130.md#双配置放样下游贯穿孔)，并检查[孔口圆角或倒角](verification/loft-edit-130.md#贯穿孔的单端圆角与倒角)。

**v0.6.1 增加[装配引用诊断](verification/assembly-reference-diagnostics.md)和[工具改进](#p2--工具与使用体验)。** 仍有 233 项公开操作、221 个直接 CLI 命令。单独核对整机和指定组件对的加载情况后，再决定是否可以扫描。开发版已验证[两件各 2048 面的体积差异](verification/volume-diff.md#部分重叠与净变化为零)。开发版已实测[区域选面和整组边映射](verification/entity-counts.md#球形选区与完整边映射)，新增[反序求交一致性检查](verification/volume-diff.md#公开-sdk-反序复核)，保留[放样件求交超差](verification/volume-diff.md#曲面件对照)作为待查项。

**v0.6.0 的一份计划已能执行改参、拉伸、显式保存和独立只读核验。** [21 项验收清单](verification/modeling-progress.md)列出三组场景的实测范围与遗留问题。[审查后的专项复核](verification/review-210.md)已验证未保存零件试改和应用。[工程图退出异常](verification/drawing-shutdown-215.md)与该工作区的 WPF 触笔输入设置有关，默认设置下仍可复现。[放样自动范围](verification/loft-edit-130.md)尚未证实可写，v0.6.0 提前拒绝。圆柱扫描在求交结果矛盾时提供[接触诊断](verification/assembly-motion.md#圆柱交集矛盾时的诊断)。已安装版本以运行中的 daemon 公布的能力为准。

v0.5.0 的[版本清单](https://github.com/YJBeetle/SWCLI/blob/v0.5.0/docs/operations.zh-CN.md)有 209 项操作和 197 个直接 CLI 命令。[v0.6.0 清单](https://github.com/YJBeetle/SWCLI/blob/v0.6.0/docs/operations.zh-CN.md)共 233 项操作、221 个直接 CLI 命令。25 项通用、118 项限定、90 项只读。菜单支持度和实机通过数另计。

## 第三批 · 让模型按计划生成并可核验

[混合轮廓计划](design/batch-mixed.md)可以从草图执行到拉伸。对已有草图，可以[按点选区并拉伸](design/batch-references.md#select-one-material-profile-by-a-point)，也可以[先改联动孔径，再按新引用拉伸](design/batch-references.md#edit-linked-holes-before-extrusion)。两种计划都可以在最后[显式保存](design/batch-references.md#save-a-profile-plan)已有路径的零件。保存后还可以在计划中[独立重开核验](verification/profile-extrusion.md#计划内独立只读重开)。

[重开步骤](design/batch-references.md#verify-a-saved-profile)核对孔位、孔径、体积与实体数。分别报告[离线检查](design/batch-check.md)、原生执行和重开结果。重开失败时保留已保存的回执，禁止盲目重跑。

<a id="editable-part-example"></a>

### 通用建模验收

复用[四孔联动件](verification/flanged-hub-sdk.md)和[多外环草图](verification/disjoint-loops.md)，以[六孔支架](verification/profile-extrusion.md#跨四象限六孔支架)为基线。[已有实体上的局部切除和增料](verification/profile-extrusion.md#已有实体增料与切除)已通过独立重开，后续样件继续核对目标体、深度与未选区域。调用端只用公开接口。记录首次仍需直接调用 COM 的步骤及缺失输入，避免把单个样件的参数写进接口。

## 第一批 · 草图与实体创建

[单段编辑](verification/sketch-segment-edit.md)、[几何关系和驱动尺寸](verification/constraints-130.md)、[引导放样创建](verification/guided-loft.md)已有公开 SDK 实测。当前操作先核对输入几何、归属和更新戳。复杂的已有约束图、需要大幅移动几何的约束求解及跨实体选区仍超出验证范围。

## 第二批 · 在已有几何上继续编辑

### 已有零件编辑优先项

| 场景 | 当前入口 | 仍需区分 |
| --- | --- | --- |
| 改参数和曲线 | [多配置变量](verification/parametric-edits.md)、[原段 XYZ、区间和锁定](verification/equation-curve-130.md) | 引导线穿过截面且下游重建成功，仍可能改变工作面 |
| 改放样 | [替换截面和引导线、设置作用范围](verification/loft-edit-130.md) | 未知、关闭和显式空范围分别处理，多实体仅允许明确目标 |
| 改特征 | [阵列、圆角、移动面、基准面、切除和生命周期](verification/modeling-progress.md#扩展现有能力) | 按特征族核对身份、重建和几何，删除前检查依赖 |
| 先试再应用 | [原有变量预览](verification/variable-preview.md)、[活动零件的内存副本](verification/live-experiments.md) | 核对源配置、文档、更新戳和租约。应用只改内存，保存需显式调用 |
| 工程图 | [关联尺寸](verification/drawing-dimension-130.md)、[空白图页重排](verification/drawing-sheet-reorder-159.md) | [临时切换 WPF 指针输入](verification/drawing-shutdown-215.md)时四轮 SDK 测试均退出 0。默认配置仍有退出 1 的记录 |

## 装配与几何核验

- 先用[装配预检](verification/assembly-motion.md#装配预检)核对选区、引用配置、重建状态和输入规模。实测两个实例[各 2048 面](verification/assembly-motion.md#两个-2048-面实例)，2049 面的拒绝仍保留。零件[面分页](verification/entity-counts.md#面分页)的页长、总量和完整引用快照的上限彼此独立。
- [临时实体扫描](verification/assembly-pairs.md)保持原姿态。[反向同心](verification/concentric-alignment.md)和[同心导向的距离驱动](verification/mechanism-130.md)由真实装配求解器执行。两种路径的证据分别记录。
- [干涉面追溯、接触区间、边分页和网格偏差](verification/modeling-progress.md#装配与几何分析)提供原生几何或可复核的采样结果。未知和漏配需单独处理。离散采样不能证明全程无碰撞，也不能给出全曲面的误差上界。

### P1 · 零件与装配体方程

开发版保留 `document.set-variables` 数值接口，新增 `document.equations` 读取原文、求值与配置选项，`document.set-equation` 按名称和预期原文替换一条独立长度方程。写前核对文档、编辑目标、配置、租约和更新戳。分别报告写入、求值、重建与实际读回，保存单独执行。增删、重命名及依赖分析另行评估。

公开 SDK 已在空装配验证中文草图名、数字开头的变量名和含 Pi 的算式，以[三条直线和三段圆弧的原生总长](verification/equation-edit.md#用六段轮廓独立校验长度)作独立对照。已实测[含固定组件的装配](verification/equation-edit.md#含固定组件的装配)顶层方程编辑与组件身份复核。另在[零件副本](verification/equation-edit.md#单配置零件与驱动尺寸联动)上通过私有原生改径、公开 SDK 独立重开核实联动。另已验证[同一装配草图改径与六段联动](verification/equation-edit.md#同一装配草图的驱动与重测)。仍需验证不同包角下的系统弧度与方程角度换算。保留无效引用、循环、单位冲突、过期戳和写后失败的回归。

## P2 · 工具与使用体验

以下是 v0.6.1 相对 [v0.6.0](https://github.com/YJBeetle/SWCLI/releases/tag/v0.6.0) 的增量与剩余限制。请核对本地帮助和运行中 daemon 的能力。

- [离线更新](cli-update.md#离线更新)依赖独立取得的两个官方摘要。已在 macOS 和 Windows 的隔离 pip 环境验证开发版更新器安装和失败回滚。旧版命令仍需手工安装升级。
- [批计划进度与取消](design/batch-progress.md)覆盖 CLI 和 SDK 的步骤边界。正在执行的原生调用会先返回，已保存的文件保持原状。单次长调用的进度和中断仍待评估。
- [托盘图标恢复](verification/tray-shell-recovery-218.md)已有 Windows 消息和计时器验证。已实测[按 PID 分别连接两个共享实例](verification/tray-shell-recovery-218.md#两个共享实例的独立连接)，交叉使用文档和租约均被拒绝。在线切换、人工交互和同一实例切换文档时的保护另行验证。
- [SDK 制图对照](design/drafting-audit.md)已在四个已打开零件中核对后台读取和过期戳拒绝。后续按实际差异补齐属性与制图设置读写。
- [零件 GLB](verification/glb-shortfall.md)已复现原生 BIN 缺失，保留拒绝并提示用户显式合包。多缓冲和纹理仍受限。
- [零件、装配、工程图与导出联动](verification/linked-exports.md)已有合成件 SDK 实测。原生保存及重开、STEP 顶点和 PDF 线框通过。DWG 内部几何、实际工程覆盖及默认环境的工程图关停仍待解决。
- [装配引用诊断](verification/assembly-reference-diagnostics.md)已实测缺件、占位文件、恢复、主动压缩、嵌套和局部加载。后续再核对不同配置、外部库和 Toolbox 的路径差异。保持检查只读，不自动替换引用。

## 复杂零件的后续回归

- [零件体积差异](verification/volume-diff.md#读数与限制)在 v0.6.1 仍要求每件合计不超过 64 面。开发版已用[自建台阶件](verification/volume-diff.md#开发版大件对照)验证每件上限 2048 面，2049 面拒绝。锥面、圆角和放样件共 41 个局部采样通过。继续排查放样件部分重叠超差和完全重合时的体积异常。
- 全量引用与扫描使用不同预算。开发版新增[大件完整只读快照](verification/entity-counts.md#大件完整拓扑快照)，最多 2048 面、6144 边，已实测[2048 面、6045 边台阶件的独立重开](verification/entity-counts.md#独立进程重开-2048-面台阶件)。2048 面扫描预算单独计算。已核对[锥面、圆角、阵列放样及百孔板](verification/entity-counts.md#曲面件的完整引用重开对照)重开后的全部引用。已验证[四实体放样面重排](verification/entity-counts.md#四实体放样面重排)。[新增面边重定位](verification/entity-counts.md#局部新增面边后的引用重定位)已实测，默认仍严格比对。[成员减少与引用冲突](verification/entity-counts.md#成员减少与引用冲突)可报告数量变化和冲突索引。[平面分裂和合并](verification/entity-counts.md#切槽分裂与删除合并的原生引用)已补公开 SDK 只读验证，旧引用可指向单片或共同指向恢复面。[曲面三点追溯](verification/entity-counts.md#曲面采样追溯)已实测样条拉伸面的切槽与恢复。已验证[双向弯曲面微小位移后的三点重投影](verification/entity-counts.md#三点有限重投影)。多片同时变化仍须独立验证。
- 已实测[四引导指定实体放样切除](verification/guided-loft.md#四引导指定实体切除)和[两种子阵列保留中心孔](verification/radial-pattern.md#公开-sdk-保留孔实测)。已用 SDK 实测[已有放样四条引导线减至两条再恢复](verification/loft-edit-130.md#增减引导线的原生对照)。公开 SDK 已验证[混合种子创建及重开](verification/radial-pattern.md#公开-sdk-混合创建及重开)和[已有放样修改后的四实例阵列](verification/loft-edit-130.md#带下游圆周阵列的专项入口)。公开 SDK 已实测[切除与倒角组合](verification/radial-pattern.md#公开-sdk-倒角组合阵列)和[双配置放样移除引导线](verification/loft-edit-130.md#双配置公开-sdk-编辑与独立重开)。本轮已公开验证[双配置按序增补](verification/loft-edit-130.md#双配置按序增补)和[双切除与关联倒角](verification/radial-pattern.md#双切除与一个关联倒角)的 SDK 路径。已补[双配置下游圆周阵列重建](verification/loft-edit-130.md#双配置放样的下游阵列核验)和[孔口圆角与倒角混合阵列](verification/radial-pattern.md#孔口圆角和倒角混合阵列)。已核实两配置下游孔口圆角和倒角分别随截面替换保留。继续验证更多配置和不同下游特征。
- 扫描继续报告调用方给定姿态的原生观测、未知结果和采样间隔。齿隙、传动误差和参数搜索依赖使用方选定的几何基准与工程假设，由调用方计算。

## 长期验收案例

从自然语言要求创建 120 × 80 × 35 mm 铝合金外壳，壁厚 2 mm、四角 R5、底部四个 M3 安装孔。生成上下盖配合结构、装配体、工程图和 STEP。独立重开后修改一个驱动尺寸，确认特征树可编辑、配合和孔位正确、无干涉、图纸和导出件同步更新。

## 产品定位与取舍

**SWCLI 优先通过 CLI、Python SDK 和 MCP 开放 SOLIDWORKS 原生能力。** 排期先看调用方在哪一步仍需直接写 COM，再补可复用的操作、输入和回执。齿轮、轮毂和连杆用作验收样件。仅在固定样件上验证过的能力要写明限制。

- SWCLI 负责对象定位、原生调用、状态保护、重建和结果读回。保留单位、坐标系、配置、原生错误以及失败前是否可能已写入。区分原生测量、派生结果和未验证项。
- 调用方选择参数、搜索策略、公差和工程判据。需要减少跨进程往返时，宿主可批量执行调用方指定的姿态或测点，逐项返回数据。

## 如何更新

扩大范围时更新[交接记录](status.md)和专项验证页，注明输入限制、拒绝案例、对应提交及各客户端实测情况。完成的条目从待办移出，保留仍影响使用的限制。版本里程碑归入[历史索引](roadmap-history.md#建模里程碑与验收索引)。

<a id="scope-040"></a>
<a id="scope-050"></a>

历史版本范围见 [v0.4.0](verification/scope-040.md)、[v0.5.0](verification/scope-050.md) 与 [v0.6.0](verification/modeling-progress.md)。
