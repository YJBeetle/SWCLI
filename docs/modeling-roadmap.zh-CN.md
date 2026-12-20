# SWCLI 原生建模路线与进度

目标是让用户和 AI 通过 CLI、Python SDK、MCP 创建可编辑的 SOLIDWORKS 模型，并能在重开后验证结果。用 OpenSCAD 的建模操作对照能力缺口，优先补齐原生草图、特征和参数编辑。自动转换是可选的后续应用。

见[进度与交接](status.md)和[完整插入菜单对照](insert-menu.zh-CN.md)。本页跟踪开发主线。三批可以并行，已合入不代表已经发版。已安装版本以运行中的 daemon 公布的能力为准。[产品路线图](roadmap.md#native-modeling-roadmap)另列平台和发布边界。

## 当前进度

**当前重点是第三批的计划执行。** 前两批已交付限定场景，后续仍会扩展适用范围。下表区分[已发布的 v0.5.0](verification/scope-050.md)与后续开发结果。实测只覆盖链接中列出的客户端、样件和操作。

| 里程碑 | 进展 | 尚待覆盖 |
| --- | --- | --- |
| 第一批，基础创建 | 三个标准平面均已[按材料区创建首个盲凸台](verification/profile-extrusion.md)。同一草图可[只联动一个外环的圆孔](verification/mixed-contours.md#只联动一个外环内的圆孔)，已验证相邻区不变 | 任意支撑面、在已有实体上按轮廓增减材料、任意已有约束编辑 |
| 第二批，已有模型编辑 | v0.5.0 增加切除终止面、重开编辑和引导线联动。后续已实测[三截面放样切除的单一作用实体](verification/parametric-diagnostics.md#三截面与双实体实测)和[修改源件后更新工程图](verification/projected-follow.md#修改源件深度) | 多条引导线、任意外来特征、放样作用范围修复、标注重排 |
| 装配运动分析 | [v0.5.0 已发布](https://github.com/YJBeetle/SWCLI/releases/tag/v0.5.0)。已分别验证临时实体扫描和真实距离配合求解 | 复杂配合驱动的机构运动、相交面回溯到源模型、接触边界不确定性 |
| 第三批，按计划执行和核验 | [混合轮廓计划](design/batch-mixed.md)已串联直线、圆弧、圆孔与拉伸，核对离线估算、运行结果及独立重开测量 | 将分区引用刷新、改径与重开检查直接编入同一计划 |

v0.5.0 的[版本清单](https://github.com/YJBeetle/SWCLI/blob/v0.5.0/docs/operations.zh-CN.md)有 209 项操作和 197 个直接 CLI 命令。[开发版清单](operations.zh-CN.md)新增 `sketch.loops` 和 `feature.extrude-profile`，共 211 项操作、199 个直接 CLI 命令。25 项通用、100 项限定、85 项只读，另有 1 项关闭写入。菜单支持度和实机通过数另计。

## 产品定位与取舍

先用 `sketch.loops` 建立带独立外环的草图，再用 `sketch.inspect` 取得本轮引用。`feature.extrude-profile` 核对所选轮廓的成员及孔归属后拉伸。验收用不同外形、孔数及布局，零件名称和尺寸只出现在示例中。

**SWCLI 优先通过 CLI、Python SDK 和 MCP 开放 SOLIDWORKS 原生能力。** 排期先看调用方在哪一步仍需直接写 COM，再补可复用的操作、输入和回执。齿轮、轮毂和连杆用作验收样件。仅在固定样件上验证过的能力要写明限制。

- SWCLI 负责对象定位、原生调用、状态保护、重建和结果读回。保留单位、坐标系、配置、原生错误以及失败前是否可能已写入。区分原生测量、派生结果和未验证项。
- 调用方选择参数、搜索策略、公差和工程判据。需要减少跨进程往返时，宿主可批量执行调用方指定的姿态或测点，逐项返回数据。
- 例如，旋转件分析优先开放轴、轴心、变换和实体求交。齿数比可以作为便捷输入。临界角度搜索和最佳安装距选择放在调用端。离散采样未检出交叠，不能证明连续无碰撞或正间隙。

## v0.3.2 · 能力盘点与基础强化

本轮新增矩形单宽发现和左侧、右侧、中心三种求解结果校验。已用同一组样件验证连续改宽、增删孔后旧引用拒绝、装配引用与图纸轮廓联动。补测已覆盖宽高交替编辑，以及保存装配图后独立重开时逐实例核对可见边。[后续专项](verification/linked-motion.md)已在双实例样件验证移动前图纸引用跨移动、重建及保存重开持续解析，并补齐改高时的顶边、底边与中心校验。[可见边与矩形预检](verification/linked-guards.md)已覆盖组件隐藏、恢复和宽高写前检查。[局部遮挡与分步编辑](verification/linked-partial.md)已覆盖等边数换边拒绝及第二项被外部设为只读时的保护。[跨进程重开与真实方程](verification/linked-coupling.md)已验证遮挡后原引用及轮廓、已有方程随宽度联动和编辑间新增控制。[纯几何约束对照](verification/rectangle-solver.md)中，相邻边等长和固定对角点均造成过定义，已有尺寸未自动转为从动。默认从动且关闭询问时，重复标注产生新的从动尺寸。删除新增等长约束后，已验证重新发现并改高成功。矩形写入现独立检查草图求解状态。已验证新从动标注和连续改宽改高的保存重开，以及第二项被锁定后解除限制并重新预检继续编辑。见[实测范围与回放](verification/width-series.md)。

[已发布的 v0.3.1](releases/v0.3.1.md)提供 CLI 更新、按 PID 确认实例、断线恢复提示和 MCP 精简输出。以下进度以该版本为基线，[v0.3.2](releases/v0.3.2.md) 已发布。

| 工作 | 当前证据 | 下一步 |
| --- | --- | --- |
| [历史基线 190 项操作](https://github.com/YJBeetle/SWCLI/blob/v0.3.2/docs/operations.zh-CN.md) | 通用 25、限定 85、只读 79、写入关闭 1。SDK 和上下文逐行核对。#1077 结构化成功记录命中 53 项 | 优先补齐限定写入的反例、跨进程身份和三入口证据。正式开放图页重排前，需解决保存图纸重开即标脏的问题 |
| [菜单对照](insert-menu.zh-CN.md) | 18/160，简单直孔有独立创建证据。组合相减另限指定源文件 | 先解除样件绑定，再扩展参数与拓扑 |
| 文档扫描 | 已保存文档按路径匹配，按需读取详细字段。五文档解析的字段读取从 25 降到 5 | [460 个组件的实测](verification/assembly-batch.md)中，更新戳检查由 9 次读取减至 1 次。继续优化约 33 ms 的文档定位，保留重开与失效检查 |
| 工程回归 | 真实项目四个零件严格 STEP 导出通过。另用独立样件验证装配重开和图纸更新后拒绝导出 | [同一真实工程](verification/assembly-batch.md)已串联改长、装配和图纸更新、STEP/PDF/DWG 导出。下一步检查导出物回读 |
| [命令行升级](cli-update.md) | 在隔离环境验证 0.3.0 到 0.3.1 的 pip 升级和外部加载的更新引擎 | 下一稳定版发布后，从已安装的 0.3.1 直接执行 `swcli update --yes`，复核 CLI、SDK、MCP 和守护进程 |
| 实例和 CI | 双实例附加、控制器驱动的托盘重连、同提交原包复用已有记录 | 补真人菜单操作，按相同覆盖范围跟踪 CI 时间和日志量。下游镜像与项目单独验证 |

[交接记录](status.md)列出测试环境和复核入口。菜单项与操作名分别计数。操作可用于多个工作流，也可能只完成一次读取或准备。

<a id="scope-040"></a>

### v0.4.0 · 通用参数化建模

**本版交付了前两批的核心能力**。见[逐项核对表](verification/scope-040.md)和[操作清单](https://github.com/YJBeetle/SWCLI/blob/v0.4.0/docs/operations.zh-CN.md)，区分公开可用、限定样件、仅原生试验和未开放。下面各方向的长期扩展可跨版本推进。

| 范围 | v0.4.0 收尾核对 |
| --- | --- |
| 第一批 | 圆心驱动、混合轮廓、图页操作按已验证范围交付。反向同心保留原生试验标记。 |
| 第二批 | 核对已有草图和特征的参数修改、重建后引用与几何、保存独立重开，以及限定的装配姿态与图纸联动。记录一次编辑、样件和配置限制。 |
| 已落地的辅助能力 | 保留临时实体求交、几何差异、隔离试改和受保护面采样。列清已覆盖入口、失败处理和未验范围。 |

[v0.4.0](https://github.com/YJBeetle/SWCLI/releases/tag/v0.4.0) 从提交 `45c27338` 发布。装配运动扫描进入 v0.5.0，任意放样修复和全部菜单通用化继续分项推进。

基础强化分支已增加[对称双孔板尺寸输入](design/plan-plate.md)、[面与边反向身份检查](design/topology-references.md)和[视图写前复查](design/drawing-view-public.md)。四件真实零件各抽查一个面和一条边，关闭重开后能唯一定位。[同一套零件与图纸](verification/linked-width.md)已验证改宽、重建、独立重开后原边唯一重定位和图纸联动。下一步验证面边数量变化、歧义拒绝和其他类型的尺寸编辑。

先解决跨重建和重开后的拓扑引用、实体身份、参数变更和依赖传播。要求同一对象可唯一重定位，歧义时拒绝写入。再按下表逐步解除固定样件限制。

| 方向 | 计划验证的能力 |
|---|---|
| 草图与参数 | 任意合法支撑面、多轮廓、约束、方程、全局变量、尺寸驱动和配置 |
| 拉伸、切除与旋转 | 轮廓和轴选择、深度、方向、终止条件及旋转角度 |
| 扫描与放样 | 合法截面、路径、方向控制、多截面、引导线和端部条件 |
| 圆角、倒角、阵列与镜像 | 边集合、半径、种子、方向、数量、间距及后续编辑 |
| 多实体与装配 | 合并、相减、相交的目标体与工具体，零件插入、定位、配合和干涉检查 |
| 工程图 | 通用视图、关联尺寸、标注和图纸管理，模型修改后检查关联更新 |

#### 已有零件编辑优先项

以下五项源于 v0.3.2 在双配置弧齿锥齿轮上的使用反馈，前三项已有[只读诊断候选与共用样件实测](verification/parametric-diagnostics.md)，开发分支新增[限定变量编辑、曲线原位编辑和回退检查](verification/parametric-edits.md)。合成件已验证跨配置端点、线性阵列及放样基准面联动、警告后显式修复和独立重开。[合成件](verification/parametric-edits.md#三维引导线与圆周阵列)已验证三维引导线驱动切除放样、20 实例整周阵列和固定端点保护。[复合算术方程](verification/parametric-edits.md#复合算术方程)已验证括号内中间除零拒绝与正常顺序的保存重开。[回退位置的曲线编辑与保存](verification/parametric-edits.md#回退位置的曲线编辑与保存)已验证变量和曲线连续修改、原位置保存与独立重开。[解除固定后重新编辑](verification/parametric-edits.md#固定端点解除后恢复编辑)已完成独立只读重开验证。[41 条方程与 20 实例阵列](verification/parametric-edits.md#41-条方程与-20-实例阵列)已验证双输入驱动三维引导线和切除放样，三个截面各 20 个目标点在保存重开后均通过。两级单输入算术派生值和曲线端点已验证保存重开。变量批改也预检活动配置中包括压缩草图在内的顶层方程曲线端点，未覆盖实际齿轮及任意约束。现场通过 SWCLI 读取、导出和复核，参数与曲线修改由桌面 COM 完成。P0 优先打通已有零件的参数修改与诊断，P1 扩展可检查的模型规模和可编辑的特征范围。

| 优先级 | 方向 | 实现与验收目标 |
|---|---|---|
| P0 | 方程式与全局变量 | [首项系数原位修改](verification/parametric-edits.md#原位修改首项系数)已验证上游变量联动与保存重开。列出原始表达式、求值、单位、注释和配置范围。按变量名、预期旧值和更新戳整批预检，任一不符则零写入。保留依赖和其他配置，分开执行修改、普通重建、强制重建和保存。对比 `EditRebuild3` 与 `ForceRebuild3(False)` 后的端点和更新戳，确认几何已刷新。 |
| P0 | 3D 方程式曲线 | [末尾三维草图区间修改](verification/parametric-edits.md#单独修改曲线区间)已验证双端联动及保存重开，暂不允许缩短放样引导线。[双圆截面连接保护](verification/parametric-edits.md#放样引导线的截面连接保护)已验证中段弯曲调整和 20 个阵列面重开复核。草图列表纳入 `3DProfileFeature`。通过 `GetEquationParameters2` 和 `SetEquationParameters2` 读写 XYZ 表达式、区间和端点锁定，报告引用变量及实际端点。变量区间返回 0/0 时核对曲线长度和端点。验证归一化区间 [0, 1] 下变量仍能驱动曲线，退出编辑并恢复选择后检查下游放样和阵列。 |
| P0 | 回退条与诊断 | 开发分支已验证[显式放样作用范围核验](verification/parametric-diagnostics.md#显式放样作用范围核验)和[自动选择对照](verification/parametric-diagnostics.md#自动选择与几何冲突对照)，显式范围核验失败时也可在确认恢复后报告模型健康状态。[上游实体替换对照](verification/parametric-diagnostics.md#上游实体替换对照)已区分回退时与树末端的作用实体身份。[持久引用与回退阶段](verification/parametric-diagnostics.md#持久引用与回退阶段)已验证合成件跨进程解析，未开放跨阶段自动重绑。[放样失败与恢复对照](verification/parametric-diagnostics.md#放样失败与恢复对照)已核实错误 1 和重建状态可独立出现。报告回退位置和实际检查范围，分别列出已回退、已压缩、待重建及特征错误。区分当前范围健康与全模型健康。显式请求时临时移至末尾重建检查，成功和失败路径都恢复并核对原位置，单独报告恢复失败。开发分支已验证[显式指定原位置的变量编辑](verification/parametric-edits.md#从指定回退位置修改变量)和跨配置端点联动。 |
| P1 | 大模型拓扑与范围测量 | 用 103 面、301 边的样件验证超过单次 64 项的枚举。支持按特征或面类型筛选、按更新戳分页，跨页无重漏，戳变更即拒绝续页。标明局部与完整结果、包围盒估算来源，分别提供实体精确极值和图形体网格范围。 |
| P1 | 既有特征读写 | 先读出 `BlendCut` 的截面、引导线及依赖，`CirPattern` 的种子、轴及实例数，以及 `MoveFace` 设置。再将 [R13](design/revcut-candidate.md) 的固定 90° 用例扩展到已有草图与轴的 360° 旋转切除，核对修剪尺寸、原放样及 20 齿阵列。 |

**机械腕回归补充**按复杂度复用合成件。先用 8 个全局变量驱动 22 个尺寸，按名称验证中文变量和依赖。原位编辑曲线后抽查区间内的点，核对原段身份和下游穿透关系。再模拟切除放样失效，记录错误码、警告及作用实体，验证修复后 30 个槽底的几何。多实体场景禁止自动扩大作用范围。批量测量应返回每个采样点的最近点、距离、面标识和失败原因，注明坐标系、单位及裁剪边界。

**共用回归样件**采用已打开、回退到中间位置的合成双配置零件，包含实体、图形体和两条 3D 引导线。记录原配置、回退位置和选择，读取方程并修改驱动变量，检查强制重建后的曲线端点、放样和阵列。恢复原位置后显式保存，在独立进程重开并复核两个配置。分别记录 CLI、SDK、MCP 的结果。

**失败用例**让曲线端点与草图约束冲突，检查能否同时定位草图和下游切除放样错误。报告可能已发生的修改及最终更新戳，核对选择和回退位置，停止后续写入，不自动保存或重试。

[三维方程引导线延伸](verification/guide-domain-probe.md)已在单次私有试验中验证起点从 0 延到 −0.01 后仍通过两个原截面。已在[保存前与独立重开后](verification/guide-domain-reopen.md)核对三个截面各 20 个阵列面。公开负域写入仍未开放。

<a id="editable-part-example"></a>

#### 公开 SDK 里程碑 · 可编辑轮毂

[联动法兰轮毂](verification/flanged-hub-sdk.md)已通过公开 SDK 从空白件建模，在双端沉孔和正交横孔完成后，沿用原驱动将四孔从 12 × 12 mm、Ø4 mm 改至 10 × 10 mm、Ø3 mm，保存并独立重开。后续在[倒角法兰](verification/flange-repitch-sdk.md)上将四孔从 10 × 10 mm 改回 12 × 12 mm，保持 Ø3 mm，重开后核对倒角截面。永久对轴约束仍待覆盖。

[正交横孔轮毂](verification/hub-orthogonal-sdk.md)已在同一公开 SDK 样件上完成双端沉孔、X/Y 横孔、外圆倒角及四个独立安装孔，并在独立宿主只读重开。此件的安装孔尚未建立联动尺寸。

[四孔安装耳轮毂](verification/hub-pitch-sdk.md)已用公开 SDK 完成合并建模、联动改距和独立只读重开。孔距 6 × 4 → 4 × 3 mm，孔组中心恢复至 (15, 3) mm。已在[重开的副本](verification/hub-pitch-reopen-sdk.md)上重新识别四孔并恢复至 6 × 4 mm、Ø1.6 mm，再次保存并独立验证。另用[圆盘四孔](verification/disk-grid-sdk.md)验证绕轴分布，两个样件独立。

[双端沉孔](verification/mixed-contours.md#双端沉孔)已接入 `sketch.circle-on-face`。Windows 宿主在同一零件两端按注册面建圆并定深切除，独立重开后核对孔肩、轴线和体积。[横向交叉孔](verification/mixed-contours.md#横向交叉孔)已用公开操作完成双向切除、保存与独立只读重开。[轮毂外圆倒角](verification/mixed-contours.md#轮毂外圆倒角)已接入 `feature.chamfer`，该交叉孔轮毂仍限定上端外圆。[普通圆柱和圆管](verification/mixed-contours.md#简单圆柱和圆管外圆倒角)支持分两次加工两端外圆的 2 mm 等距倒角。公开 SDK 在两种零件上验证了第二端加工、保存、独立重开和四个圆锥面的 48 点复核。[公开 SDK 完整轮毂流程](verification/mixed-contours.md#公开-sdk-完整轮毂流程)已在两个独立 Windows 宿主通过，写入 26 次请求、只读重开 8 次。CLI、MCP 尚未分别完成整件原生建模。[四孔板 SDK 联动](verification/mixed-contours.md#四孔板-sdk-联动)已在独立样件验证，联动法兰的孔距驱动见本节开头。

以 [四孔一次拉伸](verification/mixed-contours.md#同图四孔拉伸) 为起点。该样例验证了宿主建模与独立重开，后续[孔距试验](verification/mixed-contours.md#四孔孔距试验)已验证以左下孔为基准的两轴联动，已有孔距可用开发版 [sketch.set-pitch](verification/mixed-contours.md#修改已有四孔孔距) 修改，等径四孔可用 [sketch.dimension-pitch](verification/mixed-contours.md#建立四孔定位和孔距尺寸) 建立定位及孔距驱动。以下是后续计划，沿用已有方程、引导线和阵列回归。

1. **可编辑草图**。开发分支已为闭环直线和圆弧提供[只读元素引用](verification/mixed-contours.md#只读元素引用)，验证了跨草图和重建后拒绝旧 ID。已支持[读取整圆等径关系和直径尺寸](verification/mixed-contours.md#整圆等径与直径尺寸)，开发版 [sketch.link-diameter](verification/mixed-contours.md#整组圆联动改径) 已在宿主验证四孔等径创建、原驱动改径和独立重开。已通过原点和圆心引用核实两轴驱动，宿主改距并独立重开通过。已串联等径、定位和单轴改距。开发版 [sketch.set-grid](verification/mixed-contours.md#四孔联动修改并恢复中心) 已验证中间净距预检、分步恢复中心、定位后改径及独立重开，部分写入有便携负控。下一步验证持续对称约束，再扩展已有草图增删几何、构造线、重合、穿透和其他驱动尺寸。[分离外环](verification/disjoint-loops.md)已验证纯直线与混合闭环。继续扩展到实体平面与偏置基准面。用双侧壁、四个开口槽和多级槽检查轮廓选择。对已有线、弧、圆补测相切、对称和过约束拒绝，重建后复核非目标轮廓。
2. **几何读回**。开发版 [entity.surfaces](verification/mixed-contours.md#按实体读取面参数) 已在双实体件读回平面、圆柱和面积，独立核对四孔孔位与孔径。开发版 [entity.closest-points](verification/mixed-contours.md#批量查询裁剪面的最近点) 已验证双实体批量最近点、距离、原生 UV 和并列面数。已支持[单实体候选面、外法向和有符号投影](verification/mixed-contours.md#限定候选面和读取外法向)，复用 20 实例放样件验证截面。[指定面双向采样偏差](verification/mixed-contours.md#指定面双向采样偏差) 已验证同件对照、超差和未匹配报告。已验证[重建后找回指定面](verification/mixed-contours.md#重建后找回指定面)，拓扑无法一一对应时仍拒绝。网格、通用批处理和装配干涉后续扩展。
3. **方程曲线**。开发版公开 SDK [四次式替换](verification/guide-quartic-public.md)已核对保存重开后 20 个阵列面上的 60 个点，[唯一变量联动](verification/guide-quartic-variable.md)已验证 bulge 从 2 改到 1.5，后续[十二次式变量联动](verification/guide-twelfth-variable-sdk.md)已在限定的单变量样件完成强制重建、20 个阵列面复核和保存重开。分别验证参数域从 [0, 1] 延伸到 [−0.01, 1] 和 XYZ 表达式结构替换。用四次、十次项改为含一次、四次和十二次项的样例，核对原段、端点、中段、穿透、放样和阵列，保存重开后再核对。延伸时按原截面交点核对穿透，允许端点越过截面。保留变量依赖和端点锁定，强制重建后检查两侧工作面和全部阵列实例。错误公式、脱离截面和过期引用需报告失败步骤与写入状态。
4. **放样诊断与修复**。开发版已[核对三截面放样的作用实体](verification/parametric-diagnostics.md#三截面与双实体实测)。对两个实体中的一个，检查单条引导线、截面顺序、作用实体与选择访问的释放结果。尚未开放多引导线放样的通用创建、原位换目标或失效范围修复。后续修复须明确指定实体或选择自动模式，多实体不得静默扩围。保存修改前后的错误、警告、配置、回退位置和作用范围，区分未知与空范围，复核未选实体和各实例几何。

错误 71 的历史记录中，作用范围计数在选择访问前为 −1，访问后为 0。延长引导线后仍失败，在仅有一个原生实体时启用自动选择并提交后重建恢复。未测得修复后的计数，也未确定最初失效原因。无需等待复现该错误再推进轮毂。

**验收步骤**

1. 从空白 SLDPRT 按装配中心创建合成轮毂，覆盖多平面、交叉孔、两端沉孔和倒角。调用端只用公开 SWCLI 操作，在首次需要直接调用 COM 时记录缺失的操作、输入和预期结果。
2. 核对单实体、体积和孔位。解除固定后修改驱动孔距并重建，验证两孔相对中心对称移动，孔径和无关几何保持不变。单独报告固定关系、驱动尺寸和草图约束状态。
3. 显式保存，在独立进程只读重开，重新识别孔和尺寸，复核实体数、体积、孔轴、孔距、孔径、深度及健康状态。只使用自建样件，分列宿主实测、CLI、SDK、MCP 实测及仅参数转发的结果。

#### 转台回归 · 先证明改动范围，再验证运动

保留上面的可编辑轮毂里程碑。转台案例提出了另一条验收要求。延长引导线后，即使重建成功、端点正确、实体数量不变，放样重新插值也可能让工作面漂移。以下项目排在当前建模工作之后，复用自建件。外部 COM、STEP 和网格分析的结果只用于设计用例，不计入 SWCLI 验收。

| 现有基础 | 当前证据边界 | 待补能力 |
| --- | --- | --- |
| `document.measure`、`entity.inspect`、`entity.reference-compare` | 公开测量和引用比对，开发版 `entity.surfaces` 按实体读取面参数。圆角与直孔的 Windows 实现内部使用最近点查询 | 限定受保护面的批量采样、临时实体运算、区域几何差异 |
| `feature.loft`、`document.verify-loft-scope`、`feature.circular-pattern`、`feature.set-fillet-radius` | 特定截面、作用范围、阵列组合和单边圆角有各自限制，详见[操作清单](operations.zh-CN.md) | 已有特征的可编辑定义、依赖检查及修改后保护区域复核 |
| `assembly.pose.preview`、`assembly.pose.move`、`assembly.mates.list` | 有限姿态和配合操作，尚不能据此判断整段运动是否干涉 | 分开验证临时实体运动和真实配合求解 |

**P0 先做四项，按依赖推进**

1. **临时实体**。[临时实体与体积差异](verification/volume-diff.md)已验证临时复制、平移、求交和分块体积。已验证三坐标轴和偏心旋转。同件内部重叠已验证两个方向均拒绝汇总。用分离、相切、部分重叠和多块交集检查单位、质心和失败类型。句柄绑定会话、文档、配置及更新戳，失效或结束即释放。验证源文件、文档状态和组件姿态不变。后续扩展差集、截面和最小距离，转正式特征另行显式提交。
2. **几何快照与差异**。四孔板等径移孔已验证净体积近零时可分别检出新增和移除体积。已用合成放样件验证引导线变化后的双向截面偏差，已支持[按指定面配对](verification/mixed-contours.md)，实测相同副本中错位一格的配对能被识别。已在[五个采样位置](verification/mixed-contours.md#沿引导线检查多个位置)复核引导线变更。已用横贯槽验证[拆分候选和未匹配面](verification/mixed-contours.md#识别拆分和未匹配的采样区域)，已验证[切槽保存重开](verification/mixed-contours.md#切槽保存后在独立进程重开)、压缩后的面合并和[等体积移槽的逐面偏差](verification/mixed-contours.md#等体积移槽与逐面偏差)。后续验证真实特征删除。记录坐标系、裁剪范围、采样密度、最大偏差位置、拓扑变化及未匹配区域。缺面或采样不完整时报告未知。公差由用例指定，采样峰值不能当作全域上界。
3. **隔离试改**。开发版 [变量预览](verification/variable-preview.md)已在单配置只读四孔板上完成增厚、减薄与错误旧值拒绝。预览只处理已保存版本的独立副本。[显式应用](verification/variable-preview.md#用一次性凭据应用预览)已支持单配置独立零件的变量计划重放与体积复核，未覆盖任意特征、内存版本或长期保留试验。原件有未保存更改时明确拒绝以磁盘版代表当前模型。核对同名文件、配置、派生件和外部引用，验证取消或异常后只释放自有资源。应用前再核文档 ID、路径、配置、租约及更新戳，用户切换或修改目标时停止。优先重放已验证步骤，显式保存。
4. **已有特征编辑**。开发版[单边圆角](design/fillet-radius-edit.md)已覆盖创建会话内从 2 mm 缩小至 1.5 mm、放大至 2.5 或 3 mm，独立重开核对几何。已通过[同一会话连续改径](design/fillet-radius-edit.md#同一创建会话连续改径)，以及凭四条持久引用[重开后单次改径](design/fillet-radius-edit.md#重开后单次改径) 2 → 3 mm。通用外来圆角和切线传播选项仍未开放。[三孔线性阵列](design/linear-pattern-edit-a12.md)已完成[同一会话连续改距](design/linear-pattern-edit-a12.md#同一会话连续改距) 8 → 10 → 6 → 12 mm，独立重开核实三条原始引用。已验证[重开后显式准备改距](design/linear-pattern-edit-a12.md#重开后显式准备改距) 12 → 6 mm、保存与再次只读重开。[直接创建](design/fixed-linear-pattern.md#references-on-creation)也可选择返回原始引用，已验证 6、8、10、12 mm 四档独立重开。[单条放样引导线倍率](verification/parametric-edits.md#单独调整放样引导线倍率)已验证双圆截面连接、原变量联动、20 个切除面及独立重开。放样截面替换与作用范围编辑仍待验证。逐项隔离截面、引导线、作用范围、阵列种子、几何体阵列选项及切线传播。保留首次原生错误，核对选择访问释放、引用和工作面偏差。[指定切除终止面](design/cut-end.md) 已在矩形板通过 0 和 2 mm 偏移、增厚联动及两次独立重开。待覆盖移动面、基准面翻转、其他切除终止条件、变量配置与曲线锁定。压缩、解除和删除各自验证依赖影响。

<a id="scope-050"></a>

### v0.5.0 · 装配姿态扫描与距离配合

[版本范围和证据](verification/scope-050.md)覆盖指定姿态、整周期、干涉分块、原生距离点对及独立的距离配合求解。临时副本扫描保留原组件姿态。真实求解在单独的可写装配上进行，已验证直接创建 5、7.5、10 mm 和 7.5 → 10 mm，保存后独立重开核对面距。

[双侧传动对照](verification/assembly-pairs.md) 已用公开 SDK 在同一份三组件装配验证。每次指定一个受测实例和另一个只核对身份与姿态的同源实例，复现一侧有正距离、另一侧检出交叠。

[并列最近面](verification/mixed-contours.md#并列最近面) 已在公共边、顶点和多个等距点上验证，可逐面读取距离与坐标。

[干涉面的面积与坐标](verification/assembly-motion.md#干涉面的面积与坐标) 已支持逐侧返回临时面面积及装配、零件坐标，可结合原生最近点查询复核。

[干涉分块与质心](verification/assembly-motion.md#干涉分块与质心) 已通过公开 SDK 实测，覆盖完全包含和五个交集分块。两侧面数已读回，尚未映射到源模型面。

[直线往返与主动件停留](verification/assembly-motion.md#直线往返与主动件停留) 已用公开 SDK 实测。逐点模式允许主动角重复或反向，按行号识别各姿态。

[原生点对距离](verification/assembly-motion.md#原生点对距离) 已通过公开 SDK 在长方体和非凸齿形件实测。结果区分交叠、零距离点对、正距离点对和未知。

[装配坐标平移](verification/assembly-motion.md#旋转后平移移动件) 已在公开 SDK 验证纯平移和旋转后平移。五个长方体姿态覆盖分离、部分交叠和完全包含，原装配保持只读。

[轴向偏置对照](verification/gear-offsets.md) 在三个偏置完成 57 个姿态的原生实测。[整周期 CSV](verification/gear-cycle-csv.md) 支持离线核对分段回执。[倒角后改孔距](verification/flange-repitch-sdk.md) 与[圆盘保护区](verification/disk-protected-sdk.md) 通过公开 SDK 验证。[十二次曲线变量联动](verification/guide-twelfth-variable-sdk.md) 已通过公开 SDK 定向写入、强制重建与独立重开，仅限已核验的单变量场景。[偏心长方体](verification/assembly-motion.md#单轴旋转与外部取样) 已用公开 SDK 验证单轴旋转求交。

[整周期进度](verification/gear-cycle.md) 已支持按段保留验证结果。[近接触边界](verification/gear-boundary.md) 深度 8 通过，深度 10 仍拒绝。[法兰截面](verification/flange-sections-sdk.md) 108 点原生通过。另完成[两轮保护区比较](verification/mesh-protected-samples.md)、[引导线回执复核](verification/guide-twelfth-sdk-replay.md)及[三入口模拟传输](verification/parametric-flange-transports.md)。

[四次到十二次引导线](verification/guide-twelfth-public.md)与[联动法兰倒角](verification/flange-chamfer-public.md)均已通过限定样件的公开 SDK 写入、保存和独立重开。[干涉边界](verification/adaptive-gear-public.md)深度 6 通过，深度 10 返回原生矛盾，保持拒绝并报告角度。

[整周期自适应扫描](verification/gear-cycle.md) 已在相位错开的合成装配找出粗采样漏掉的 60 段交叠。[STL 峰值邻域补测](verification/stl-adaptive-samples.md) 新增 60 个实测点。[法兰倒角保存与独立重开](verification/flange-reopen.md) 通过私有试验。[十二次式校验](verification/guide-twelfth-contract.md) 已提取为独立模块，后续已接入上述限定写入。
[20/30 齿整周期](verification/gear-cycle.md) 已在公开 SDK 分段完成。[真实距离配合](verification/scope-050.md#配合求解与重开)另用独立装配验证。[圆盘双向比较](verification/stl-region-samples.md) 已覆盖真实导出 STL。基础建模并行推进，已将[十二次引导线](verification/guide-twelfth.md)的表达式与引用检查、[法兰倒角](verification/flange-chamfer-probe.md)的选边及几何检查移入受限公开操作。

[新增五项操作的三种客户端记录](verification/scope-050.md#最终版本的跨客户端复核)包含 CLI、SDK 和 MCP 的实机结果。每个入口只覆盖列出的场景。

[偏心双实体](verification/assembly-motion.md#偏心双实体)可用 `assembly.scan-solids`。两份不同尺寸的单实体零件已在 Windows 实测正反扫描和初相位变化。只测 0° 和 360° 会漏掉 180° 的 108 mm³ 交叠。每件最多 128 面，128 面台阶件与 6 面长方体的三点扫描实测约 11.32 秒，仅报告离散交叠，不推断连续间隙。

[双圆柱临时实体扫描](verification/assembly-motion.md)可用 `assembly.scan-cylinders`，显式指定组件名时按实际姿态放置副本，已核对 X24 偏心移动前后两份装配。可为浮动组件单独指定源零件和更新戳。两份独立创建的同尺寸圆柱已通过只读扫描，交换来源、漏传第二来源和过期戳均被拒绝。支持装配坐标系下自定义旋转轴、轴心和初相位，Y 轴加 15° 相位的 24 点对照已通过。Windows 宿主验证了过期戳拒绝和公开操作分派，CLI、SDK、MCP stdio 已用原生回执完成本地传输回放。正反向扫描共有的 25 个采样点结果一致，组件姿态和文件保持不变。用原生记录离线回放了交叠区间和局部加密，361 个基础点只追加 18 点。另用 5 个基础点实测宿主自动补点，23 项读数与原记录一致。可选测量逐点实体间隙和最近点，已测分离、交叠和补点。双轴 −2/3 联动已用圆柱验证。已另行验证距离配合。真实齿面与复杂配合联动仍待覆盖。

[相交轴联动](verification/gear-motion.md)已经在 Windows 宿主上按 20∶30 的齿数比驱动两个偏心长方体的临时副本。正反扫均在 180° 读到 108 mm³ 交叠，0° 和 360° 无交叠。公开 SDK 已用直边齿形合成件验证成对局部轴参数，5 个角度的交叠体积与截面积分相符。内部[非凸点对测距](verification/gear-gap.md)已在 1.79 mm 偏置下复现两端分离、中间交叠。[公开 SDK 自适应扫描](verification/adaptive-gear-public.md)从两个端点补至 11 点，圈定该案例的进入与退出区间。精确接触、真实锥齿轮齿面和全局最小间隙待补。

**联合验收结果**。自建 20/30 齿相交轴组件按局部轴、初相位和传动比联动。已保留两个端点分离而中间有干涉的反例。三组件分别对两侧采集一个齿距和[完整周期](verification/assembly-pairs.md#双侧整周期)。完整周期每侧 241 行，120 个输入姿态只有一侧发生交叠。SDK 汇总首次和最大交叠、交叠采样区间、最短正距离点对，支持逐行复核和[多偏置 CSV](verification/gear-offsets-csv.md)导出。真实 CLI、MCP stdio 已对两个装配抽查。精确接触、连续无干涉证明、周向侧隙及法向穿透深度未纳入已验证能力，不能用交叠体积或点对距离代替这些量。

**P1 网格对比**。已实现[双向分区统计](verification/mesh-sample-errors.md)，已接入[STL 读取与最近三角形](verification/stl-samples.md)，圆盘侧壁已通过公开 SDK 查询原生面并用本地索引反查 STL，[给定刚体配准及独立反向采样](verification/stl-registration.md)已在单圆柱面验证，[圆柱与倒角联合查询](verification/mesh-cross-region.md)已验证双向采样和错区排除，未知姿态拟合待补。在双向采样基础上比较 STL 与原生边界表示。显式指定单位、变换、密度和区域。按齿顶、齿根、两侧和大小端报告 RMS、P95、最大偏差位置、面或三角形标识及未匹配数量。对照已知偏移、局部修剪和不同网格精度，避免将采样最大值当成全局上界。

**P1** 补充深度健康检查、短边碎面诊断、网格到原面映射和遗漏报告。宿主批处理支持有限参数遍历、进度、取消、首错停止、资源释放和大结果落盘。覆盖用户中途切换文档、回退、进入编辑、保存及文件占用，复核选择集和偏好恢复。**P2** 在数据可复现后提供调用端示例，演示参数优化、交叠区和偏差可视化。隔离试算刀盘半径和 H_apex，限制范围并报告失败候选、保护面变化和重建状态，显式应用才写回。22.225 mm 只作为拟合候选，原刀盘规格尚未确认。

### 长期验收案例

从自然语言要求创建 120 × 80 × 35 mm 铝合金外壳，壁厚 2 mm、四角 R5、底部四个 M3 安装孔。生成上下盖配合结构、装配体、工程图和 STEP。独立重开后修改一个驱动尺寸，确认特征树可编辑、配合和孔位正确、无干涉、图纸和导出件同步更新。

## G19 两线垂直

[二元垂直约束](design/perpendicular-lines.md)要求原生 AMD64 Windows。SDK 已验证单次创建、保存和独立只读重开，关系类型 8、两条直线及几何一致。未据此推定其他入口通过。

## K20 三孔板

[三孔四环](design/three-hole-plate-k20.md) 的 SDK 已在 Windows 上创建固定 40×30×10 mm 试件并保存，独立只读重开通过。此操作不扩展菜单计数。

## H8 单实体原生简单直孔

[专用创建与检查](design/simple-hole-candidate.md)已在 10 mm 厚样件上验证三路创建 6 mm 贯穿孔、SDK 保存及独立只读重开。重开后被动数量 -1 仍拒绝。另用显式租约访问选择可核对唯一作用域实体，返回新戳。仅计简单直孔一项，多体和任意尺寸仍未开放。

## 第一批 · 四项基础场景的验证范围

| 方向 | 已验证范围 |
| --- | --- |
| 圆心定位 | 创建和修改贯穿孔的 X、Y 驱动尺寸，保存重开后重新识别。 |
| 混合轮廓 | 前视水平长圆支持凸台拉伸和盲切。[单外环](verification/mixed-contours.md)可包含直线、圆心弧、三点弧和内圆。后续开发已在三个标准面验证[多个分离外环](verification/disjoint-loops.md)和[按一个材料区创建首个盲凸台](verification/profile-extrusion.md)。 |
| 工程图页 | 读取页序和当前页，校验当前页与更新戳后切换。[活动页改名](design/drawing-sheet-edits.md)仅限两份已核验空图的独立副本，重排仍关闭。 |
| 反向同心 | 开发版已通过[同一来源两个实例的公开 SDK 只读检查](verification/concentric-alignment.md)，区分同向与反向。跨进程解析最初引用由原生验收脚本单独验证。反向同心写入仍未开放。 |

早期[四项 Windows 原生记录](verification/public-modeling-sheets-2026-12-12.md)保留当时的试验边界。后续进展以表中各项的独立证据为准。

## 第二批 · 在已有几何上继续编辑

[A12 固定线性阵列](design/linear-pattern-edit-a12.md)已用 SDK 将节距从 8 改至 10 mm 并保存。写入脚本误拒绝序号 0 的操作事件，整轮失败。独立只读重开核对原阵列、种子、方向引用及 0/10/20 mm 孔心通过。

[T18 抽壳](design/shell-edit-t18.md)仅限本会话生成实例单次 2→3 mm 编辑。SDK 保存后独立只读重开，持租约显式核验原开口，更新戳 157→159，旧句柄失效。

| 方向 | 主线范围 | 后续工作 |
| --- | --- | --- |
| 草图与内孔 | [矩形双孔板](design/rectangle-with-holes.md)、[水平和垂直约束及水平驱动尺寸](design/line-constraints.md)。开发版已实测[单个外环内的孔径联动](verification/mixed-contours.md#只联动一个外环内的圆孔)及相邻区不变 | 在已有实体上按选定轮廓增减材料，扩展已有约束编辑和冲突拒绝。 |
| 特征参数 | [指定双孔板从 1 mm 一次改至 5 或 10 mm](../scripts/ci/verify-public-plate-edit.md)、[三个实例的 6、8、10 或 12 mm 节距阵列](design/fixed-linear-pattern.md) | 扩展可编辑的既有特征，[B10 布尔差](design/boolean-subtract-candidate.md)仅限固定双盒文件及独占宿主，尚不覆盖通用组合切除。 |
| 装配体 | [同一会话生成的双实例圆柱装配](https://github.com/YJBeetle/SWCLI/actions/runs/49087616358)关掉重开后，重新验证身份，允许一次指定旋转和平移。 | [X24 固定偏心 X 轴](design/assembly-pose-eccentric.md)已完成 SDK 移动与保存后独立重开；不接受任意或预旋转起点，保留旧快照拒绝。 |
| 工程图 | [独立右视图](design/drawing-view-public.md)支持限定的移动或比例调整。开发版已实测[修改源件并重建投影视图](verification/projected-follow.md#修改源件深度) | 扩大尺寸附着范围，核对遮挡和视图变化后的关联与位置。 |

[E22 图页编辑](design/drawing-sheet-edits.md)仅允许在两份已核空图的独立副本上改一次活动页名。普通安装包已用 SDK 在 Alpha 副本完成改名、保存及独立只读重开。其他图纸和实际重排仍拒绝，不计入零件菜单覆盖。

## 配合、阵列、镜像与圆角编辑

下列记录保留早期专项的首次失败和补证。v0.5.0 已在限定范围支持[圆角重开改径](design/fillet-radius-edit.md#重开后单次改径)、[阵列重开改距](design/linear-pattern-edit-a12.md#重开后显式准备改距)与[单圆切除终止面编辑](design/cut-end.md)。

[固定距离配合](verification/assembly-distance-edit-candidate.md) 2026-12-15，dd9adb1f 在 Windows ARM64 客体上通过 SDK 将同源双实例距离配合从 7.5 改至 10 mm，并保存。私有脚本在关闭前误取文档字段，写入任务退出 1，测试 CAD 和 daemon 强制清理。独立只读重开确认原端点位置、同侧间距、求解值与两个实例的位姿，读端自然退出 0。跨进程持久引用身份、自由度、CLI 与 MCP 仍待核验。

圆周阵列 [C16 的 25°／总数 3](design/circular-pattern-c16.md) 已发布。Windows SDK 已验证创建、保存、重开几何和孔心，仍缺完整重开定义证据，不增加已验证范围。

[M15 镜像 seed 4→6→4 mm 动态传播](design/mirror-seed-depth.md)，三路入口、严格拒绝和 Windows 专项已实现；SDK 已验证 4→6 mm 改深、保存和独立重开几何，反向改深、跨进程定义身份及其他入口待验。

[单边圆角编辑](design/fillet-radius-edit.md) fffd7b96 在 x64 工作站以 SDK 单次提交并保存 3 mm 圆角，原验收脚本误查保存前状态，强制清场且整轮失败。fd050769 修正了保存状态核验。新进程只读重开同字节副本，实测半径 3 mm、7 面、体积 11980.685834705771 mm³，各进程自然退出。该轮未跨进程核实原边身份和完整定义，后续[专用程序](design/fillet-radius-edit.md#独立重开核对原边与支撑面)已补证三档原边、支撑面和定义。

## 第三批 · 让模型按计划生成并可核验

[V21 增量投影视图](design/projected-view-v21.md)支持从已有 Named 前视创建对齐上视。早期 SDK 创建与保存成功，脚本误查保存前状态，整轮失败。独立只读重开核实了两视图变换、父视图和模型身份。后续[联动验证](verification/projected-follow.md)分别覆盖了原生脚本移动母视图、公开 SDK 修改源件深度。此组合的公开母视图移动仍待开放。

[D9 水平尺寸](design/drawing-dimension-candidate.md)可对指定 2:1 前视图中可见的 10 mm 模型边创建标注。公开 SDK 已验证唯一附着和无数值覆盖。私有样件通过改宽及移动视图检查。已有标注在[改宽保存重开](verification/linked-width.md)后仍关联原边，干扰边待验。

- 已支持[批处理引用前一步的结果](design/batch-references.md)，仅允许已定义的字段和步骤组合。失败时停止，已完成的写入不会自动撤销。
- 可离线[检查计划](design/batch-check.md)、[预览草图](design/batch-sketch-preview.md)、[计算双孔板参数](design/plan-plate.md)。离线检查不能证明模型可在 CAD 中生成。
- Y25 已加入[引用类型报告与宿主写前文本守卫](design/batch-write-guard.md)，不扩展引用字段或建模组合；Windows 原生专项未运行，不增加菜单覆盖。
- v0.5.0 后续开发已接通[前视混合轮廓与引用拉伸](design/batch-mixed.md)。SDK 用两批互补圆弧合并成实体，再联动修改孔距和孔径。CLI 用三点弧和两个偏置异径孔核对另一种外形。两件均独立只读重开。MCP 已验证离线检查。
- [多外环草图](verification/disjoint-loops.md)已通过三个入口创建与 SDK 独立重开。[按材料区拉伸](verification/profile-extrusion.md)从一张草图选择一个外环和它的内圆。已验证改径后重新查询区域、孔归属和邻区不变。这些操作仍需调用方分步执行，计划内引用刷新待实现。
- [双实体放样](verification/parametric-diagnostics.md)已实测三个平行单圆截面、一条引导线和唯一作用目标。接口最多接受八个截面，四至八截面尚未原生实测。多目标、原位换目标和失效范围修复仍待验证。
- [隔离试改](verification/variable-preview.md)已验证同路径换件与异路径拒绝、未换件时单次应用。当前仅处理已保存且干净的单配置零件。

## S14 扫描切除

[S14 两段相切扫描切除](design/tangent-sweep-cut.md)已在原生 x64 Windows 上用公开 SDK 创建并保存，独立进程重开核对定义、实体范围和几何。仅支持固定单实体、R3 圆和直线接 R30 相切圆弧。出口按 128 点检查，最大设计径向偏差限 3 µm。任意路径和多实体未开放。

## R13 旋转切除

[R13 旋转切除](design/revcut-candidate.md)限已保存的单圆柱和固定构造轴、矩形轮廓及 90° 角度。公开 SDK 在原生 x64 Windows 上完成创建，包含 30 条射线和 150 个位置的材料核对。全局集合差和实体故障分类仍待验证。

## 已验证 · P7 偏置面

[P7 原生专项](design/reference-planes-p7.md)已验证固定 Top +Y 30 mm 面、两张指定圆草图和独立宿主只读重开。任意偏距及放样输入仍待验证。

## 如何更新

每次扩大范围时，记录输入限制、拒绝案例及对应提交。分别记录 CLI、SDK、MCP 的 Windows 实测、保存重开和 CI 结果，合并时更新本页及专项记录。发版单独安排。

## 对照 SOLIDWORKS 2025 的「插入 → 特征」

下表以简体中文界面展开的「特征」子菜单为范围，排除“自定义菜单”。共 31 项，其中 4 项有不依赖指定源文件的公开原生创建操作。按菜单名计数，每项最多一次。即使几何相同，生成其他类型的特征也不计入。此数字不能用于估算全部 SOLIDWORKS 功能的完成度。

| 菜单项 | 项数 | SWCLI 操作及限制 |
| --- | ---: | --- |
| 圆角 | 1 | [`feature.fillet`](design/edge-fillet-creation.md) 支持单实体、单配置零件上的一条指定边，恒定半径。 |
| 倒角 | 1 | [`feature.chamfer`](design/edge-chamfer-creation.md) 支持指定长方体的一条竖边，等距 2 mm 或 2.54 mm、45°。 |
| 抽壳 | 1 | [`feature.shell`](../src/swcli/hosts/windows_shell_geometry.py) 支持 40 × 30 × 10 mm 长方体，顶面开口，向内 2 mm。 |
| 简单直孔 | 1 | [`feature.simple-hole`](design/simple-hole-candidate.md) 在指定单实体上创建直径 6 mm 贯穿孔。 |
| 异型孔向导、高级孔、螺纹线、螺柱向导 | 4 | 未开放这些特征的创建。圆草图搭配 `feature.cut-extrude` 可形成直孔，特征树记录为拉伸切除。 |
| 拔模、筋、缩放比例、圆顶、自由形、变形、压凹、弯曲、包覆 | 9 | 未开放。工程图视图比例只改变图纸上的投影，不缩放实体。 |
| 型腔、连接重组、组合、相交、分割、移动/复制、删除/保留实体 | 7 | 组合相减仅允许指定双盒源文件，单列且不计入。装配组件位姿操作不能代替零件内部的实体移动。 |
| 转换为网格实体、导入网格实体的线段、将网格转换为标准、3D 纹理 | 4 | 未开放。网格文件导出另计。 |
| 输入的、保存实体、生成装配体 | 3 | 未开放这三个特征入口。普通打开、另存或向装配添加组件另计。 |
