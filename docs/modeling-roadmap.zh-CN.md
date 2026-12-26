# SWCLI 原生建模路线

[产品路线](roadmap.md#native-modeling-roadmap) · [开发进度](status.md) · [操作清单](operations.zh-CN.md) · [插入菜单覆盖](insert-menu.zh-CN.md) · [历史与验收索引](roadmap-history.md#建模里程碑与验收索引)

## 当前进度

**当前重点是第三批，让一份计划串起建模、改参和重开核验。** 前两批已交付限定场景，仍有通用化工作。已安装版本以运行中的 daemon 公布的能力为准。

v0.5.0 的[版本清单](https://github.com/YJBeetle/SWCLI/blob/v0.5.0/docs/operations.zh-CN.md)有 209 项操作和 197 个直接 CLI 命令。[开发版清单](operations.zh-CN.md)共 233 项操作、221 个直接 CLI 命令。25 项通用、118 项限定、90 项只读。菜单支持度和实机通过数另计。

## 第三批 · 让模型按计划生成并可核验

[混合轮廓计划](design/batch-mixed.md)可以从草图执行到拉伸。对已有草图，可以[按点选区并拉伸](design/batch-references.md#select-one-material-profile-by-a-point)，也可以[先改联动孔径，再按新引用拉伸](design/batch-references.md#edit-linked-holes-before-extrusion)。两种计划都可以在最后[显式保存](design/batch-references.md#save-a-profile-plan)已有路径的零件。保存后还可以在计划中[独立重开核验](verification/profile-extrusion.md#计划内独立只读重开)。

[重开步骤](design/batch-references.md#verify-a-saved-profile)核对孔位、孔径、体积与实体数。分别报告[离线检查](design/batch-check.md)、原生执行和重开结果。重开失败时保留已保存的回执，禁止盲目重跑。

<a id="editable-part-example"></a>

### 通用建模验收

复用[四孔联动件](verification/flanged-hub-sdk.md)和[多外环草图](verification/disjoint-loops.md)，以[六孔支架](verification/profile-extrusion.md#跨四象限六孔支架)为基线。[已有实体上的局部切除和增料](verification/profile-extrusion.md#已有实体增料与切除)已通过独立重开，后续样件继续核对目标体、深度与未选区域。调用端只用公开接口。记录首次仍需直接调用 COM 的步骤及缺失输入，避免把单个样件的参数写进接口。

## 第一批 · 基础创建的剩余工作

- [已有草图单段编辑](verification/sketch-segment-edit.md)已验证添加直线、圆弧和整圆、切换构造状态、删除及独立重开。[关系与驱动尺寸](verification/constraints-130.md)已验证新增水平与垂直距离、改距和相切。继续核对穿透、重合、对称与冲突拒绝。

## 第二批 · 在已有几何上继续编辑

### 已有零件编辑优先项

| 方向 | 下一步与验证边界 |
| --- | --- |
| 方程和曲线 | [XYZ 替换、区间延伸、端点锁定和双引导线](verification/equation-curve-130.md)已通过 SDK 独立重开。保留[限定多项式](verification/guide-twelfth-public.md)和[多配置编辑](verification/parametric-edits.md)记录。工作曲面整体偏差仍需针对具体输入核验 |
| 放样与作用范围 | [三截面实测](verification/parametric-diagnostics.md#三截面与双实体实测)仅核验一个目标。[双引导线](verification/parametric-diagnostics.md#三截面双引导线原生试验)已完成原生重开和公开 SDK 核验，[四截面](verification/parametric-diagnostics.md#四截面双引导线的范围与几何偏差)和[五至八截面](verification/parametric-diagnostics.md#五至八截面双引导线的独立重开)均已通过 SDK 双实体目标核验。[引导放样](verification/guided-loft.md)已验证三个矩形截面和双引导线的凸台与切除。[现有放样编辑](verification/loft-edit-130.md)已验证替换截面或引导线，以及健康双实体件从关闭范围改为显式单目标。切除面可能有微米级偏移。[零计数时的回退实体映射](verification/parametric-diagnostics.md#显式零计数的诊断)已通过模拟测试，待原生空范围样件验证。未知计数保持未知，多实体不得自动扩大目标 |
| 其他特征 | [整周等距 20/30 实例](verification/full-circle.md)已通过 SDK 圆柱面定轴写入和独立原生重开验证，[原位增减实例](verification/full-circle.md)已通过同会话 SDK 20→24 和独立原生重开，[重开后 SDK 改数](verification/full-circle.md#重开后改数开发版)已验证 24→17，[斜向种子](verification/full-circle.md#斜向种子与选区保护开发版)已扩展到 [X、Y、Z 主轴](verification/full-circle.md#主轴选择开发版)，[基准轴与多种子](verification/radial-pattern.md)已通过两种几何体阵列选项的保存重开，[单边圆角](design/fillet-radius-edit.md)已支持 0.1–0.3 mm，[长方体双边圆角](design/fillet-radius-edit.md#双边选边顺序开发版)可按任意顺序选两条不同竖边，相邻和对角布局已完成公开 SDK 创建、保存、重开改径和独立原生重开，[多边圆角](design/fillet-edges.md)已核验三边增删、改径和单种子切线传播。[移动面](verification/move-face-130.md)已验证单平面偏移、平移、旋转和原位改量。[基准面翻转和中面](verification/datum-planes.md)已核验写入和独立只读重开。[切除终止条件](design/cut-end.md)已覆盖到指定面和重开后修改偏移。[压缩、解除和删除](verification/feature-lifecycle.md)已核验圆角和父特征依赖拒绝 |
| 工程图 | [空白图页重排](design/drawing-sheet-edits.md#空白图页重排开发版)已验证逐页重建后保存再开，CAD 退出异常单列。[单前视图水平尺寸](verification/drawing-dimension-130.md)已验证不同落点的标注和遮挡拒绝。扩展到更多视图前需核对已有标注、源件变化和导出物 |
| 隔离试改 | [变量预览](verification/variable-preview.md)限已保存且干净的单配置零件。开发中的[活动零件试改](verification/live-experiments.md)要求独占隐藏宿主，正在核对多配置、未保存副本、清理与一次性应用凭据 |

## 装配与几何核验

零件可先用 [`entity.counts`](verification/entity-counts.md) 查看每个实体的面数和边数。[多实体引用](../src/swcli/multibody_reference_contracts.py)当前限制 64 个成员，开发版[实体扫描](verification/assembly-motion.md#大件输入核验)允许源体和组件体各 2048 面，大件采用线性身份核验。[装配预检](verification/assembly-motion.md#装配预检)可独立读取选区数、重建状态、只读状态及顶层实例的源件与组件面数。[面分页](verification/entity-counts.md#面分页)已将单页访问量与完整枚举上限分开。开发版支持在只读、无配合的装配中[指定两个顶层实例](verification/assembly-pairs.md#指定两件扫描)。[当前姿态快照](verification/assembly-pairs.md#当前姿态快照)允许已有配合和干净可写文档，复制正常组件体进行虚拟扫描。快照已支持[保留普通组件和面选区](verification/assembly-pairs.md#保留普通选区)。已验证[多配置零件的活动配置引用](verification/assembly-pairs.md#多配置零件)。已通过公开 SDK 验证[非活动配置的实例几何](verification/assembly-pairs.md#按实例引用配置扫描)。已验证[同心与距离配合的快照](verification/assembly-pairs.md#同心与距离配合同时存在)和[装配级切除的诊断与拒绝](verification/assembly-motion.md#装配级切除对照)。已验证[加工后实例的坐标、复制、面身份和实际交叠](verification/assembly-motion.md#加工后实例的快照扫描)。[移动件加工、双件加工和非同轴局部交叠](verification/assembly-motion.md#移动件加工与双件加工)已通过公开 SDK 实测。[扫描分段计时与面分页对照](verification/assembly-motion.md#扫描核验开销)已覆盖 62/42 面和 1055/435 面装配，记录了工作集与部分原生身份调用数。[直接读取原生面对象](verification/assembly-motion.md#大面扫描的原生对象读取)已在两组装配验证。已完成[64/65、128/129、463/762 面装配实测](verification/assembly-motion.md#面数边界实测)。公开 SDK 已验证[放样阵列件](verification/assembly-motion.md#放样阵列与台阶件)、[三组件大件快照](verification/assembly-pairs.md#三组件大件快照)和[2048 面通过、2049 面拒绝](verification/assembly-motion.md#2048-面上限与超限拒绝)。已核对[双件同时达到上限](verification/assembly-motion.md#两个-2048-面实例)和[仅装配实例超限](verification/assembly-motion.md#仅装配实例超限)。[批量最近点](verification/mixed-contours.md#限定候选面和读取外法向)已按面复用曲面与朝向。已用 2048 面件验证[分页最近点](verification/entity-counts.md#分页最近点实测)，调用方可汇总所有页面的逐点最小值。[SDK 自动汇总](verification/entity-counts.md#sdk-汇总实测)已覆盖跨实体、六孔支架和 129 面平面与圆柱面混合件。开发版支持[精简分页回执](verification/entity-counts.md#仅返回采样与匹配位置)，只需最近点时可省去面描述。

- [反向同心写入](verification/concentric-alignment.md)已通过同源两实例重开验证。[距离配合与同心导向](verification/mechanism-130.md)已按四个位置核对原生求解结果，独立重开核对最终姿态。
- [干涉面追溯](verification/tracefaces.md)按实例、配置和原生几何点核对源面及特征。保留多解和未匹配。SDK [接触区间](verification/contact-intervals.md)可标出已采样点和未检查的角宽，参数搜索由调用方决定。离散姿态无交叠不能证明区间内连续无碰撞。
- 开发版已支持[边分页、局部测量和碎面诊断](verification/edge-pages.md)、[逐面显示网格与遗漏报告](verification/surface-tessellation.md)、[分区 STL 双向偏差示例](verification/stl-deviation.md)。用已知偏移和漏配作对照，保留[双向采样](verification/mesh-sample-errors.md)的离散误差边界。

## 使用体验

- 开发版[文档诊断](verification/parametric-diagnostics.md)在装配摘要中提示未检查干涉。CLI 帮助和 MCP 操作说明标明特征健康检查范围。
- 更新超时应注明下载阶段和目标文件。评估支持校验官方摘要的离线更新，保留守护进程停机与回滚保护。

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

历史版本范围见 [v0.4.0](verification/scope-040.md) 与 [v0.5.0](verification/scope-050.md)。
