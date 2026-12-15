# SWCLI 进度与交接

[协作约定](../AGENTS.md) · [三批建模路线](modeling-roadmap.zh-CN.md) · [插入菜单](insert-menu.zh-CN.md) · [Windows 验收入口](verification/main-acceptance.md)

## 2026-12-15 T18 抽壳编辑

[固定抽壳编辑](design/shell-edit-t18.md) 候选仅支持本会话生成的 2 mm 抽壳单次改到 3 mm。整合时增加标准模板前缀、配置表和方程校验。a03260ad 的 SDK 写入与保存通过，独立只读重开在选择访问后更新戳从 157 变成 159，原判据拒绝。分支 `codex/t18-explicit-verify-1215` 新增 `feature.verify-shell-opening`，仅允许临时回滚和释放各推进一戳，被动 `feature.inspect-shell` 在访问前拒绝。60 项抽壳测试、38 项相关合同和 SDK 测试、严格类型与 54 项类型拒绝通过。旧原件没有访问中的戳值，原失败保留。54075c78 在原生 x64 Windows 工作站以独立 SDK 只读重开原保存件，实测 157→158→159、11 面、原开口核验、旧句柄失效及文件摘要不变，各进程正常退出。仅补证 SDK 读取，未重复编辑或验证 CLI、MCP。

## J23 距离配合改值

[固定距离配合](verification/assembly-distance-edit-candidate.md) 2026-12-15，dd9adb1f 在 Windows ARM64 客体上通过 SDK 将同源双实例距离配合从 7.5 改至 10 mm，并保存。私有脚本在关闭前误取文档字段，写入任务退出 1，测试 CAD 和 daemon 强制清理。独立只读重开确认原端点位置、同侧间距、求解值与两个实例的位姿，读端自然退出 0。跨进程持久引用身份、自由度、CLI 与 MCP 仍待核验。

## 2026-12-15 M15 与 K20 联合验证

M15 18a7410f 分别核对根特征和完整子树。SDK 原生将镜像种子从 4 mm 改至 6 mm，几何、树和保存通过。保存后私有脚本误取圆角接口，原任务失败，测试 CAD 和 daemon 强制退出。新宿主 SDK 只读重开通过，两个孔深均为 6 mm，10 个面、体积、质心与根树一致，文件摘要不变，读端全部自然退出 0。未另证跨进程定义身份，未验证 6→4 mm 和 CLI/MCP 写入。与 K20 联合专项 250 项、SDK 生成和 48 项类型拒绝检查通过。

## 2026-12-15 X24 装配偏心位姿

[固定偏心 X 轴候选](design/assembly-pose-eccentric.md) 8eea8eda 的[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49172114383) 通过。首次工作站运行在健康检查后被验收脚本误拒，未创建样件。现按健康协议验证工作进程、恢复状态和指定 CAD 身份，保留建模结果检查。[Windows 专项](verification/pose-eccentric.md) 2026-12-15，a2633fc0 在原生 Windows x64 工作站通过 SDK 单次移动、保存及独立进程只读重开。两组件的姿态矩阵与空配合检查通过，保存件摘要不变，两轮自然退出 0。五点核验在运行时执行，未单独留存五个原始点值。跨进程原持久引用、CLI 和 MCP 待测。

## 2026-12-15 K20 三孔板

原生区域 IsSame 返回 2，改为仅在同一组区域上核对规范 COM 身份。区域直线的参数区间以中心对称，但 Evaluate2(0) 位于端点。按实际求值点定位参数后，2a053a2c 单次 SDK 创建、观察和保存通过，7 段、4 环、4 区域、9 面、3 贯通孔。独立新宿主只读重开，几何和健康检查通过，源和副本摘要一致，两轮全部自然退出 0。此前失败件均未拉伸或保存，强制退出记录保留。CLI、MCP 未实测。

## 2026-12-15 A12 编辑候选

[固定线性阵列编辑](design/linear-pattern-edit-a12.md) 7fa4d75 的 SDK 显式核验在原 8 mm 只读副本验证三角色，更新戳 150→152，SHA 不变。新编辑候选分离租约内的选择访问和被动查询，编辑前后重新核对方向、种子和几何。876a1cd SDK 原阵列 8→10 mm 编辑与保存完成，原生 setter、提交、重建及错误检查各一次。原脚本误拒请求边界序号 0，CAD 和 daemon 自然退出 0，验收任务退出 1。修正边界判定后 SDK 单路原日志离线重放通过，保留原失败。独立 SDK 只读重开 10 mm 件通过，原阵列、种子和方向边均双向匹配，孔心 0/10/20 mm，孔底 z=4 mm，更新戳 158→160，文件哈希不变。CLI 与 MCP 改距未实测。

联合提交 0775ee79 的 A12、C16、H8 共 168 项专项通过，SDK 严格类型及 48 个拒绝用例通过。K20 单独排查，未合入。

## 2026-12-15 验收调度

普通 CI 与 Windows 专项并行，按改动影响补测，兼容改动共用一轮主线完整回归。详见[协作约定](../AGENTS.md)。本次不发版。

## 2026-12-15 普通 STEP 导出与批处理

- [零件导出 a852472e](https://github.com/YJBeetle/SWCLI/actions/runs/49360426277) 分支 CI 通过。仅已保存且未修改的 SLDPRT 严格导出普通 STEP/STP 时可显式接受重建值 1。保留默认行为、原值回执和导出后检查。候选本地 234 项通过。MacSW 上四个零件副本在默认策略下拒绝，启用选项后保存错误和警告均为 0。外部引用从 176 mm 改至 177 mm 后派生件待保存，仍拒绝。该例不能证明所有外部更新都能检出。Windows 实测默认拒绝、启用后 STEP/STP 导出通过，原件不变。修改件、装配和图纸均拒绝。两轮夹具退出 1，分别因属性初始化失败和图纸先返回 UnsupportedExportFormat，与预期错误码不同。
- [Y25 引用与写前检查](design/batch-write-guard.md)（ecd75d68）默认保持原输出，按需报告引用类型。引用链写入在 Set2 或判定无需修改前拒绝非文本、缓存、链接或不可读目标。定向测试通过，Windows 写入和独立重开另行验证。
- [Z26 数值预检](verification/batch-numeric-preflight.md)（0082f125）在首个请求前检查原始 JSON 浮点精度、坐标范围、单位换算归零、圆弧包络和解析退化。已解码的输入不追溯原始数字。此项不新增 CAD 能力。

[主线完整回归](https://github.com/YJBeetle/SWCLI/actions/runs/49362443841) 覆盖 3c4763f9，Windows 原件 58 阶段通过，0 失败，跳过两项单位专项，无清理错误。已核对归档与分发包摘要。Y25、Z26 已清理远端分支，part-rebuild 检出仍有占用。

## 2026-12-15 简单孔与圆周阵列

[联合分支 35695fdf 普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49444740367) 的 Windows Python 3.9、3.14 和打包通过。本地 110 项专项与 48 个 SDK 类型拒绝用例通过。该批未引入 K20、A12。

- [C16 圆周阵列](design/circular-pattern-c16.md) 新增 25° 三实例，保留 30° 三实例和 45° 两实例。候选 4818913f 普通 CI 通过。验收脚本 14d319e7 修正失败回执丢失写入状态，SDK 新建、保存、重开核孔心和体积通过，两个宿主均自然退出。重开定义、孔底和跨进程轴身份需单独取证。

## 其余原生验证

H8 `ffd09b1b` 在 Windows ARM64 客体、AMD64 进程下已通过 SDK、CLI、MCP stdio 单次创建及 SDK 保存与独立重开。被动查询返回作用域数量 -1，仍拒绝。[显式作用域入口](design/simple-hole-candidate.md) b07600e 在原保存件副本上经租约核验唯一实体，释放后更新戳 148→150，旧面引用失效，文件哈希不变，所有进程自然退出。

## 2026-12-14 原生验收交接

基线 `bfa9cc75`。Codex 负责整合、复核和清理。Terra 串行使用虚拟机。当前暂停向 Lark 派单，Codex 接回开发、脚本、失败分析和验收调度。复用已交付的分支、原件及 N1 的离线报告，不等待外部回执。SSH 工作站已有交互实例，不接管。GitHub Windows x64 与本机独立执行。未发版。

托盘已合入基线，[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49139066433) 与 [完整回归](https://github.com/YJBeetle/SWCLI/actions/runs/49139068694) 通过。

D11 [产品提交 3f727693 的 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49170423099) 通过。[验收分支](https://github.com/YJBeetle/SWCLI/compare/3f727693...a6777f44) 仅增补临时工作流，集成分支保留基线工作流。参见[三入口验证](../scripts/ci/verify-public-plate-edit.md)。原生专项 wheel 的 SHA-256 为 `b68fc83491a51c1f049b81157854dfaf1b976f749ccfa242da86e6a79fb588aa`。

| 任务 | 已有结果 | 下一步 |
| --- | --- | --- |
| D11 双孔板改深 | a6777f44 的 [Windows x64 专项](https://github.com/YJBeetle/SWCLI/actions/runs/49173162373) 原件核验通过。同一 wheel 运行 5 和 10 mm 各三路，保存重开、负控、CAD 和 daemon 退出 0 | 验收分支完整回归与原件复核通过，已合入 40db70c2。私有脚本早期质心比较失败保留 |
| A12 线性阵列 | b2788c75 在编辑前读定义时戳 150→152。改为被动读取后 [b858e78c](https://github.com/YJBeetle/SWCLI/actions/runs/49176897057) 明确缺失 D1Axis，戳 150。未改值，CAD 自然退出 | 需证明方向边属于该阵列且读取不破坏状态。私有保存件的 8/10 mm 补读不替代公开验收 |
| H8 简单直孔 | 直径 6 mm 的 SketchHole 作用范围为真、自动选择为假、原生范围实体数为 -1 | [7bdf4c4b 普通 CI 通过](https://github.com/YJBeetle/SWCLI/actions/runs/49176396348)，异常计数立即停止。仍需证明唯一作用实体、增厚后贯穿与重开 |
| D9 工程图关联尺寸 | [b8314336 普通 CI 通过](https://github.com/YJBeetle/SWCLI/actions/runs/49174735193)，28 项复跑通过，wheel 230 文件一致。只读预检已接线，创建固定拒绝 | 核实视图、选择标记和附着身份后才实现创建，再验证源边变化、干扰边、移动视图和独立重开 |

D11 [整合分支 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49184605566) 通过。整合提交与验收分支的 D11 源码、专项脚本和测试逐字节一致。主线 40db70c2 的[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49226764773) 和[完整原生回归](https://github.com/YJBeetle/SWCLI/actions/runs/49226771813) 均已通过。主线完整归档共 618 项，SHA-256 为 `c6012583a53e01a9a219706f437ee440b9902cfd0aeaf194c2da40430c7f9c48`，摘要、CRC 和业务回执复核通过。保留 `codex/d11-x64-1214` 的独立专项验收入口。未发版。

## P7 · 已合入 4284a664，未发版

Top 沿 +Y 偏置 30 mm、原点半径 5 mm 圆、支撑检查和保存快照引用已通过 [Windows 六阶段专项](design/reference-planes-p7.md)。MCP 为 DaemonBridge。早期失败归档保留。[主线普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49184330823) 和 [完整回归](https://github.com/YJBeetle/SWCLI/actions/runs/49184400130) 均通过，完整归档摘要、CRC 和业务回执已复核。

## 2026-12-15 镜像模板核验

原候选在实测标准模板的 12 类树项上提前拒绝。新增严格匹配 27 项原生模板前缀及固定建模后缀，复用简单孔的设计表、方程数及配置表身份检查。159 项专项通过。随后在 18a7410f 区分根和子树，实测结果见本页顶部。

## M15 · 镜像 seed 动态传播候选（2026-12-15）

aeb615f6 在 Windows ARM64 客体、AMD64 应用上创建 4 mm 镜像件，改深前因模板不匹配拒绝，未调用深度 setter、未保存，监督程序强制清场。现分别校验根节点和包含子项的遍历结果，复核身份、方程、设计表与配置表子项。以此次实际 23 项根节点序列补充回归，67 项镜像测试通过。新候选的 Windows 动态传播仍待实测。

基于 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，独立分支 `codex/astra-m15-1214` 实现受限 `feature.set-mirror-seed-depth`，CLI / SDK / MCP 共用精确 seed、镜像、更新戳与租约合同，只允许指定两孔镜像 4→6→4 mm。见[产品范围、拒绝与 Windows 三路专项](design/mirror-seed-depth.md)。未使用原生环境，**不记为原生通过或菜单覆盖增加**。Codex 负责原生调度、独立复核、整合和唯一清理；候选不合 main、不发版、不改工作流。

本地 M15/专项/旧镜像与深度目标集 107 项通过，SDK 生成一致性、严格类型及 46 项消费者拒绝检查通过；全量便携回归与普通 CI 在交接时另记完整 SHA 和终态。原生定义形态、释放/恢复、动态传播、独立只读重开和自然退出仍待专项；未知行为严格拒绝，不以离线或几何相同代替原生身份和传播证据。

## Windows 托盘专项

候选 `d702b97a58263ddd605b092fcc9b5b9d1121d1ac` 基于 `6ee71244`，由主导者负责整合和清理。[普通 CI #986](https://github.com/YJBeetle/SWCLI/actions/runs/49133973550) 通过。本地 4,417 项中 37 项跳过，其余通过。CLI 和 MCP 保持显式附加。

Windows ARM64 虚拟机使用 x64 Python 和 SOLIDWORKS 2025。实测 `desktop_main()`、通知区图标、本机 TCP 服务和 COM worker。托盘从已连接变为已断开，确认重连后恢复已连接。停止服务后共享宿主仍存活。两个测试宿主和桌面进程均自然退出 0。另测初次取消和重连取消均未附加。测试模拟确认框返回值，直接触发控制器，未验证鼠标点击。旧文档在断开前已关闭，重连后旧 ID 不可用的原因未单独隔离。

- 测试 wheel SHA-256 为 `800058744aa6f562bda10fff61a36f65eb05615cd0e1a5adaf7bdf33c4d1c239`，227 个产品文件与提交一致。
- 私有原始记录 `tray-desktop-r4-complete.zip` SHA-256 为 `9424a1f5aa98610c087140e8e603111afe02b6ff0cb9542f51a9e2155fa7fbad`。第一轮桌面画面停滞，测试托盘进程被强制停止。后续修正测试脚本的子进程重复建目录及观察器初始化竞态，保留各轮原件。

## 2026-12-14 · 主线交接

独立右视图比例已合入 `6ee71244c44ef2b806e59128dade597d498a8e90`。[候选 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49125180606)、[Windows 专项和完整回归](https://github.com/YJBeetle/SWCLI/actions/runs/49121007476)及[主线普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49129913243)通过。主线另有[完整回归](https://github.com/YJBeetle/SWCLI/actions/runs/49129932857)。

下表是 Windows ARM64 上运行 x64 SOLIDWORKS 的私有观察。仅用于后续实现和排障，不增加公开菜单覆盖。

| 编号 | 观察 | 下一步 |
| --- | --- | --- |
| P7 | +Y 偏置 30 mm、放样和保存通过。只读新进程可解析两个旧引用。未取得选择访问权时 Profiles 返回空，读取阶段强制清场。 | 核实截面读取和访问释放，重验支撑、物性与退出。 |
| H8 | 单次 SimpleHole2 创建 SketchHole，直径 6 mm。传入 UseFeatScope=false，读回 FeatureScope=true，未保存。 | 核实单实体范围语义，再验证贯穿和重开。 |
| A12 | 已保存 8 mm 基线，目标改值前替换报告文件遇到 WinError 5，CAD 自然退出 0，未进入独立读取。 | 排查日志访问冲突。 |
| D11 | 私有探针拒绝非法深度。1→5 mm 改深和重建成功，体积 3717.256661 mm³。探针期望顶层 after_depth_mm，实际值在 definition_after.depth_mm，未保存或重开。 | 单独核实一次性绑定和公开入口，再验证保存、重开。 |

## 2026-12-13 · 前一轮记录

本轮由 Codex 统筹，外部交付由 Codex 独立复核。当前不发版，不更新 DockerSW 或 MacSW 指针。此页记录核对时的状态，接手时请核实最新 main 与各运行结果。

上一轮基线 [f519ba66](https://github.com/YJBeetle/SWCLI/commit/f519ba660251e882728b3fa232e3d46c10efd54f) 的[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49100894582) 已通过。第一批的三个公开方向与一项反向同心只读试验完成。第二批已能在指定样件上改深、改节距、移动视图和更新组件位姿。第三批已有批处理引用与离线计划检查。具体限制见路线页。

| 事项与负责人 | 已核证据 | 下一步 |
| --- | --- | --- |
| 双线草图水平驱动长度 · 草图组，Codex 复核 | 产品 a62e364e [普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49112026893) 通过。验收头 8928d59d [Windows](https://github.com/YJBeetle/SWCLI/actions/runs/49111975895) 通过。三路各自改至 11 mm，拒绝过期和重复修改，只读重开通过。 | 已完成独立回放和负控。注意测试宿主临时调整提示偏好，产品遇到启用的提示会拒绝。 |
| 独立右视图比例 · 工程图组，Codex 复核 | 产品 0584c188 [普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49111931408) 通过。[首次预检](https://github.com/YJBeetle/SWCLI/actions/runs/49111848543) 在 CAD 启动前因 Python 3.12 被拒绝。[重新验收](https://github.com/YJBeetle/SWCLI/actions/runs/49121007476) 在专用分支 da353b3b 显式选用 3.14 x64。 | 专项通过。三路各写一次，图纸保持 2:1、视图改为独立 1:1，独立重开通过。两端均自然退出 0。 |
| 扫描路径说明 · Astra 开发，Codex 复核 | [26b7c1fa 普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49120927654) 通过。补齐 30、40 mm 直线与指定四分之一圆弧说明。 | 仅修正能力发现文案及回归，未扩大原生支持。 |
| 集成 · Codex | 线长与扫描说明已合入 [83d293e](https://github.com/YJBeetle/SWCLI/actions/runs/49122892634)。独立右视图比例的[原生证据](design/drawing-view-public.md)另列。临时工作流不进入主线。 | 该次主线 CI 已通过，协作文档、线长开发与集成、扫描说明共四条候选分支已归档清理。 |

## 离线验收准备

Codex 已将 P7 偏置基准面与放样输入、H8 原生简单直孔分别派给两个 Lark 独立主对话，禁止再转派。本轮共派出 20 个独立主对话，20 份离线交付已在隔离副本复跑通过，均限于离线判据、合成反例及验证计划。各自按编号交回，逐项区分已派发、已复核和已原生验证。

| 方向 | 任务编号及范围 |
| --- | --- |
| 特征与实体 | P7 偏置基准面、H8 简单直孔、B10 布尔差、D11 双孔板改深、A12 线性阵列编辑 |
| 切除与修饰 | R13 旋转切除、S14 扫描切除、M15 镜像、C16 圆周阵列、F17 圆角、T18 抽壳 |
| 草图与工程图 | G19 几何约束、K20 多轮廓、D9 关联尺寸、V21 投影视图、E22 图纸编辑 |
| 装配与自动化 | J23 距离配合、X24 位姿、Y25 批处理引用、Z26 参数预检 |

接手先核对对应编号的交付物，复跑正反例，再安排 Windows 验证。合成样例通过不能计入菜单覆盖。

## 如何接手

1. 确认工作目录是 SWCLI，执行 `git status -sb`、`git rev-parse HEAD`、`git worktree list`。检查 origin 是否指向预期仓库，隔离克隆可能只指向本地。按任务权限核对远端 main、在跑的 Actions 和其他协作者认领范围。
2. 在装有开发依赖的隔离环境中运行针对性测试。类 Unix 环境可用 `PYTHONPATH=src:tests python -B -m unittest discover -s tests` 和 `python -IB scripts/ci/verify-sdk-types.py`。记录跳过项。原生验收另行核对宿主和输入。
3. 任务交接按下面的格式更新对应行或专项记录。附原件摘要、验证脚本或可复核的运行链接。若仍在等待，注明要看的运行和判定条件。合并后以已落地主线的提交替换候选状态，旧过程交给 Git 历史或专项页保存。

```text
日期 / 任务 / 负责人 / 状态
基线、候选及验收 SHA / 涉及文件 / 其他人不要同时写入的范围
已验证范围、拒绝案例 / 未跑项 / CI、原生证据、首错与清理状态
下一步及完成判据 / 资源占用或已交还 / 合并、归档、清理和发布状态
```

## 待验证的建模扩展

以下为静态审查结论。实现前核对所列约束，尚未取得新增范围的原生通过记录。

- **双孔板改深**。现有[写前检查与重建后复核](../src/swcli/hosts/windows_feature_depth_edits.py)都限定 1→10 mm。下一步从同一 1 mm 源件增加一个经验证的目标值，保留单次编辑和生成件身份绑定。写前、重建后、结果和保存重开要使用一致的目标值。反例应包含相同形状的外来件和第二次编辑。
- **偏置基准面与放样**。现有[持久引用](../src/swcli/topology_references.py)只接受面和边。先在隔离样件中验证基准面自身的身份、偏距、法向和草图归属，再决定如何开放创建。验证同名同位的不同面、删除重建、跨文档与配置、新进程重开的行为。单凭坐标一致不能复用旧引用。
- **原生简单直孔**。从单孔样件入手，核实原生孔类型和专用参数，保存后重开检查特征树、直径、孔位与贯穿。圆形拉伸切除作为反例。
- **关联尺寸标注**。先验证视图、几何目标及纸面坐标的对应。移动视图或修改源件后须能验证关联仍然成立，不能只比较显示文字。
- **多实体布尔差**。首先区分主实体和工具实体，拒绝反选和失效引用。创建后检查消耗关系、体积差、拓扑变化和保存重开，再考虑续编。

建议先做能打通放样输入的偏置基准面，其次是简单直孔与关联尺寸。布尔差需要补齐多实体写入身份和重建后的重新识别。各项可并行做独立验证。
