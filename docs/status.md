# SWCLI 进度与交接

[协作约定](../AGENTS.md) · [三批建模路线](modeling-roadmap.zh-CN.md) · [历史与验收索引](roadmap-history.md#建模里程碑与验收索引) · [插入菜单](insert-menu.zh-CN.md) · [Windows 验收入口](verification/main-acceptance.md)

## 非末端移动面、装配草图驱动与求交顺序

开发版未发布，公开操作数仍为 236。原生专项采用 Windows SOLIDWORKS 2025 SP5 合成件。CLI 和 MCP 本轮为离线验证。

- [移动面](verification/move-face-130.md#开发版的单草图例外)在 `8912f748`（wheel `faba6193097a…`）上通过公开 SDK 改偏移、显式保存及独立重开。仅新增一个独立 Front 中心矩形的限定场景。首个只读夹具失败已保留，未重复写入。
- [装配方程](verification/equation-edit.md#同一装配草图的驱动与重测)复用 `5e3f192c`（wheel `90659d7ba652…`）公开 SDK 设置和读取方程。私有原生改径、重建和独立重测六段，闭合与总长通过。
- [体积差异](verification/volume-diff.md#公开-sdk-反序复核)在 `8912f748` 核验超量来源，`19ee9d79`（wheel `933845937764…`）核验指定顺序差值的通过与拒绝。保留解析超差，未采用缩放或替换读数。
- 本地整合专项 176 项通过。此次实机共 12 份归档，其中 11 轮通过，1 轮夹具失败。

## 完整引用、圆角边集合和方程联动

[v0.7.0 范围核对](verification/scope-070.md)列出相对 v0.6.1 的变化，尚未发布。Windows SOLIDWORKS 2025 SP5 合成件专项如下。CLI、MCP 本轮仅做离线测试。

- `0e07b5dc`（wheel `9e7b5fa353e6…`）公开 SDK [完整拓扑快照](verification/entity-counts.md#独立进程重开-2048-面台阶件)实测 2048 面、6045 边，独立重开后一一对应。另验证[三边圆角追加第四边并改径](design/fillet-edges.md)，独立重开后四条原引用、半径和体积通过。
- `5e3f192c`（wheel `90659d7ba652…`）公开 SDK [方程写入](verification/equation-edit.md)分别覆盖零件、六段长度对照和含一个固定组件的装配。驱动尺寸修改及固定组件原始引用复查使用私有原生程序。
- `6c151874` 修复客户端将非全局行按全局变量解析的问题，保留完整方程表差异检查。修复前已复现，修复后 23 项专项通过。上述实机专项早于这项回执修复。
- [非末端移动面](verification/move-face-130.md#移动面后追加独立草图)公开 SDK 在写前拒绝，独立原生对照仅作试改，未保存。
- 普通分支 CI #1465、#1466 通过。本地全套运行 7945 项，跳过 41 项，其余通过。

## 方程编辑、孔口联动、曲面投影与体积诊断

基线 `85566931`，开发版未发布。Windows SOLIDWORKS 2025 SP5 合成件实测。
公开操作 236 项，直接 CLI 224 项。CLI 和 MCP 本轮验证限于离线测试。
各阶段单独构建，表中为实际使用的提交和 wheel 摘要前缀。

| 场景 | 提交 | wheel | 实测范围 |
| --- | --- | --- | --- |
| [曲面投影](verification/entity-counts.md#三点有限重投影) | `9dd89e23` | `ea9c6197a547` | SDK 三点投影，较小限值和共边点拒绝 |
| [孔口联动](verification/loft-edit-130.md#贯穿孔的单端圆角与倒角) | `aafa0e91` | `a5c3e7e37d0d` | 双配置 SDK 替换两端截面，私有原生只读重开 |
| [方程](verification/equation-edit.md) | `5e3f192c` | `90659d7ba652` | SDK 活动装配中读取、替换独立全局变量表达式、显式保存、独立重开 |
| [体积差异](verification/volume-diff.md#公开-sdk-读数与拒绝复核) | `5e3f192c` | `90659d7ba652` | SDK 双侧超量诊断、分离和偏移读数。部分重叠解析超差仍未解决 |

分支普通 CI #1461、#1462 通过。本地隔离环境 7942 项，跳过 41 项，其余通过。早期两次本地运行分别受沙箱回环限制和测试子进程导入路径影响，未用作通过证据。

## 组合种子、多配置下游特征与曲面重定位

开发版，未发布。基线 `f1e61224`。Windows SOLIDWORKS 2025 SP5 使用合成件。
各行记录实际验证的提交和 wheel 摘要前缀。CLI 和 MCP 本轮仅做离线测试。

| 范围 | 提交 | wheel | 实机覆盖 |
| --- | --- | --- | --- |
| [曲面重定位](verification/entity-counts.md#局部形变后显式重定位) | `f9be3071` | `dc665cf8b25e` | 公开 SDK 只读，形变和恢复双向唯一匹配，默认拒绝与偏移点拒绝 |
| [组合阵列](verification/radial-pattern.md#多边形孔与长圆槽) | `05c1378c` | `2da118f9de5a` | 公开 SDK 三角孔、长圆槽分别与放样切除组合，创建、保存、独立只读重开 |
| [双配置下游贯穿孔](verification/loft-edit-130.md#双配置放样下游贯穿孔) | `8a33ad8a` | `fb7cf609ec80` | 公开 SDK 首尾截面替换、引导线增减，逐配置核对阵列和中心孔 |

本地套件 7910 项，跳过 41 项，其余通过。分支普通 CI #1457、#1458 通过。

## 组合阵列公开写入、放样联动与局部形变诊断

开发版，未发布。Windows SOLIDWORKS 2025 SP5 自建零件。CLI 和 MCP 本轮仅做离线合同与转发测试。
以下列出各阶段实际使用的产品提交和 wheel 摘要前缀。

| 范围 | 提交 | wheel | 实机覆盖 |
| --- | --- | --- | --- |
| [非圆组合阵列](verification/radial-pattern.md#非圆组合阵列公开接口) | `7e666b7f` | `5a7d2a5c5760` | 公开 SDK 创建、保存、独立只读重开及几何复测 |
| [多截面与下游阵列](verification/loft-edit-130.md#双配置多截面与下游四实例阵列) | `159445ee` | `315584d23793` | 公开 SDK 双配置三次编辑，独立私有原生只读重开 |
| [局部形变](verification/entity-counts.md#局部形变与引用追溯) | `2e7e8caf` | `59877590c5fa` | 公开 SDK 正反核对主曲率变化，旧点离面拒绝，不自动换绑 |

## 样条面追溯、双配置多截面和非圆切除组合

开发版，未发布。Windows SOLIDWORKS 2025 SP5 分阶段验证，使用自建样件。
517 项集成定向测试通过。下表列每项实际验证的提交与 wheel SHA-256 前缀，CLI 与 MCP 仅离线检查。

| 范围 | 提交 | wheel | 实机覆盖 |
| --- | --- | --- | --- |
| [双向弯曲的样条面](verification/entity-counts.md#双向弯曲的样条面) | `c348111e` | `e10f593d49d6` | SDK 只读采集、分裂、合并和拒绝对照 |
| [双配置多截面](verification/loft-edit-130.md#同时替换首尾截面与分步增减引导线) | `16f07817` | `eac46f607150` | SDK 原位替换首尾截面、引导线 2 → 4 → 2，独立原生只读重开 |
| [非圆组合阵列](verification/radial-pattern.md#非圆贯穿切除与放样切除共同阵列) | `a048ab15` | `5a4ab1ec01a4` | 内部原生试验，矩形孔和放样切除共同阵列及独立重开 |

## 截面替换联动、三种孔口阵列和双向曲率

开发提交 `163a2f88439b278f2e33fba1832610eb55dae288`，未发布。502 项定向测试通过。
Windows SOLIDWORKS 2025 SP5 三项共用 wheel，SHA-256 为
`c1aa4bb1fac5fac8585f400379c4accbf29659f96e6f31c83c1a67b3d0763f41`。
最终五轮专项正常退出，制样及早期夹具失败分开记录。CLI、MCP 仅离线检查。

- [双配置替换截面](verification/loft-edit-130.md#双配置替换截面与阵列联动)经公开 SDK 编辑、保存后以独立原生脚本验证两配置各四个位置。
- [三种孔口共同阵列](verification/radial-pattern.md#显式指定孔口所属切除)经公开 SDK 创建和独立只读重开。
- [圆环面分裂与合并](verification/entity-counts.md#两个方向的主曲率追溯)经公开 SDK 只读验证，单向弯曲面作为拒绝对照。

## 双配置下游重建、混合孔口阵列和曲面追溯

开发提交 `90a413f52ef33b99a383000a79d413412a7be6d1`，未发布。Windows SOLIDWORKS 2025 SP5
共三次制样、五轮专项，均正常退出。集成后 484 项定向测试通过。CLI 与 MCP 仅离线验证。
三项使用同一 wheel，SHA-256 `5c541c6bf6ca46339d944492b656efc85854c303301a3158658787c7fcbaa788`。

- 公开 SDK [双配置放样编辑](verification/loft-edit-130.md#双配置放样的下游阵列核验)前后逐实例核对下游圆周阵列，保存后以独立原生脚本只读复核。
- 公开 SDK [混合种子阵列](verification/radial-pattern.md#孔口圆角和倒角混合阵列)创建和独立重开通过，两个贯穿切除分别带不同孔口处理。
- 公开 SDK [曲面采样追溯](verification/entity-counts.md#曲面采样追溯)只读复核两个保存版本，记录两侧法向、缺口距离、面积和原生引用命中。仅作局部采样判断。

## 双配置截面替换、圆角阵列与面追溯

开发版，未发布。Windows SOLIDWORKS 2025 SP5 合成件两次制样及五轮专项均正常退出，无强制清理。集成后 447 项定向测试通过。CLI 和 MCP 仅离线验证。

- `d978c980` 通过公开 SDK [等量替换截面](verification/loft-edit-130.md#双配置等量替换截面)并保存，独立原生脚本只读复查两个配置。[贯穿切除与孔口圆角](verification/radial-pattern.md#贯穿切除与孔口圆角)通过公开 SDK 创建和独立重开核验，另一个孔不参与阵列。
- `dbe749d2` 在同一路径的两个保存版本上通过公开 SDK [见证点只读追溯](verification/entity-counts.md#见证点只读追溯)。矩形面分裂、合并和边界拒绝均符合预期。两次构建的 wheel SHA-256 分别为 `0c0ea57421a160ef0459c423a90fc50b9a80efbaf1178733f173b4caf8d8b09e` 和 `30a8860c77c83d7b3e82684992a1b7fb0cb605f0c041f042dd469c66b18dfdae`。

## 放样增补、组合阵列和分裂合并追溯

开发版 `0b0ce2d8`，未发布。Windows SOLIDWORKS 2025 SP5 合成件五轮正常退出。413 项定向测试通过。CLI 与 MCP 仅离线验证。

- [双配置按序增补](verification/loft-edit-130.md#双配置按序增补)由公开 SDK 将两条引导线恢复至四条并保存。独立私有原生脚本只读重开，两个配置各自核对。
- [双切除与一个关联倒角](verification/radial-pattern.md#双切除与一个关联倒角)由公开 SDK 创建及独立重开核验。两组 14 个孔，仅指定组有 7 个锥面。
- [切槽分裂与删除合并](verification/entity-counts.md#切槽分裂与删除合并的原生引用)为私有实测。原引用仅指向一片，合并后两条引用均指向恢复面。保留完整拓扑比较的拒绝行为。

## 双配置放样、关联倒角阵列和大件引用诊断

开发版，未发布。Windows SOLIDWORKS 2025 SP5 合成件验证，401 项定向测试通过。CLI、MCP 仅离线验证。

- `f8b48d3a` [公开 SDK 编辑双配置放样](verification/loft-edit-130.md#双配置公开-sdk-编辑与独立重开)并保存，独立原生脚本只读重开。首次跨配置身份检查失败记录保留。
- `41fe0eef` [切除和倒角组合阵列](verification/radial-pattern.md#公开-sdk-倒角组合阵列)公开 SDK 创建、保存和重开核验通过。
- `a9e43b9b` [大件引用诊断](verification/entity-counts.md#成员减少与引用冲突)实测面数减少拒绝。多对一只作离线验证，未确认分裂或合并谱系。

## 前轮新增面边重定位与两项原生试验

基于 `d46cfa98`，尚未发版。Windows SOLIDWORKS 2025 SP5 均使用合成件副本。

- `ede9cdcc` 公开 SDK [局部新增面边后重定位](verification/entity-counts.md#局部新增面边后的引用重定位)保留原 6 面和 8 边，另列新增 18 面和 36 边。默认严格比较拒绝。整合时增加失败回执拒绝部分映射的离线测试，CLI 和 MCP 仅作离线验证。
- `ea3f1308` 私有[双配置放样试验](verification/loft-edit-130.md#双配置影响范围试验)确认原配置修改会影响另一配置。第二配置先强制重建后完成核验并保存，独立只读重开通过。首次实体匹配失败保留，当时公开编辑仍限单配置。
- `db46c749` 私有[切除与倒角种子](verification/radial-pattern.md#切除与倒角的组合实测)完成 7 位置整周阵列、保存及独立重开，当时未开放倒角种子。

Python 3.9 和 3.14 各通过 472 项定向测试。

## 混合种子创建、放样下游和四实体重排

基于 `7a64b670` 的开发版，尚未发版。Windows SOLIDWORKS 2025 SP5 使用合成件验证。

- `769c1b87` 公开 SDK 已能[显式加入一个简单孔](verification/radial-pattern.md#公开-sdk-混合创建及重开)。两个贯穿切除加一个简单孔，7 个位置，创建并保存，独立只读重开核对全部 21 孔。CLI 和 MCP 仅离线验证。
- `e7a054f6` 公开 SDK 将[带四实例阵列的放样切除](verification/loft-edit-130.md#带下游圆周阵列的专项入口)从四条引导线改为两条。独立 SDK 重开确认两条实际引用。阵列制样和重开时的 16 个槽壁检查使用私有原生脚本。
- `7a64b670` 公开 SDK [四个同形实体重开](verification/entity-counts.md#四实体放样面重排)实测顺序改变，按对应关系核对全部 92 面和 168 边。回归脚本增加同数量错绑拒绝。

Python 3.9 和 3.14 各通过 451 项整合定向测试。以下为前一批的历史范围。

## 曲面快照、引导线增减与混合阵列

基于 `4d2e223e` 的开发版，尚未发版。SOLIDWORKS 2025 SP5 实测如下。

- [完整拓扑](verification/entity-counts.md#曲面件的完整引用重开对照)覆盖锥面、圆角、20 个放样面和百孔板。在同一宿主内关闭重开后，百孔板 106 面、212 边全部匹配。
- [已有放样切除](verification/loft-edit-130.md#增减引导线的原生对照)通过公开 SDK 按序解除两条引导线，再从保存件副本恢复。两个结果各自用新宿主重开核验。
- [混合阵列](verification/radial-pattern.md#已有混合阵列的公开核验)用私有脚本创建，公开 SDK 只读核验两个贯穿切除、一个简单孔及 21 个孔的位置。公开创建仍要求贯穿切除种子。

整合版本在 Python 3.9 和 3.14 各通过 413 项定向测试。原生证据按各自提交记录，未把 SDK 实测扩大到 CLI 或 MCP。

## 大件快照、引导放样与阵列

基于 `2899b4c6`。开发版已用 Windows SOLIDWORKS 2025 SP5 和公开 Python SDK 分别验证以下能力，尚未发版。

- `bc73df50` 的[只读完整快照](verification/entity-counts.md#大件完整拓扑快照)覆盖 762 面、2247 边合成件，同一会话关闭重开后全部比对通过。写入所用的旧引用格式及数量限制不变。
- `fc034826` 的[四引导切除](verification/guided-loft.md#四引导指定实体切除)完成双实体指定目标创建与保存，独立重开确认特征及几何。
- `47796910` 的[两种子阵列](verification/radial-pattern.md#公开-sdk-保留孔实测)在独立只读重开后核对 14 个阵列孔和 1 个保留孔。

整合回归在 Python 3.9 和 3.14 各通过 339 项。组装后只读拓扑路径调整了容量及跟踪标签，放样和阵列验证未重复计作整包回归。

## 曲面与大件局部核验

开发版 `eb97a2a3` 和 `96311b2a` 已在 Windows SDK 验证[球形区域选面、边映射和超限预检](verification/entity-counts.md#球形选区与完整边映射)。[曲面件对照](verification/volume-diff.md#曲面件对照)的 41 个采样通过，放样件部分重叠超差，完全重合时按原限制拒绝。单实体短期 ID 映射仍限面和边各 64。

## 大件体积差异

`1f166242` 在 Windows 上通过公开 SDK 完成 [12 次体积比较和 1 次超限拒绝](verification/volume-diff.md#开发版大件对照)。每件支持 1 至 4 个实体，合计最多 2048 面。两件各 2048 面的副本错位时，净变化为零，新增和移除各约 36131.18 mm³。仅实测平面台阶件，保留完整持久引用、变量预览和隔离试改的原有限制。v0.6.1 正式包仍限 64 面。

## v0.6.1 装配引用与工程图关停

[v0.6.1 已发布](https://github.com/YJBeetle/SWCLI/releases/tag/v0.6.1)。`e0e79517` 通过主线[普通 CI #1418](https://github.com/YJBeetle/SWCLI/actions/runs/52175062635)及[完整 CI #1419](https://github.com/YJBeetle/SWCLI/actions/runs/52175080724)。[标签任务 #1420](https://github.com/YJBeetle/SWCLI/actions/runs/52462412375)复用了 #1419 的安装包、源码包和 25 份原生回执。已核对 5 份公开附件的摘要与来源，两个分发包均与原始产物逐字节一致。

[装配引用](verification/assembly-reference-diagnostics.md)的 Windows 原生对照包括缺件、LFS 指针、冲突标记、还原、主动压缩及嵌套装配。`9609cd9f` 的三实例装配能复现 `matches_request=true` 且 `api_errors=2`。SDK、CLI 入口与 MCP 桥接读取同一会话，整机覆盖不完整，指定组件对已加载。`lost22903` 的清理失败单独保留。分支 CI 发现 SDK 类型标注和 Python 3.9 测试补丁两个问题，分别在 `9609cd9f` 和 `4ac50eee` 修正。

[工程图默认环境对照](verification/drawing-shutdown-215.md#默认设置下的独立对照)在同一工作区复现了直接开图和 SDK 开图后 CAD 退出 1，单独打开零件退出 0。文件未变。用户配置未调整，保留进程退出限制。

## P2 工具与使用体验

`efb42dd9` 的[普通 CI #1412](https://github.com/YJBeetle/SWCLI/actions/runs/52162668542)和[完整 CI #1413](https://github.com/YJBeetle/SWCLI/actions/runs/52162696907)通过。已核对 19 组场景、20 个步骤和 25 份回执。原生回执包 SHA-256 为 `dd0e4161b8929af9f1446ecdde314286c59363a3c153824c71f6804712185188`。该批仍沿用 0.6.0 版本字段，不包含后续装配诊断。P2 的 6 棵开发工作树、6 条本地分支和 4 条远端分支已核对并清理。以下是相对于 [v0.6.0 正式包](https://github.com/YJBeetle/SWCLI/releases/tag/v0.6.0) 的增量。

`7a1d7d5d` 基于 `9adf98f0` 独立整合。新增[离线更新](cli-update.md#离线更新)、[批计划进度与取消](design/batch-progress.md)、[托盘图标恢复](verification/tray-shell-recovery-218.md)、[制图设置对照](design/drafting-audit.md)和[原生 GLB 缺失诊断](verification/glb-shortfall.md)。

原生专项核对了 433 个包内产品文件，候选 wheel SHA-256 为 `14b7b2dfbb0b1bca87ddccb2164062ec8213e65534aeadd5c6b5a19cf18b6f97`。四个只读零件的对照保留了单项更新戳冲突。独立 GLB 测试复现原生声明 720 字节却没有 BIN 的情况，显式合包通过。两项均使用新建的独占隐藏宿主和自建样件副本，未启用临时 WPF 配置，数值退出码均为 0。

[联动回归](verification/linked-exports.md)在 `95be312a` 以公开 SDK 改深后更新装配和工程图，保留脏图拒绝、八份导出和独立重开证据。两个 CAD 进程均返回退出码 1，保留环境问题。开发版更新器分别在 macOS 和 Windows 的隔离环境验证错误处理、安装后回滚和正常离线更新。

`0ca4a1af` 在同一桌面用两个本机端点[分别绑定两个共享 CAD 进程](verification/tray-shell-recovery-218.md#两个共享实例的独立连接)。PID 冲突、跨端点文档与租约误用均被拒绝。停掉一端不影响另一端。首轮验证脚本误认监听进程，修正后各进程正常退出。[MCP 后台首次启动](verification/tray-shell-recovery-218.md#mcp-后台首次启动)另用两个空实例验证，MCP 退出后服务仍指向指定 PID。

随包 Skill 增加了装配打开结果判读、原位编辑、干涉扫描、离线更新和独立重开示例。[分支 CI #1410](https://github.com/YJBeetle/SWCLI/actions/runs/52155296593) 对应 `0c478a27`。示例解析和契约检查不代表每条命令都在真实 CAD 中执行过。

## v0.6.0 已发布

[完整 CI #1404](https://github.com/YJBeetle/SWCLI/actions/runs/52144575450) 对应 `9adf98f0`。核对了 19 组运行场景、20 个步骤和 25 份回执。[发布任务 #1411](https://github.com/YJBeetle/SWCLI/actions/runs/52160679249) 复用了该次验证。公开下载的 wheel 与源码包均与 #1404 的原始产物逐字节相同，另已核对发布说明、校验清单和来源记录。

[操作清单](operations.zh-CN.md)从 v0.5.0 的 209 项增至 233 项，221 项可直接用 CLI 调用。[版本说明](releases/v0.6.0.md)汇总升级方式、范围和已知限制。[21 项验收清单](verification/modeling-progress.md)按使用场景区分已验证的输入和遗留问题。下方各阶段记录保留实测时的分支、提交与失败结果。

外部宿主重挂在完整验证 [#1393](https://github.com/YJBeetle/SWCLI/actions/runs/52131816658) 遇到连接超时。`34f60c23` 改为在用户给定的时间内等待明确的拒绝连接。超时不会启动第二个实例。#1404 已完成外部宿主重挂。见 [Windows 端点对照](verification/review-210.md#Windows-端点拒绝连接与重启)。

## 后台零件与装配重开

[保留其他文档的对照](verification/review-210.md#装配重开与后台文档)在 `d86d8045` 复现已卸载零件的 `GetPathName` 异常。`d3a644b8` 改为按关闭后的完整清单复核存续文档，只注销能够确认已卸载的登记。相同脚本、同源新副本在默认机器设置下直接重开装配成功，后台零件原 ID、更新戳和租约均保留。285 项定向测试通过。

## 工程图关停对照

[同一空图三轮只读对照](verification/drawing-shutdown-215.md)在默认、临时启用 WPF 指针输入、恢复默认时分别退出 1、0、1。两次退出 1 都出现触笔线程释放 COM 时的异常。临时配置下，三页重排及只读重开、两张图分别创建 18 mm 标注共四轮公开 SDK 复核均退出 0。已确认临时配置移除，尺寸输入提示已恢复，未改注册表或保存标注。

产品文件对应 `e1c98b79`。`0dfb1cdf` 仅为独立验收增加限长只读诊断及测试，退出判据不变。工程图相关单测 264 项通过，1 项需 Windows PowerShell，在本机跳过。

## 审查后的专项修正

[完整 CI #1390](https://github.com/YJBeetle/SWCLI/actions/runs/52004175023) 在装配关闭后直接重开时访问了失效的零件代理。自建双组件装配按相同步骤在 `a029daa6` 复现 `<unknown>.GetPathName`，`d86d8045` 修正后用相同输入通过。第二次打开实际只读、已解析两个组件，文件摘要不变，CAD、工作进程及任务均退出 0。该次修正仅覆盖宿主计数、清单和活动文档均确认宿主已空的情况。两次原件 SHA-256 分别为 `e9a9722a45e34ab22ad45241bd3fbd5eb75f1767145a73409ee1c30ecb8e6fa2`、`32c782fab589cf7c0ee567f559b33e50767b97368c249b5ce6928c55f2fecedf`。

[圆柱外切](verification/assembly-motion.md#圆柱交集矛盾时的诊断)新增独立测距证据，交叠未知时仍拒绝。[放样自动修复](verification/loft-edit-130.md#提交时机与拒绝路径复核)提前拒绝，避免提交后才发现自动选择未生效。[图纸退出](verification/drawing-sheet-reorder-159.md#文档关闭顺序和前台模式)在可见实例和最后关闭零件的对照中仍为 1。

## 全项目审查与修复

审查基线为 `1cadf4cf`，计入文件与文档、进程管理、请求与响应、参数编辑、特征写入、几何与装配、验证与升级七类共 56 条。53 条有离线复现，其中 45 条依赖模拟故障，另外 3 条来自静态检查。它们不代表在真实工程中发生了同等数量的事故。

第一批优先保护已有文档、文件及未保存的修改。覆盖外部另存时的租约、同名文件竞争、清理失败后的停止接单、关停超时后的响应归属、写前配置变化及批次部分完成。整合时发现内部退出标记与公开错误回执冲突，已保留原有恢复失败回执。第一批联合测试运行 648 项，跳过 1 项，其余通过。全部 56 条已有对应修正。[分组修正及 24 轮实机复核](verification/review-210.md)记录了受控超时、外切拒绝、未保存零件试改和工程图退出异常。

## 开发版建模验收

从 `f4c1577c` 继续推进的[21 项场景](verification/modeling-progress.md)分为近期建模 6 项、现有能力扩展 8 项、装配与几何分析 7 项。表中逐项区分 Windows 33.5.0 公开 SDK 实测、直接 COM 制样、离线回放和失败后的补充证据。可安装版本的能力以实际运行的守护进程为准。

- [六步计划](verification/profile-extrusion.md#计划内独立只读重开)可以串起改参、重选、拉伸、保存和独立读回。另用同一料块验证[选区增料与切除](verification/profile-extrusion.md#已有实体增料与切除)。[已有草图](verification/constraints-130.md)验证了重合、对称、穿透、相切的增删和重加，水平与垂直改距分两件验证。
- [活动零件的隔离试改](verification/live-experiments.md)通过未保存件、直径 16 → 20 mm 和双配置的应用、显式保存与独立读回。双配置只验证 `ExperimentControl`。[预览超时后找回原件](verification/live-experiments.md#超时后找回未保存原件)已在原进程核对未保存零件和更新戳。保留旧的临时目录占用和测量逐位比较失败。
- [三维曲线](verification/equation-curve-130.md)验证了双引导线中只改一条。[引导放样创建](verification/guided-loft.md)和[原位编辑](verification/loft-edit-130.md)覆盖三矩形截面、双引导和显式单目标。单实体请求自动选择后实际读回为显式单目标，按提交后不一致拒绝，未保存。尚未用自建件复现失效的显式空范围或历史错误 71。
- [配合驱动](verification/mechanism-130.md)通过四个位置和末态重开。[增加重建前的目标复核后](verification/mechanism-130.md#配合写入后重建前的目标复核)，反向同心创建和距离配合改距都已用新件验证。[干涉面追溯](verification/tracefaces.md)与[接触区间](verification/contact-intervals.md)分别核对原生采样和离线回放。有限样本不能证明全程无干涉。
- [水平关联尺寸](verification/drawing-dimension-130.md)和[空白图页重排](verification/drawing-sheet-reorder-159.md)取得业务回执，但关闭文档后 CAD 退出 1。默认配置只读原图也复现。两组原失败保留，另见[输入设置对照](verification/drawing-shutdown-215.md)。原标注跟随视图由私有观察验证，未开放既有标注移动。

普通 CI #1371 的 SDK 类型错误已在 `fa488895` 修正。#1378–1380 的 MCP 测试仍使用缺少尺寸读值的模拟回执，`7eacd1ea` 已更正模拟回执并补充拒绝测试，[普通 CI #1381](https://github.com/YJBeetle/SWCLI/actions/runs/51988211957) 已通过。`9a3cdb17` 的本地隔离安装共运行 7,266 项便携测试，39 项跳过，其余通过。[普通 CI #1382](https://github.com/YJBeetle/SWCLI/actions/runs/51990352877) 已在 `d44d3199` 通过。`4a138345` 的 330 项定向测试通过，覆盖后续的配合、干涉坐标、隔离试改超时和 MCP 等改动。合并后的完整回归另记。

## 多截面放样 · 开发版 SDK

`b93b7ef6` [五至八截面双引导线](verification/parametric-diagnostics.md#五至八截面双引导线的独立重开)四件均在独立重开后拒绝错误实体、核验正确实体，52 个交点与制样一致。制样测得的切除面偏差超过默认严格几何阈值。未开放放样修复。

## 放样空范围诊断 · 开发版

[显式作用范围计数为零](verification/parametric-diagnostics.md#显式零计数的诊断)时仍拒绝核验。可在完成恢复后返回回退实体映射和来源顺序，未开放修复。零计数路径已通过宿主模拟和三入口离线测试。

## 双边圆角选边 · 开发版

限定长方体上[任意两条不同竖边](design/fillet-radius-edit.md#双边选边顺序开发版)可按任意顺序选取。新增负 Y 共面和另一组对角布局的 SDK 创建、重开改径和独立原生只读验证。单边约束不变。

## 整周阵列主轴 · 开发版

[X、Y 主轴](verification/full-circle.md#主轴选择开发版)均通过公开 SDK 创建 20 孔、同会话改为 24 孔、重开后改为 17 孔。两次改数保存后均经独立原生只读复核。默认 Z 保留 XY 回执。

## 相邻双边圆角 · 开发版

[两种相邻布局](design/fillet-radius-edit.md#相邻双边圆角开发版)已通过公开 SDK 创建 R2、保存、重开改为 R0.17321 和独立原生只读复核。这两例首条竖边均位于正角，两个半径同步变化。

## 整周阵列选择保护 · 开发版

[偏心盘斜向种子](verification/full-circle.md#斜向种子与选区保护开发版)已通过 SDK 20→24 孔验证。清理前复核选择身份，保留外来对象。四截面放样在每次释放后立即比对原始拓扑，区分目标错误和身份不明。

## 四截面双引导线 · 开发版 SDK

[独立重开核验](verification/parametric-diagnostics.md#四截面双引导线的范围与几何偏差)确认双实体中的唯一目标和八个交点，错误目标被拒绝。严格制样的切除面偏差检查未通过，四个位置实测最大偏移约 3.04 µm。

## 对角双边创建与重开编辑 · 开发版

`cadc02ee` 已经通过公开 SDK [创建双边圆角](design/fillet-radius-edit.md#对角双边创建开发版)、显式保存、在新进程重开改径并另行保存。第三个进程通过原生接口只读核对 R0.17321 和全部七条引用。CLI、MCP 的双边路径仅核对参数转发。另对 [24 孔阵列](verification/full-circle.md#重开后定位种子只读原生试验)完成种子定位试验。

## 对角双边圆角与放样核验 · 开发版

`cb92cfc2` 在已保存的双边样件上通过公开 SDK 实测[重开后改径](design/fillet-radius-edit.md#重开后对角双边改径开发版)，再用独立原生进程复核全部七条引用。该次基准件为原生制样。CLI、MCP 已核对参数转发。`1004f44f` 拒绝选择访问期间截面名称变化，临时交换名称由模拟测试复现。

## 三截面双引导线 · 开发版 SDK

[双引导放样切除](verification/parametric-diagnostics.md#三截面双引导线原生试验)已在双实体样件中完成创建、保存及独立只读重开。两组截面交点、切除面采样、作用范围和未选实体均已复核。公开 SDK 已核验双引导线，按原生顺序返回名称和各截面交点。单线回执保持兼容。

## 整周阵列改数 · 开发版 SDK

在两份已保存的圆盘副本上完成 [20→24、30→17](verification/full-circle.md) 原位编辑。独立重开后，编辑前的轴、种子和阵列引用均唯一对应当前对象，孔位和体积符合目标。另用公开 SDK 在创建会话内保存后调用 `feature.set-circle-count`，完成 20→24 并独立重开核对。后续 `f64a25e2` 以文件摘要绑定新副本，完成[重开后 SDK 改数](verification/full-circle.md#重开后改数开发版) 24→17、保存及独立原生只读验证。

## 单边圆角连续改径 · 开发版

`ac3ebdc3` 的 [单边圆角编辑](design/fillet-radius-edit.md) 新增 0.1–0.3 mm 连续区间。Windows 33.5.0 公开 SDK 已完成 0.2 mm 保存和独立只读重开几何核验，另一件连续改至 0.1、0.3、0.173 mm 并逐次保存，错误旧值在写入前被拒绝。仍限 40×30×10 mm 单边样件，多边编辑和小半径跨进程引用核验待做。

## 整周等距阵列 · 开发版

新增 `feature.full-circle-pattern`，以圆盘外壁定轴，按总实例数等距复制一个轴向贯穿孔。[20 与 30 实例](verification/full-circle.md)均经公开 SDK 创建和保存，独立原生进程只读重开核对定义和几何。CLI 与 MCP 已测参数转发，未在实机写入。原直边定轴命令保留原来的三种角距组合。

## 大模型读取与装配预检 · 开发版

`470db4fc` 完成[三组装配面数边界](verification/assembly-motion.md#面数边界实测)、[连续姿态距离见证](verification/assembly-motion.md#连续姿态的距离见证)与[分页读取](verification/entity-counts.md#分页读取开销)实测。

`43202690` 减少[大面扫描的原生对象包装](verification/assembly-motion.md#大面扫描的原生对象读取)。1055/435 面装配在三姿态公开 SDK 测试中耗时 10.753 秒。

`0c359eba` 将扫描输入的线性面链核验提前到 17 面。17 至 128 面也要求两种枚举顺序一致。[性能对照](verification/assembly-motion.md#扫描核验开销)分开记录了实机求交与组件核验耗时。

`26a8d264` 支持[装配加工后实例的快照扫描](verification/assembly-motion.md#加工后实例的快照扫描)。显式绑定两件原生标志，默认拒绝不变。`ca6cf412` 增加跨组件实体身份核对。固定件、移动件和双件加工均已验证，含[非同轴局部交叠](verification/assembly-motion.md#移动件加工与双件加工)。

`ad352192` 已实测[组合配合快照](verification/assembly-pairs.md#同心与距离配合同时存在)和[装配级切除对照](verification/assembly-motion.md#装配级切除对照)。配置不一致时仍报告实例面数。切除后的实例标志为 0，默认拒绝扫描。`e0b7bc90` 统一三端预检回执校验。

`de7b1cea` 支持显式[按实例引用配置扫描](verification/assembly-pairs.md#按实例引用配置扫描)。原生 SDK 实测源件停留在默认配置时，扫描取用装配已加载的短圆柱，错配请求仍被拒绝。尚未验证非活动配置在重建后的几何。

`174f0930` 快照支持[多配置零件](verification/assembly-pairs.md#多配置零件)。公开 SDK 已验证双配置零件的非默认活动配置与交叠体积。装配仍须单配置，扫描不会切换源件配置。

`a7955f44` 快照可[保留普通选区](verification/assembly-pairs.md#保留普通选区)。带距离配合的装配中，公开 SDK 扫描前后组件与面的身份、所属实例、顺序和标记均一致。其余扫描模式仍要求空选区。

`cf15b67e` 新增[当前姿态快照](verification/assembly-pairs.md#当前姿态快照)。公开 SDK 已在带距离配合的双圆柱和可写四组件装配中验证临时组件体扫描。两项开关必须同时开启，未修改原有配合或求解真实机构。

`4bcf27a5` 开放[指定两件扫描](verification/assembly-pairs.md#指定两件扫描)。公开 SDK 在四组件装配中换选同源浮动实例，交叠与不交叠两组均符合预期。默认双件和显式三件行为不变。仅选对模式限无配合装配，不能据此推断整机无干涉。

`036da458` 将[装配干涉扫描输入](verification/assembly-motion.md#大件输入核验)提高到每个源体和组件体各 2048 面，预检同步。Windows 公开 SDK 已验证 1055 面台阶件分别与 6 面方块和 435 面台阶件的扫描。公开 SDK 已实测[2048 面通过与 2049 面拒绝](verification/assembly-motion.md#2048-面上限与超限拒绝)，并核对[放样阵列件的离散交叠](verification/assembly-motion.md#放样阵列与台阶件)。已实测[双 2048 面](verification/assembly-motion.md#两个-2048-面实例)。预检对标志 0 的单实体也报告面数，能识别[仅装配实例超限](verification/assembly-motion.md#仅装配实例超限)。默认要求干净、只读、无配合且选区为空。

开发版 `entity.surface-page` 可传 1 至 32 个模型坐标点，在每页匹配面中[查询最近点](verification/entity-counts.md#分页最近点)。已完成 2048 面只读实测。Python SDK 可用 [closest_points_paged](verification/entity-counts.md#sdk-自动汇总最近点) 自动遍历并按点汇总，传 `samples_only=True` 可省去每页的面描述。开发版还支持[同页重复点复用](verification/entity-counts.md#同页重复点实测)，保留全部输入位置。分页曲面读取已用[32 个不同坐标及独立圆锥样件](verification/entity-counts.md#不同采样点与曲面读取)验证。原 `entity.closest-points` 仍要求完整面集不超过 64 面。

`fede5c17` 新增 [按曲面类型分页](verification/entity-counts.md#跨客户端续读实测)。CLI、MCP 标准流、SDK 在同一会话接续读取 128 面实体、六孔支架和双实体放样件。原完整枚举和装配扫描限制不变。开发版共 216 项操作，204 个直接 CLI 命令。

`c4de75b0` 补充跨页引用别名、路径变化和请求上下文检查。`cf9857bf` 上的 [435 和 1055 面合成件](verification/entity-counts.md#大零件独立重开)经公开 SDK 建模保存、独立只读重开，CLI、MCP、SDK 分别接续读取。整合后 191 项定向测试通过，未提升实体扫描的 128 面上限。

`ec64ca05` 在装配诊断的文本输出中提示未检查干涉。CLI 帮助和 MCP 操作说明区分特征健康、截断和待重建状态。离线测试覆盖输出和模拟传输，宿主逻辑与诊断 JSON 不变。

`cf9857bf` 对每个适用实例增加装配环境中的面数。SDK 实测源件与组件面数分别为 62/62、42/42、42/42。数量一致不保证几何相同。

`3045918c` 新增 [装配预检](verification/assembly-motion.md#装配预检)。公开 SDK 在可写装配上分别读出三个顶层实例的源件面数 62、42、42，保留两个同源实例。实际扫描仍有独立的准入检查。

`c7f8877a` 新增 [`entity.counts`](verification/entity-counts.md)。公开 SDK 在三份只读零件副本上验证单实体、边超限和双实体场景。

`4d0d6ef6` 提前检查装配面数和多实体成员总数，区分选区与重建拒绝原因。[单实体 12 面 SDK 实测](verification/profile-extrusion.md#只读复核完整面数上限)验证了超限消息和完整返回。[装配超限](verification/assembly-motion.md#128-面边界)与多实体提前拒绝目前仅有模拟测试，该次未提升上限。

## 按点选区与拉伸 · 开发版

`2547102c` 增加[已有草图的两步计划](design/batch-references.md#select-one-material-profile-by-a-point)，复用已有操作。[SDK 实机核验](verification/profile-extrusion.md#按点选区的批处理)通过，CLI 已检查请求转发，MCP 仅做离线预检。普通 CI [#1256](https://github.com/YJBeetle/SWCLI/actions/runs/50675457745) 已通过。

`0ef35261` 支持[改径后按新引用拉伸](design/batch-references.md#edit-linked-holes-before-extrusion)。[公开 SDK 实测](verification/profile-extrusion.md#改径后重新选区)覆盖扩孔前拒绝无效选点、联动改径、重新选区和拉伸。调用方另存后已独立只读重开核对。对应[普通 CI #1257](https://github.com/YJBeetle/SWCLI/actions/runs/50676268561)。后续补充了复查参数的严格布尔校验。下方 #1255 未覆盖这两种计划。

`ce470177` 允许上述两种计划以 [`document.save`](design/batch-references.md#save-a-profile-plan) 结束。没有路径时在首次检查后停止。[五步 SDK 实测](verification/profile-extrusion.md#计划内显式保存)已核对保存结果，另用独立进程只读重开。计划本身不会关闭或重开文档。

`74b00685` 在同一产品包上复用五步计划，[不对称六孔支架](verification/profile-extrusion.md#跨四象限六孔支架)已通过公开 SDK 保存和独立只读重开。验证了跨四象限定位与从动孔乱序返回，未覆盖已有实体按区切除。

## v0.5.0 之后 · 批量建模与核验

本批合入 `01592e53`，对应[主线普通 CI #1254](https://github.com/YJBeetle/SWCLI/actions/runs/50672755280) 和[完整 CI #1255](https://github.com/YJBeetle/SWCLI/actions/runs/50672777985)。

以下内容属于开发版。安装包和开发版分别见[发布记录](verification/scope-050.md)与[操作清单](operations.zh-CN.md)。本批从 209 项增加到 211 项，新增 `sketch.loops` 和 `feature.extrude-profile`。后续工作见[建模路线图](modeling-roadmap.zh-CN.md#当前进度)。

| 能力 | 公开入口和实测结果 | 边界 |
| --- | --- | --- |
| [前视混合轮廓计划](design/batch-mixed.md) | CLI 和 SDK 分别完成 D 形板、带孔圆盘的建模与独立重开，MCP 标准流验证离线预检 | 孔径、孔距和重开核验仍由调用方在计划外串联 |
| [多外环草图](verification/disjoint-loops.md)和[按材料区拉伸](verification/profile-extrusion.md) | SDK 在前视上创建、保存并独立重开，CLI 在上视创建，MCP 标准流在右视创建 | 每次选择一个外环和全部内孔，仅创建首个盲凸台 |
| [区内孔径联动](verification/mixed-contours.md#自动选中与改选保护) | `bdbcc94b` 通过 CLI 创建、MCP 改径、SDK 拉伸保存及独立重开。原整组四孔联动复测通过 | 重建后须重新查询材料区。早期选择检查与重开脚本失败保留在专项记录 |
| [放样作用实体](verification/parametric-diagnostics.md#三截面与双实体实测) | `458117e7` 三入口分别核验双实体模型上的三截面、单引导线，`b4d04712` 补测首尾平面 | 仅核验一个目标，不修复失效范围 |
| [同心配合](verification/concentric-alignment.md)和[投影视图](verification/projected-follow.md) | SDK 读取同源两实例的同向或反向配合，修改源件深度后更新图纸并重开 | 母视图移动由原生脚本完成，反向同心写入未开放 |
| [隔离试改](verification/variable-preview.md)与回退恢复 | 同路径换件、异路径及正常应用均实测。文档换绑和新租约持有者由离线测试验证 | 试改限已保存、未修改的单配置零件 |

## v0.5.0 · 已发布

[v0.5.0](https://github.com/YJBeetle/SWCLI/releases/tag/v0.5.0) 对应 `b3a03151`。[标签运行 #1249](https://github.com/YJBeetle/SWCLI/actions/runs/50667595953)复用了同一提交的[主线完整 CI #1242](https://github.com/YJBeetle/SWCLI/actions/runs/50650263195)，未重复安装 SOLIDWORKS。发布后已匿名下载全部五份附件，核对原包与验证来源。在隔离环境从 v0.4.0 通过 `swcli update` 升级到 v0.5.0，复核了版本和命令入口。

[能力和原生验证范围](verification/scope-050.md)汇总了两条独立流程。临时实体扫描已核对三组件双侧整周期，每侧 241 行，120 个输入姿态只有一侧干涉。另用真实 CLI 和 MCP 标准流检查两组件和三组件扫描、开关测距和过期更新戳拒绝。真实配合求解已用公开 SDK 创建 5、7.5、10 mm 三档距离和从 7.5 改到 10 mm 的对照，四份装配均在独立进程重开复核。

相对 v0.4.0，[v0.5.0 操作清单](https://github.com/YJBeetle/SWCLI/blob/v0.5.0/docs/operations.zh-CN.md)从 204 项增加至 209 项。新增两种临时实体扫描、面上建圆、切除终止面编辑与核验。保留原 SDK 枚举边类型的编号。旧客户端可能拒绝新增圆锥面结果，请同步升级 daemon 和客户端。[新增操作的实机记录](verification/scope-050.md#最终版本的跨客户端复核)包含双圆柱扫描、跨客户端切除终止面核验和正反两端面建圆。

后续按[建模路线图](modeling-roadmap.zh-CN.md#当前进度)推进多步建模计划、分区草图和已有特征编辑。用合成样件对照计划尺寸、实际几何和独立重开结果，保留通用接口。

## v0.5.0 · 已有特征编辑

[切除终止面](design/cut-end.md) 已用公开 SDK 将矩形板单圆贯穿切除改为距背面 2 mm 或 0 mm，独立只读重开后再增厚至 25 mm。再次重开确认孔深分别为 23 和 25 mm，原切除及背面引用保持有效，错面、错偏移和交换引用均拒绝。

重开编辑的 CLI 文本模式会列出圆角创建引用、枚举所得的圆角 ID，以及阵列准备后的一次性编辑信息。引用 JSON 拒绝重复键和空值。请求圆角引用时须显式提供文档、更新戳和租约。普通创建和 JSON 回执保持兼容。本次仅做便携验证。

[圆角重开后单次改径](design/fillet-radius-edit.md#重开后单次改径) 已用 SDK 验证四条原始引用、文件摘要、2 → 3 mm 改径、显式保存和独立只读几何复核。错误旧值、错误摘要与二次写入均被拒绝。

[三孔阵列重开后改距](design/linear-pattern-edit-a12.md#重开后显式准备改距) 已用 SDK 验证文件摘要及原始引用、12 → 6 mm 单次写入、显式保存与独立只读重开。普通只读核验不授予写入权限。

[三孔线性阵列连续改距](design/linear-pattern-edit-a12.md#同一会话连续改距) 已用公开 SDK 完成 8 → 10 → 6 → 12 mm，独立只读重开复核原阵列、种子和方向边。

[单边圆角连续改径](design/fillet-radius-edit.md#同一创建会话连续改径) 已用公开 SDK 完成三次改径、错误旧值拒绝及独立只读重开。仅限原创建会话和租约，每次之间须显式保存。

## v0.5.0 · 装配运动分析

[同一装配的双侧对照](verification/assembly-pairs.md) 已通过 SDK 实测。用一个固定件与两个同源浮动实例分别扫描，4°、5°、13°、14° 的单侧正距离掩盖了另一侧的交叠。两份来源和装配均保持只读、摘要不变。

[并列最近面](verification/mixed-contours.md#并列最近面) 已在公共边、顶点和多个等距点上验证，可逐面读取距离与坐标。

[干涉面的面积与坐标](verification/assembly-motion.md#干涉面的面积与坐标) 已支持逐侧返回临时面面积及装配、零件坐标，可结合原生最近点查询复核。

[干涉分块与质心](verification/assembly-motion.md#干涉分块与质心) 已通过公开 SDK 实测，覆盖完全包含和五个交集分块。两侧面数已读回，尚未映射到源模型面。

[直线往返与主动件停留](verification/assembly-motion.md#直线往返与主动件停留) 已用公开 SDK 实测。逐点模式允许主动角重复或反向，按行号识别各姿态。

[逐点指定主动件平移](verification/assembly-motion.md#逐点指定主动件平移) 已用公开 SDK 验证双轴旋转与 XYZ 平移组合，五个姿态正反回放一致。

[逐点指定从动角](verification/assembly-motion.md#逐点指定从动角) 已通过公开 SDK 正反回放。支持停留和换向，仅测量输入的姿态。

[沿从动轴偏移](verification/assembly-motion.md#沿从动轴偏移) 已在普通双轴长方体装配验证，覆盖正负偏移及其与主动件平移的组合。

[普通旋转件中点补测](verification/assembly-motion.md#普通旋转件中点补测) 已用公开 SDK 在偏心长方体复现两端分离、中途交叠。仅需装配轴和轴心。

[原生点对距离](verification/assembly-motion.md#原生点对距离) 已通过公开 SDK 在长方体和非凸齿形件实测。结果区分交叠、零距离点对、正距离点对和未知。

[装配坐标平移](verification/assembly-motion.md#旋转后平移移动件) 已在公开 SDK 验证纯平移和旋转后平移。五个长方体姿态覆盖分离、部分交叠和完全包含，原装配保持只读。

[轴向偏置对照](verification/gear-offsets.md) 在三个偏置完成 57 个姿态的原生实测。[整周期 CSV](verification/gear-cycle-csv.md) 支持离线核对分段回执。[倒角后改孔距](verification/flange-repitch-sdk.md) 与[圆盘保护区](verification/disk-protected-sdk.md) 通过公开 SDK 验证。[十二次曲线变量联动](verification/guide-twelfth-variable-sdk.md) 已通过公开 SDK 定向写入、强制重建与独立重开，仅限已核验的单变量场景。[偏心长方体](verification/assembly-motion.md#单轴旋转与外部取样) 已用公开 SDK 验证单轴旋转求交。

[整周期进度](verification/gear-cycle.md) 已支持按段保留验证结果。[近接触边界](verification/gear-boundary.md) 深度 8 通过，深度 10 仍拒绝。[法兰截面](verification/flange-sections-sdk.md) 108 点原生通过。另完成[两轮保护区比较](verification/mesh-protected-samples.md)、[引导线回执复核](verification/guide-twelfth-sdk-replay.md)及[三入口模拟传输](verification/parametric-flange-transports.md)。

[四次到十二次引导线](verification/guide-twelfth-public.md)与[联动法兰倒角](verification/flange-chamfer-public.md)均已通过限定样件的公开 SDK 写入、保存和独立重开。[干涉边界](verification/adaptive-gear-public.md)深度 6 通过，深度 10 返回原生矛盾，保持拒绝并报告角度。

[整周期自适应扫描](verification/gear-cycle.md) 已在相位错开的合成装配找出粗采样漏掉的 60 段交叠。[STL 峰值邻域补测](verification/stl-adaptive-samples.md) 新增 60 个实测点。[法兰倒角保存与独立重开](verification/flange-reopen.md) 通过私有试验。[十二次式校验](verification/guide-twelfth-contract.md) 已提取为独立模块，后续已接入上述限定写入。
[整周期 SDK](verification/gear-cycle.md) 已完成 121 点原生扫描和独立体积复核。[圆盘 STL](verification/stl-region-samples.md) 双向 160 点匹配。[十二次引导线](verification/guide-twelfth.md) 已保存并独立重开，[法兰倒角](verification/flange-chamfer-probe.md) 首轮仅验证内存结果，后两项仍限私有试验。

[非凸齿形件](verification/gear-gap.md)已复现两端分离、中间交叠的漏检场景。内部测距只报告已复核点对，精确接触仍存在原生结果矛盾。[公开 SDK 自适应扫描](verification/adaptive-gear-public.md)能在该案例补测中点并二分转变区间。[四次引导线](verification/guide-quartic-public.md)已通过公开 SDK 原位改写并独立重开，仅支持指定二次式和阵列结构。已另验[单个变量改写](verification/guide-quartic-variable.md)后的曲面联动。

公开 SDK 已完成[联动法兰轮毂](verification/flanged-hub-sdk.md)、[正交横孔轮毂](verification/hub-orthogonal-sdk.md)、[圆盘四孔联动](verification/disk-grid-sdk.md)及独立重开。公开 SDK 已在[20 与 30 齿合成装配](verification/gear-motion.md)中按组件局部轴扫描交叠。私有[引导线延伸](verification/guide-domain-reopen.md)已验证保存及独立重开的 20 个阵列面，公开写入仍限制参数域。[STL 读取及最近三角形](verification/stl-samples.md)已对接[分区偏差统计](verification/mesh-sample-errors.md)，[圆柱和倒角双向采样](verification/mesh-cross-region.md)已在 winWorkspace 实测。

[四孔安装耳轮毂](verification/hub-pitch-sdk.md)已用公开 SDK 完成合并建模、联动改距和独立只读重开。孔距 6 × 4 → 4 × 3 mm，孔组中心恢复至 (15, 3) mm。已在[重开的副本](verification/hub-pitch-reopen-sdk.md)上重新识别四孔并恢复至 6 × 4 mm、Ø1.6 mm，再次保存并独立验证。尚未覆盖绕轮毂轴分布。

[双端沉孔](verification/mixed-contours.md#双端沉孔)已接入 `sketch.circle-on-face`。Windows 宿主在同一零件两端按注册面建圆并定深切除，独立重开后核对孔肩、轴线和体积。[横向交叉孔](verification/mixed-contours.md#横向交叉孔)已用公开操作完成双向切除、保存与独立只读重开。[轮毂外圆倒角](verification/mixed-contours.md#轮毂外圆倒角)已接入 `feature.chamfer`，该交叉孔轮毂仍限定上端外圆。[普通圆柱和圆管](verification/mixed-contours.md#简单圆柱和圆管外圆倒角)支持分两次加工两端外圆的 2 mm 等距倒角。公开 SDK 在两种零件上验证了第二端加工、保存、独立重开和四个圆锥面的 48 点复核。[公开 SDK 完整轮毂流程](verification/mixed-contours.md#公开-sdk-完整轮毂流程)已在两个独立 Windows 宿主通过，写入 26 次请求、只读重开 8 次。CLI、MCP 尚未分别完成整件原生建模。[四孔板 SDK 联动](verification/mixed-contours.md#四孔板-sdk-联动)已在独立样件验证，轮毂本身尚无对称孔距驱动。

[偏心双实体](verification/assembly-motion.md#偏心双实体)已开放开发版 `assembly.scan-solids`。两份不同尺寸的单实体零件已在 Windows 实测正反扫描和初相位变化。只测 0° 和 360° 会漏掉 180° 的 108 mm³ 交叠。当时每件最多 128 面，128 面台阶件与 6 面长方体的三点扫描实测约 11.32 秒，仅报告离散交叠，不推断连续间隙。

[双圆柱临时实体扫描](verification/assembly-motion.md)已接入开发版 `assembly.scan-cylinders`，显式指定组件名时按实际姿态放置副本，已核对 X24 偏心移动前后两份装配。可为浮动组件单独指定源零件和更新戳。两份独立创建的同尺寸圆柱已通过只读扫描，交换来源、漏传第二来源和过期戳均被拒绝。支持装配坐标系下自定义旋转轴、轴心和初相位，Y 轴加 15° 相位的 24 点对照已通过。Windows 宿主验证了过期戳拒绝和公开操作分派，CLI、SDK、MCP stdio 已用原生回执完成本地传输回放。正反向扫描共有的 25 个采样点结果一致，组件姿态和文件保持不变。用原生记录离线回放了交叠区间和局部加密，361 个基础点只追加 18 点。另用 5 个基础点实测宿主自动补点，23 项读数与原记录一致。已补两端均零而中间有交叠的漏检对照。可选测量逐点实体间隙和最近点，已测分离、交叠和补点。双轴 −2/3 联动已在相交轴圆柱上完成 1080° 与 −720° 对照，后续推进真实齿面，基础建模继续按[轮毂与曲线验收计划](modeling-roadmap.zh-CN.md#editable-part-example)推进。

## Windows CI · 安装镜像挂载

[#1084 首次运行](https://github.com/YJBeetle/SWCLI/actions/runs/49800465234/job/153436155643)挂载时报找不到文件，随后卸载又报设备不存在。重跑通过，尚无法确认固定等待两秒是否为根因。现等待同一命名空间内的 devio 请求与响应事件，最长 30 秒，仅挂载成功后才尝试卸载，清理失败保留首错。

Windows 已验证真实 devio 对临时文件创建事件，并模拟代理超时、挂载失败与卸载失败。下一轮完整 CI 再确认真实 ISO 挂载、核心 MSI 可读及最终卸载。

## v0.4.0 · 已有零件编辑需求

[v0.4.0 已发布](https://github.com/YJBeetle/SWCLI/releases/tag/v0.4.0)。[标签运行 #1191](https://github.com/YJBeetle/SWCLI/actions/runs/50630718444) 复用同一提交 `45c27338a8eb114ddfdcb8ec5b2ea56b9215b48f` 的[主线完整回归 #1165](https://github.com/YJBeetle/SWCLI/actions/runs/50615537962)。已匿名下载全部五份附件，逐项核对 SHA256SUMS 和 provenance.json 中的验证来源。wheel SHA256 为 `71c56edded6c9299f96d36dc69efb723e169d80d0d7ae6034fec595665b26623`。

见[版本说明](releases/v0.4.0.md)。变量预览显示新增、移除、净变化及交集体积，装配预览显示变换。准备应用的预览 ID 和移动快照 ID 仅供受信会话使用。

[X24 独立重开](verification/pose-eccentric.md#移动前的组件引用与重开后的五点)已核对移动前的两条原始组件引用，交换引用会拒绝，五个原生变换点均符合独立公式。仅限固定双圆柱样件。

[三孔阵列直接创建](design/fixed-linear-pattern.md#references-on-creation)支持可选返回原始引用。指定 `--include-references` 时，文本输出也给出新阵列 ID 和可用于核验的引用 JSON。6、8、10、12 mm 四种节距均已在 Windows 宿主直接创建并独立只读重开，无需先改距。只有 8 mm 起点可在创建会话内改距一次。

完整原生 CI 恢复 GitHub 默认单个等待位，保留运行中的作业。按进入并发组的顺序替换等待项，发版前按目标提交核对结果。普通测试与打包继续并行，专项分组不变。

已确认[版本边界](modeling-roadmap.zh-CN.md#scope-040)。v0.4.0 收尾聚焦第一、二批核心能力，完整装配运动分析列为 v0.5.0 主目标。已按产品基线 2f6adbdd 整理[核心能力核对表](verification/scope-040.md)。

基于 583c2369 的[单条放样引导线倍率](verification/parametric-edits.md#单独调整放样引导线倍率)在 Windows 宿主完成原位写入、保存、独立只读重开和新副本变量联动。20 个切除面中段位置符合预期。原生验证后补充了变量联动时的倍率上限保护，历史回执重放通过。未改放样作用范围。

基于 1b95334a 扩展[三孔线性阵列](design/linear-pattern-edit-a12.md)节距。Windows 宿主从 8 mm 分别改到 6、10、12 mm，独立重开核实原阵列、种子、方向边和孔位。选择访问推进两次更新戳，文件不变。仅创建会话一次编辑，尚未覆盖新目标三入口原生传输。

基于 5a610e85 扩展[单边圆角](design/fillet-radius-edit.md)至 1.5、2.5、3 mm。三个独立的 2 mm 样件均经 Windows 宿主单次编辑、显式保存、新进程只读重开及完整几何复核。后续[独立重开核验](design/fillet-radius-edit.md#独立重开核对原边与支撑面)已补证三档原边及支撑面。编辑拒绝两条引用解析到同一支撑面或身份不对称。新目标三入口原生传输仍待补。

基于 e1e7cdce 的 [entity.compare-samples 逐对报告](verification/mixed-contours.md#等体积移槽与逐面偏差) 实测等体积移槽。两侧壁分别偏移 0.1 mm，槽底三个采样点重合。原生运行后统一了汇总值的浮点校验，原始记录经最终代码重放通过。

基于 76d3bf0b 的[变量预览后显式重放](verification/variable-preview.md#在同一隔离文件上显式重放计划)已验证体积变化、旧戳及变量冲突拒绝。历史试验仅对隔离件调用普通改参接口。

基于 76d3bf0b 的[压缩切槽验证](verification/mixed-contours.md#压缩切槽后的面合并)已通过。两个共面区域出现多对一对应，槽底未匹配，三个旧引用均拒绝。

基于 42c9629a 的 [document.apply-variables](verification/variable-preview.md#用一次性凭据应用预览) 已接通 CLI、SDK 和 MCP。Windows 宿主实测正常重放、重复凭据和中途修改拒绝。102 项定向测试、SDK 严格类型和 66 项类型拒绝通过。未保存或发版。

主线 7c1f1925 已启用原生任务排队，完整回归 #1139 已派发。基于此提交的[切槽保存重开](verification/mixed-contours.md#切槽保存后在独立进程重开)已通过 Windows 宿主验证，旧面拒绝，三个新引用均可解析。

主线 f25bcee1 已合入以下受保护面比较和覆盖分析。分支 codex/native-ci-queue-04 基于该提交，为 solidworks-e2e 作业启用同组多任务排队，保留已有分组和互斥，单测和打包可并行。

受保护面比较 8fd54d50 已通过分支 CI #1132，76ee0413 补充验证记录。基于 1c5f7edf 扩展 [entity.compare-samples](verification/mixed-contours.md)。可指定两侧面 ID 按序配对。20 个放样面双向采样通过相同件、错位、超限和引导线改变对照。已复核五个采样位置的 200 个双向读数。配对由调用方提供。另可启用[采样覆盖分析](verification/mixed-contours.md#识别拆分和未匹配的采样区域)，切槽实测发现距离为零时的一对多对应以及超出范围的槽底。旧引用仍拒绝，未开放自动迁移。

主线 1c5f7edf 已合入 codex/temporary-solids-04 的五个提交，已验证[临时实体体积差异](verification/volume-diff.md)与[隔离变量预览](verification/variable-preview.md)。四孔板 10→12 和 10→8 mm 的增减体积与解析值一致。空间对角线正反旋转的交集体积和质心符合预期。放样件同一实体的两个内存副本求交超出原体积 0.085586 mm³，保留写前拒绝。未提供应用到原件或通用工作面不变保证。

开发版 [entity.surfaces](verification/mixed-contours.md#按实体读取面参数) 已在 Windows 宿主只读复核定位四孔保存件。当前配置 2 个实体共 18 个面，确认 4 个 Ø4 mm 孔壁及 9 × 6 mm 孔距。仅返回本次测量，不生成编辑句柄。开发版 [entity.closest-points](verification/mixed-contours.md#批量查询裁剪面的最近点) 已在同一保存件验证 6 点查询、孔口和外角等距面及另一实体。已支持[限定单实体候选面并读取法向投影](verification/mixed-contours.md#限定候选面和读取外法向)，20 实例放样切除和四孔板已独立只读验证。开发版 [entity.compare-samples](verification/mixed-contours.md#指定面双向采样偏差) 已在 Windows 宿主验证同件副本、引导线变化及匹配距离过小三种情况。[重建后找回指定面](verification/mixed-contours.md#重建后找回指定面)已在同一放样件验证 23 面、42 边完整对应和 20 个实例的逐点核对。[临时实体与体积差异](verification/volume-diff.md)已在开发分支验证两块交集和四孔等径移孔。另已验证绕 X、Y、Z 轴旋转及偏心旋转后平移。已实测同件内部重叠在两个操作数位置都拒绝汇总。下一步准备隔离试改。

开发版 [sketch.contour 混合轮廓](verification/mixed-contours.md)已在同一合成件创建内凹轮廓与 D 形轮廓并独立只读重开。后续已在三个标准平面验证三点圆弧、前视内凹轮廓拉伸与 D 形盲切，独立重开核对五张草图及双实体。同图可加 1 至 16 个圆孔，前视四孔一次拉伸已保存并独立重开核对。默认长圆及批量估算范围保持不变。开发版 sketch.inspect 支持[只读元素引用](verification/mixed-contours.md#只读元素引用)，实测重建后拒绝旧圆心引用。[等径与直径读回](verification/mixed-contours.md#整圆等径与直径尺寸)已区分未约束同径孔和实际联动孔。开发版 [sketch.link-diameter](verification/mixed-contours.md#整组圆联动改径) 已在 Windows 宿主验证四孔从 3 改到 4 mm，复用原驱动改为 3.5 mm，保存后独立只读重开。[四孔孔距试验](verification/mixed-contours.md#四孔孔距试验)已验证左下孔定位及行列约束。开发版 [sketch.set-pitch](verification/mixed-contours.md#修改已有四孔孔距) 在 Windows 宿主把已有孔距从 10 × 7 改为 11 × 8 mm，显式保存并独立重开。开发版 [sketch.dimension-pitch](verification/mixed-contours.md#建立四孔定位和孔距尺寸) 已在同一副本串联等径创建、四孔定位、单轴改距和独立重开。开发版 [sketch.set-grid](verification/mixed-contours.md#四孔联动修改并恢复中心) 已在宿主联动改距、改径并独立重开，逐轴恢复中心，尚无持续对称约束。

基于 v0.3.2 的建模反馈，已将[五项优先需求及共用回归样件](modeling-roadmap.zh-CN.md#已有零件编辑优先项)列入路线图。开发分支 codex/parametric-p0-04 基于 e560f4a5 增加[参数化诊断](verification/parametric-diagnostics.md)。同一双配置样件已验证活动配置的方程读取、曲线端点、回退和恢复。普通重建后端点仍旧，强制重建后刷新。独立读取任务因方程空格差异退出 1，原始快照已离线复核。[限定编辑候选](verification/parametric-edits.md)已在双配置合成件验证变量、两条曲线联动、保存及独立重开，回退检查在重建前异常和正常路径均恢复原位置。批量夹具浮点精确比较失败，离线回放通过。[跨配置与下游联动](verification/parametric-edits.md#跨配置与下游联动)已验证两配置端点、线性阵列及放样尺寸变化、写后警告和显式修复、独立重开。首次警告夹具误判已保留。[三维引导线与圆周阵列](verification/parametric-edits.md#三维引导线与圆周阵列)已验证中段变化、20 个切除面、独立重开和固定端点的写前拒绝。254 项回归及 11 份原生归档回放通过，三次历史失败保留。[变量写前检查](verification/parametric-edits.md#变量写前检查)已验证第二项涉及固定端点时全批拒绝，补测 72 项并回放 13 份归档。[多级依赖及压缩草图](verification/parametric-edits.md#多级方程与压缩草图)已验证跨两级方程的固定端点拒绝、无关变量放行和切回原配置。[派生值回读](verification/parametric-edits.md#派生值回读)已验证两级算术及两条曲线端点在保存重开后保持一致。[双输入方程](verification/parametric-edits.md#批量修改的中间状态)已验证中途除零写前拒绝，反向顺序写入及独立重开通过。[固定端点解除后恢复编辑](verification/parametric-edits.md#固定端点解除后恢复编辑)已验证拒绝、重新读取、编辑、保存及独立只读重开。[41 条方程与 20 实例阵列](verification/parametric-edits.md#41-条方程与-20-实例阵列)已验证双输入驱动三维引导线和切除放样，三个截面各 20 个目标点在保存重开后均通过。[回退位置变量编辑](verification/parametric-edits.md#从指定回退位置修改变量)已在双配置样件验证正常编辑和固定端点拒绝均恢复位置，未保存。私有 COM 修改不计入公开写入验收。[复合算术方程](verification/parametric-edits.md#复合算术方程)已验证括号内中间除零拒绝与正常顺序的保存重开。[回退位置的曲线编辑与保存](verification/parametric-edits.md#回退位置的曲线编辑与保存)已验证变量和曲线连续修改、原位置保存与独立重开。

开发分支已验证[首项系数原位修改](verification/parametric-edits.md#原位修改首项系数)。系数和上游变量分两次修改，两条曲线末端随之更新，独立只读重开通过。仅支持单条受限算术方程。另已验证[曲线区间修改](verification/parametric-edits.md#单独修改曲线区间)、上游变量改变后的双端位置及独立重开。放样引导线区间仍在写前拒绝。

[放样引导线连接保护](verification/parametric-edits.md#放样引导线的截面连接保护)已验证缩短和横移末端的写前拒绝、保留端点的中段调整，以及保存后独立重开核对两个截面、作用实体和 20 个阵列面。该轮作用范围由独立程序读取。

[放样故障对照](verification/parametric-diagnostics.md#放样失败与恢复对照)已验证几何不相交时两个特征报错 1 而 needs_rebuild 为 0，恢复母体尺寸后 20 个切除面复核通过。诊断增加错误 1、71 的枚举名。空作用范围提交被拒。错误 71 暂列已知边界，暂停专项复现。见[特征错误采集顺序](verification/parametric-diagnostics.md#特征错误采集顺序)。

开发分支新增[显式放样作用范围核验](verification/parametric-diagnostics.md#显式放样作用范围核验)。单实体样件在健康和几何冲突两种状态下均能确认作用实体、截面及引导线身份。故障件保留两项错误，未开放自动修复。访问定义会推进更新戳，后续请求须使用新戳。

[自动选择与几何冲突对照](verification/parametric-diagnostics.md#自动选择与几何冲突对照)表明，关闭显式范围后实体数为零仍可健康，几何不相交时自动选择也未恢复切除。作用范围核验失败后，若已复核文档恢复，开发分支会同时返回原始错误和健康诊断。

[上游实体替换对照](verification/parametric-diagnostics.md#上游实体替换对照)复现了重建健康但回退时和树末端的实体身份不同。开发分支分开报告两次比较结果，保留严格拒绝。独立只读重开后两项比较仍为 true、false，模型健康且 20 面抽样通过。未复现错误 71。[跨进程引用对照](verification/parametric-diagnostics.md#持久引用与回退阶段)确认同一引用可随回退阶段解析到不同实体。新增释放后解析结果，仅供诊断。

## 2026-12-16 · v0.3.2 发布候选

[版本说明](releases/v0.3.2.md)汇总自 v0.3.1 以来的改动。产品基线为 209ac024。该提交的 #1086 仍使用 0.3.1 元数据。候选须以包含 0.3.2 版本号和说明的最终提交完成主线全量验证。公开升级检查留到发布后执行，见[升级指南](cli-update.md)。

## 2026-12-16 · 保存重开、分步恢复和真实装配回归

[矩形专项](verification/rectangle-solver.md)验证从动标注、连续编辑的持久化和中途拒绝后显式恢复。[装配专项](verification/assembly-batch.md)验证同一工程三格式导出，以及 460 个组件场景下的更新戳检查。首次本地全量发现直接改用独立读取入口会破坏既有描述测试和故障注入，另有 Git 环境影响临时仓库。改为沿用描述入口、隔离测试环境后，5389 项中跳过 37 项，其余通过。新增视图反例另测通过。原生原件单独回放，完整 CI 单独记录。

## 2026-12-16 · 冗余标注和冲突解除

[两项原生验证](verification/rectangle-solver.md)在 winWorkspace 通过。默认从动且关闭询问时，新标注自动从动，原尺寸仍驱动。删除新增的等长约束后，重新发现尺寸并改高成功。六份原件回放与 81 项定向测试通过，未验证保存重开。

## 2026-12-16 · 纯几何约束对已有尺寸的影响

[矩形求解状态专项](verification/rectangle-solver.md)在 winWorkspace 复用同一右下角固定矩形。添加相邻边等长或固定另一角后，草图由完全定义转为过定义，宽高均保持驱动。新增整体预检、写前及重建后求解状态检查。两个退出草图的对照均证明预检与单项改高拒绝且没有调用尺寸设置或重建。104 项定向测试中 103 通过，1 项依赖独立原生属性样件而跳过。

## 2026-12-16 · 遮挡后保存重开与尺寸方程

[专项记录与离线复核](verification/linked-coupling.md)覆盖同一双圆柱图纸跨进程重开、第一步后新增方程和已有方程随宽度求解。图纸身份及轮廓分别验证。两种方程场景均拒绝覆盖受控高度。100 项定向测试中 99 项通过，依赖独立原生属性样件的 1 项跳过。此处记录 winWorkspace 的专项结果，完整 CI 单独跟踪。

## 2026-12-16 · 局部遮挡与分步编辑中途受限

[三轮 winWorkspace 专项](verification/linked-partial.md)均正常退出。双圆柱投影局部重叠时保留两条原边的身份，翻转前方圆柱后边数不变但旧映射被拒绝。矩形两个顺序均实测第二项锁定后零写入，第一项的结果保留。尺寸设置在测量后再次检查驱动权限。98 项定向测试中 97 通过、1 项依赖独立原生属性样件而跳过。

## 2026-12-16 · 装配图可见边与矩形宽高预检

[两项专项](verification/linked-guards.md)在 winWorkspace 复用已有文件。隐藏和恢复组件时，可见边为 3 → 1 → 3。双尺寸目标预检拦截了无效高度，合法方案随后分两次改为 12 × 9 mm。图纸映射为内部核验，矩形预检通过现有发现操作提供。相关便携测试 137 项中 136 通过、1 跳过，SDK 类型检查通过。主线 #1082 不含本批。

## 2026-12-16 · 装配移动与固定角改宽高

九个提交快进合入主线 `a100cb68`，已派发[完整 CI #1082](https://github.com/YJBeetle/SWCLI/actions/runs/49788621368)。后续独立分支新增高度位置校验及[跨移动图纸引用回放](verification/linked-motion.md)，不在 #1082 范围内。

## 2026-12-16 · 宽高交替编辑与装配图独立重开

[两组专项和归档回放](verification/width-series.md)通过。复用中心固定零件交替编辑宽高并保存重开，复用移动后的装配另建图纸，重开核对三个可见边及所属实例。使用既有操作和专用原生验证程序。完整 CI #1080 覆盖此前主线，不含本地专项。

## 2026-12-16 · 连续改宽与装配图联动

三种固定方式已接入 CLI、SDK、MCP，操作总数不变。[Windows 专项](verification/width-series.md)覆盖已有尺寸、连续重定位、增删孔拒绝和双实例装配联动。验证范围为操作处理器和专用原生程序，装配图未保存重开。尚未发布。

## 2026-12-16 · 同一零件和图纸的联动回归

[完整记录与复核入口](verification/linked-width.md)。既有宽度 10→12 mm，重建和新进程只读重开均以原持久引用定位目标边，图纸尺寸同步，严格导出 PDF、DWG。改宽使用专用原生程序，未扩展公开矩形编辑。另修复图页草图导致的单位写前拒绝，单独的毫米副本导出 PDF 显示 (12)。相关便携测试 284 项通过，八种真实回执副本异常均被拦截。当前主线普通 CI #1079 已通过，[完整 CI #1080](https://github.com/YJBeetle/SWCLI/actions/runs/49777684303) 已通过，覆盖主线 a4e1dda7。

## 2026-12-16 · v0.3.2 后续开发

三项基线提交已快进合入 main，集成提交 `a4e1dda7`，见[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49777673873)和[完整回归](https://github.com/YJBeetle/SWCLI/actions/runs/49777684303)。后续单独推进双孔板参数、拓扑引用、工程图编辑和项目回归，未包含在上述运行中。

- 参数化输入仅用于离线对称双孔板规划。工程图移动和比例修改在核对票据身份后复查锁和更新戳。首版改变文件检查顺序导致租约过期反例失败，已恢复原检查并补测。四个方向相关的 156 项便携测试均通过。
- Windows x64 真实项目只读专项使用与 STEP 归档相同的四份副本。每件抽查首个面和首条边，在同一 CAD 内关闭重开，以原持久引用解析并在全体同类实体中核唯一匹配，反向身份也通过。四件面数为 8、88、8、89，边数为 8、121、8、126。文件摘要未变，CAD 和任务退出 0。归档 SHA256 为 `b86187ebad8628cccc4886c92d5b4d89fbed6b153e30ac1c1f70af24c6eddb80`。下方归档复核命令追加 `--topology-zip topology.zip` 可复核 8 条记录。仅覆盖内部引用函数和未改动文件，未验证整套公开令牌、跨进程或编辑后的身份。

## 2026-12-16 · v0.3.2 开发基线

[v0.3.1](releases/v0.3.1.md) 对应 `8a94c1e4`，见[完整验证 #1077](https://github.com/YJBeetle/SWCLI/actions/runs/49745849200)和[标签运行](https://github.com/YJBeetle/SWCLI/actions/runs/49758293586)。[190 项盘点](operations.zh-CN.md)按实际契约区分操作范围和已观察到的入口。`tests/test_operation_inventory.py` 检查目录、SDK、上下文和分类总数。

- 文档注册表优化 `1001df81` 保留逐次同步和原生身份核对。五个已保存文档的单次解析从 25 次字段读取降为 5 次，列表含活动项从 30 次降为 26 次。数字来自测试替身，未量测真实总耗时。
- Windows x64 工作站在同一会话依次打开四个真实工程零件副本并核对活动文档及完整列表。均为只读、已解析、未修改、重建值 1。严格模式显式允许零件重建值 1 后，四份 STEP 保存错误和警告均为 0，源文件摘要不变，CAD 与任务正常退出。
- 用 `python scripts/ci/check_project_archives.py parts.zip control.zip changed.zip` 离线复核三份私有归档。后两份为独立工程图对照，同一图纸配 10 mm 模型可导出 PDF，换 12 mm 模型后尺寸随动且图纸标脏，严格导出返回 `SourceNotClean`，无 PDF。未覆盖尺寸滞后但图纸仍干净的情形。另用 `scripts/ci/check_project_receipts.py` 复核 #1077 的 STEP、装配及图纸重开记录。项目文件和原始日志不入库。
- 两个隔离环境分别从正式 0.3.0 用 pip 和外部加载的 0.3.1 更新引擎升级。首次引擎试验的输出参数名有误，另建环境复测得到 `updated`。pip 依赖检查通过，CLI 查询已是最新，SDK 与 MCP 可导入。0.3.0 自身没有更新命令，两个已发布版本之间的内置 CLI 升级仍待下一版。

## 2026-12-16 · v0.3.1 多实例重连及已保存工程图对照

产品提交 `4e2311d0`，分支 CI 49742237408 成功。以下为 winWorkspace 上的独立原生验证，使用自建实例及样件。

- 真实 desktop_main、Win32 托盘、TCP 服务和 COM 工作进程。模拟确认框依次拒绝 PID 328、选择 4332，确认新零件仅在 4332 中创建。关闭该零件并退出 4332 后，服务报告 HostDisconnected，托盘显示已断开且允许重连。通过控制器请求并确认重连 328 后，托盘显示该 PID，禁用重连。两次均为共享实例。旧 ID 返回 DocumentNotFound，因文档已先关闭，不能单独证明代际隔离。停止服务后 328 仍可读版本，随后由测试程序关闭。两个 CAD、桌面程序和任务退出均为 0。未实测人工点击或在线热切换。归档 SHA256 为 6066e5de40e9a1d8f84e1b019b41ddcab1bb47c108b6f985b28efdc4f5a17c07。
- 10 mm 零件与图纸保存均成功，首次制样在关闭检查失败，CAD 正常退出。新进程只修改零件至 12 mm 并保存。两个独立进程用同字节图纸分别只读打开两组文件，通过 daemon 的 execute_operation 调用严格 PDF 导出。原组显示 10 mm、modified=false、导出成功。变更组首次观察已显示 12 mm、modified=true，以 source-modified 拒绝且无 PDF。两组 NeedsRebuild2 均为 0，测试文件未改变。说明该场景依赖 SOLIDWORKS 自动更新及修改标记，未证明能识别所有未标脏的过期图纸。两组归档 SHA256 分别为 fb8d0ca6ed9f0c4c2b403a897daaff89c103765ce512393329e9788b97a791fa 和 3f5d74cb8a6d8bee6ab45084d3ca0c6b0bb5c6cb7348f02c91ec72afe80a4eb8。

## 2026-12-16 · v0.3.1 候选补测

文档列表仅在一次调用内复用快照。5 个文档且其中一个活动时，测试中的描述调用从 25 次降至 6 次。再次列举会重新读取，路径相同仍要核对原生身份。

winWorkspace 上的 SOLIDWORKS 2025 SP5 实测了两个独立进程的发现、目标锁定和分别附加，均为共享实例。首次 DispatchEx 返回同一进程被拒绝。未操作真实托盘菜单或验证完整断线重连。

使用自建工程副本完成零件和双组件装配的严格 STEP 导出。首次图纸样件哈希不符，在打开前拒绝。改用配对的单前视图后，宽度从 10 改至 12 mm，图纸重建前仍读到 10 mm，重建后读到 12 mm 且关联边身份一致，随后才用非严格导出生成 PDF。输入文件哈希不变，尺寸提示已恢复。未验证公开严格导出是否主动阻止旧图纸，也未使用客户原件。

以上原生观察基于版本号调整前的开发源码。原始归档 SHA256 为 a67d738fc0019e70dd910cec3b874fd60a67e742857584bbe45936c520cd3cf8，发布构建的 CI 待执行。

## 2026-12-16 · v0.3.x 稳定性首批候选

本地 `codex/stability-03x` 基于 CLI 更新候选 `586ad1c9`。托盘按 PID 逐个确认，当前会话列表变化中止，连接目标在工作进程和监督进程复核。交互选择仅测模拟接口，未实测多实例。结构检查内文档类型读取从三次降至一次。CLI 和 MCP 区分连接前失败与结果未知，不自动重放。MCP 通过 `swcli mcp serve --compact` 启用短文本，默认保留完整回执。用 #1072 的 13 条装配检查结果重新包装测试，文本 13870 → 1690 字节，结构化对象相同，未计客户端重复注入或实际 token。

便携 CI 合并安装步骤，手动和标签运行沿用两进程全清单，减少逐例输出。首次发现内部调用兼容性及隔离子进程加载另一份安装，随后修复默认 MCP 错误文本一致性与测试夹具。独立环境最终两组 2542 与 2799 项，跳过 15 与 22，其余通过。远端 CI 尚未运行。

默认 main 完整验证在复用标记前调用 `python -I scripts/ci/check_project_receipts.py <swcli-native-smoke目录>`。在 NAS Windows 临时目录回放 #1072 三份原生记录，核对两次 STEP、装配体插入与保存重开、工程图保存重开。模拟零长度输出、未插入组件、图纸需重建均拒绝。未启动新 CAD，未验证客户工程动态联动及图纸导出，不能用历史回放证明新版本原生通过。

## 2026-12-16 · CLI 更新候选

分支 `codex/cli-update-1216`，基于 `3c3691af`，新增[命令行更新](cli-update.md)。Windows 首轮端口超时，延长等待后确认直接覆盖运行中的 exe 会导致安装和恢复失败。已改为保留启动器、在同一文件系统暂存新版并回退目录。Windows Python 3.14 与 macOS Python 3.14 隔离环境用本地测试 wheel 和模拟发布响应验证故障回退、正常更新、同版跳过和 pip 卸载。真实 GitHub 0.2.10 与 0.3.0 的启动器不同，独立加载候选逻辑实测写入前拒绝，旧版仍可运行。尚未通过两个正式支持自更新的公开版本做端到端验证，未改已发版本。

## 2026-12-16 · v0.3.0 发布完成

[标签运行 #1073](https://github.com/YJBeetle/SWCLI/actions/runs/49720244018)与[主线普通 CI #1074](https://github.com/YJBeetle/SWCLI/actions/runs/49720244089) 均对应 `bff9bccc`。主线普通 CI 通过。已核对标签构建产物 `16961974740` 的 ZIP 摘要、wheel 与 sdist 的版本和源码。独立 Windows 环境安装该 wheel 后依赖检查通过，285 个包文件一致，CLI 和 SDK 均含零件 STEP 导出选项，MCP stdio 初始化和工具枚举成功。标签完整 SOLIDWORKS 验证和发布均通过。[v0.3.0 正式版](https://github.com/YJBeetle/SWCLI/releases/tag/v0.3.0)于北京时间 14:17 发布。独立匿名下载全部五份资产，复核大小、SHA-256、校验清单、来源提交及原生验证标记。wheel 和 sdist 与上述标签原包逐字节一致，发布说明与标签源码一致。下游依赖另行安排。

## 2026-12-16 · 后续路线备忘

`bff9bccc` 之后记录了发布收尾、命令行升级和通用建模计划。CLI 更新现已随 [v0.3.1](releases/v0.3.1.md) 发布，建模进展见[当前路线图](modeling-roadmap.zh-CN.md#当前进度)。原生专项默认使用 NAS Windows 环境，全量回归由 GitHub Actions 承担。

## 2026-12-16 · 标签复用主线完整验证（本地候选）

基于 `bff9bccc`，分支 `codex/reuse-native-release`。仅改[发布流程](tag-releases.md)，不改变 0.3.0 的发布任务。主线完整运行先核验回执，标签匹配同一提交时使用主线原包及原生证据，下载前后核验来源。无匹配走标签完整验证。旧 #1072 回放通过 25 份回执校验，因缺少新步骤按预期未入选。跨运行下载及发布尚未在 GitHub 实跑。

## 2026-12-16 · 0.3.0 发版准备

[变更说明](releases/v0.3.0.md)基于主线 `93196cad`。与 v0.2.10 对比，生成 SDK 操作由 140 增至 190，原操作均保留。此数包含只读检查和限定样件的操作。主线[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49617326373)和[完整 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49617401222)均针对版本调整前的提交。版本准备不创建标签，不发布，最终发布需另核源版本、分发包与原生验证结果。

## 2026-12-16 · S14 固定扫描切除公开 SDK 写入

本节更新下方早期 S14 筛查结论。[使用范围和工程判据](design/tangent-sweep-cut.md)。产品 `101d572889daf8bce0c6bd511cb32ffa49a798bf` 的本地 wheel 与 285 个源文件逐字节一致。原生 Windows x64、SOLIDWORKS 2025 SP5。

- SDK 对独立干净母体单次 CreateFeature，读回 SweepCut，校验后另存、关闭。新 CAD 以 resolved/read-only 打开同字节副本，核对原生定义、两草图、作用域、拓扑和几何。两个进程的读数一致，剩余体积 46101.891567 mm³，精度 2 下比解析值少 0.225161 mm³。出口 128 点最大径向偏差 2.333 µm，拟合残差峰值 0.0124 µm。两阶段所有受监督进程与任务退出 0，无强制回收。重开由原生只读程序完成。未验证 CLI/MCP 实机写入、跨进程旧引用或连续曲面全域。
- 首版 `22069d40` 已创建，但选择访问时作用域比对失败，未保存，测试宿主强制回收，退出 1。修订版在切前捕获持久引用，回滚和重建后分别解析、双向核对，未重复使用失败件。
- 第二台 x64 机器两次独立私有建模得到相同工程采样结果。两轮均未保存，原解析标准失败，CAD 退出 0，任务退出 1。另有首台机器私有保存和独立只读重开通过。未发版。

| 证据 | SHA-256 |
| --- | --- |
| 产品 wheel | `f407be65e8746d5f318e4eb8f666d59e4559620c89a981847cdb6c0f04cdde9f` |
| SDK 失败首轮 | `97ecc6e3f79de62d187e523da5cd339b91e96fccefc6e23fb03db1e1cb5895f3` |
| SDK 写入 | `fd6d46f18009dfe1487306f3d2af8d6b15d77e571f5dbb9a27eacf290aedee4f` |
| 保存件 | `7861a0711ba5eb9c054f5d9436e4475bdf3332922c3d097a639679a247f932f2` |
| 独立重开 | `adb3f46da9b2294f1f28ab0f1bc2c851e345dac78a875bd85de5a33d5ca65856` |
| 第二台重复性 1 | `bb0a1adbfaa73f541c21f6cbe01d4a1bffd4c11d2d544f64b79b2980debc8e06` |
| 第二台重复性 2 | `3769b1a2790a4553190c239f2ee9117c5329576ade816dfc1898fcf8a5886c5c` |

## 2026-12-16 · 公开写入与工程公差评估

本节更新下方两个早期试验的结论。基于 `97af36d4`，两台原生 x64 Windows 工作站使用 SOLIDWORKS 2025 SP5。D9 与 R13 通过各自候选的公开 SDK 实测，合并后重新验证原始回执。CLI、MCP 只做便携验证。S14 仅增加工程筛查。未发版。

| 项目 | 实测结果 | 适用边界 |
| --- | --- | --- |
| [D9](design/drawing-dimension-candidate.md) 写入 `b8c4671b` | 单个 10 mm 水平尺寸，模型边附着唯一，无数值覆盖，输入提示恢复并核对。修改标记为真，戳仍为 103 | 仅指定前视图和模型边，不保存。干扰边、独立重开未验 |
| [R13](design/revcut-candidate.md) 写入 `19e4125a` | 单圆柱切除 90°，去料 2199.11485751285 mm³。作用实体双向一致，五层材料计数 30、27、27、27、30。由调用者另行保存 | 全局集合差、Check3 及公开三路完整验收未覆盖 |
| [S14](design/tangent-sweep-cut.md) 筛查 `060fd714` | 高级平滑样本符合 3 µm 设计半径误差及 0.25 mm³ 体积误差等联合限值。保持相切样本缺入口和相切处解析圆，拒绝 | 两份试验均未通过原严格判据。出口为非圆边，公开创建仍拒绝 |

D9 与 R13 写入的 CAD、daemon、worker、launcher、任务退出均为 0，无强制。两个原始 ZIP 的 SHA256 如下。

```text
D9  84f56740ac0b6009e81823490aa01779aa84fc89a5ac66325f884f934cfc2506
R13 29533771fca7ab45b3069e826ecbbdebf2b08af2f03a6edf09862d163b85c842
```

R13 保存件 SHA256 为 `79dc93dc566593ee76c023bc35b4bd81b66229caa6d2e02eb48aa65ea2695bc1`。独立 CAD 只读重开后，原生定义、轴、作用实体和 150 个位置与写入结果一致。显式选择访问后戳 146 → 148，文档仍干净，副本摘要未变。该次直接原生观察的全部进程自然退出 0，原件 SHA256 为 `d7b81ab35165260e8eb9b347bfd64981b6468c22b09ec7060ea5ddaa292fe5bd`。

联合专项 202 项、共享请求和结果检查 24 项通过。SDK 生成、严格类型和 64 个消费者拒绝用例通过。工程筛查重放与两份原件的复算报告一致。合入后由主线统一触发一轮完整 CI，主导者在结果明确后复核清理。

## 2026-12-16 · 双机原生写入试验

基于 `97af36d4`，两台 x64 Windows 均使用 SOLIDWORKS 2025 SP5。以下更新取代上一节的私有试验进度。三个公开写入入口继续拒绝，未增加菜单覆盖计数。

- D9 `ac027357` 内部函数在独占样件上创建水平尺寸。源宽 10 → 12 mm，尺寸跟随至 12 mm。前视图右移 1 mm 后标注同向移动 1 mm，尺寸未覆盖，附着仍唯一。已恢复并核对输入提示。未保存，干扰边及重开待验。
- R13 `bac4c0a5` 内部单实体分支创建 90° 旋转切除，切除量 700π mm³。保存后独立进程只读重开，复核轴、单体作用范围、5 个截面和 150 个位置。显式访问选择并释放后更新戳 146 → 148，文档仍干净。保存件 SHA256 `c7746d2b63c89d1ece322acc2e8e8574fef0c106edb80531279e32c26ae3661f`。仍缺全局集合差、Check3 及公开三入口验证。
- S14 `25d9cdd2` 私有对照分别开启 MaintainTangency 和 AdvancedSmoothing。均创建 SweepCut，最高精度剩余体积较解析值分别低 0.218630 和 0.225161 mm³，出口 128 点最大半径偏差均约 2.33 微米。两轮均在体积检查失败，未保存，CAD 自然退出 0，任务退出 1。后续将作用范围数组、数量及原实体和当前实体双向身份检查加入内部候选，仅完成便携验证。保留原几何判据。

联合专项 179 项通过。以下列出原件 SHA256，按 D9、R13 写入和重开、S14 两次对照排列。

```text
D9          2ede734b03f75ec035d4643664168530b898171a88d2ea6757b177b534f37331
R13 writer  0a0a7db14db8925f1e4bbe7566ac7e15cb19baa082f000484036cfe40e05980b
R13 reader  b74a2cfc733acaba57c9f82591e1787eb66579c8c85d7e2003765aa4cbcdcff1
S14 tangent 256059ac8656539fe2670a6f9e3854029d9f19e96e4489da3cb6d0b9762670ad
S14 smooth  fe467df7d2795e8d2be8c97172dda2ee122a34b9d6c1517e174720c1ac9a8d9e
```

## 2026-12-16 · 工程图尺寸和两种切除的联合验证

基线 `6a7322fc`，整合 D9 `c17a3eaf`、R13 `fc0fc513`、S14 `6c3ca987`。共享操作目录已重新生成 SDK，联合专项 168 项、严格类型检查与 64 项错误输入检查通过。工作站结果来自各自的原始样件。下方各分支历史记录中的待办以本节为准。

| 入口 | 可复核结果 | 仍未开放的写入 |
| --- | --- | --- |
| [D9 工程图尺寸](design/drawing-dimension-candidate.md) | `drawing.dimension.preflight` 只读检查模型边与视图。私有样件的标注随宽度 10 → 12 mm 更新 | `drawing.dimension.create` 拒绝。未验证保存重开、视图移动及干扰边 |
| [R13 旋转切除](design/revcut-candidate.md) | 单实体私有样件的 150 个采样位置和切除量与预期一致 | `feature.revolve-cut` 拒绝。实测作用范围与现有定义检查不一致 |
| [S14 扫描切除](design/tangent-sweep-cut.md) | 私有样件出口的最大采样偏差约 2.33 微米 | `feature.sweep-cut` 拒绝。解析圆与体积检查未通过 |

三项均不增加菜单覆盖计数。完整 CI 检查主线回归，不能代替以上写入专项。

## S14 工作站出口与体积复核

离线函数 `sweep_cut_profile.analyze_outlet` 核对闭合及单圈采样顺序，分别计算设计圆误差和拟合残差。128 个独立采样点复算一致，63 项相关测试通过。不能由离散点推断连续公差或修改原体积判据。

[实测记录](design/tangent-sweep-cut.md#windows-x64-工作站的几何反例)显示最高精度体积仍不符，出口相对设计圆的最大采样偏差约 2.33 µm，主要来自中心偏移。相对拟合圆的最大采样残差约 0.01242 µm。原生边仍未被识别为解析圆。独立对照中 MaintainTangency 默认关闭，未重复创建。现有 test_sweep_cut_once 已覆盖两种失败，公开写入继续关闭。

## 2026-12-15 · S14 单次私有切除观察准备

基于 `6416d9bd9eb016e589346379c99bea2b7ea8ed7a` 及工作站归档 `656199681110408de8f1366657e73c55fe856fb666f352780bc9ed21fffd950d`。上一轮母体、相切路径、Mark 1/4 与七项属性读取成功，未提交定义上 `IsBossFeature` 异常（HRESULT -2147352567，SOLIDWORKS 61704），未调用切除。CAD 自然退出 0，worker、launcher、任务 1，整轮失败。已在同分支准备新件单次私有对照，公开守卫不动。包括 [单次对照](design/tangent-sweep-cut.md) 的 72 项本地专项通过，新对照尚未上机，未提交任何产品变更。

## 2026-12-15 · S14 私有制样与定义观察

从 `401fae8c0f4e7822ddfa501b2f060a153ae730f1` 独立检出 `s14-next-1215`，分支 `codex/s14-next-1215`。仅准备工作站离线验证入口与测试，公开写入仍拒绝。工作站由主导者串行调度、复核和清理。

[私有探针](design/tangent-sweep-cut.md)对照 SW 33.5.0 安装类型库准备一次未提交定义观察。61 项离线专项通过，未运行 CAD、SSH 或 CI。尚无新原生结果，不放开切除或保存，无菜单覆盖变化。

## 2026-12-14 · S14 两段相切扫描切除候选

基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`；独立分支 `codex/astra-s14-1214`，代码候选 `93ac8ccefa57301adf554f39e7b61e64022d788c`。[实现与边界](design/tangent-sweep-cut.md)已接入 CLI、SDK、MCP、严格文档/CAS/租约、两段路径与精确母体核验、单次写入和失败回执。

[该代码 SHA 普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49172388103) 成功：Windows Python 3.9/3.14 各 4452 项（分别跳过 21/12 项），打包、安装检查及 SDK 类型检查通过；原生/发布作业跳过不算通过。本地 49 项 S14/脚本/既有扫描、177 项公共集成通过；生成检查、SDK 严格类型及 49 个类型拒绝用例通过（mypy 1.19.1）。本地全量首轮长时间未结束后中止，日志有未定位 E 标记、无终态 traceback，不声称本地全量通过。分发包构建通过，215 个产品 Python 模块与代码候选逐字节一致；本地原始日志与包留在任务隔离检出，不作为原生证据。

**原生启用阻塞**：生产门禁固定 `SweepCutNativeContractUnverified`，在选择/创建前拒绝，无用户解锁选项。mock 管线通过不算 native PASS；Windows 脚本仅交付类型库取证与三路门禁拒绝检查，未运行。本候选不增加菜单覆盖。尚待安装合同/方向/作用域校准、公开只读再发现和新进程保存重开成功 runner。Codex 统一原生调度、复核整合和清理；本轮未操作 CAD/VM/SSH、工作流、合并、发布或清理。

## R13 工作站材料分布复核

私有脚本 `revcut_autoselect.replay_static_geometry` 从原始交点重算各层材料分布，核对参数、选中对象、单体范围和质量属性。切除后各层保留 30、27、27、27、30 个采样位置。68 项相关测试通过。保留原定义拒绝。

58dcf7e3 的[轴向采样](design/revcut-candidate.md#单实体作用范围与轴向采样实测)在切除前后各验证五层共 150 个位置，母体 60 个交点和结果体 66 个交点均匹配。67 项离线专项通过。私有几何检查符合预期，原定义检查与公开写入仍拒绝。未保存，未派发完整 CI。

## R13 静态几何实测与轴向采样

工作站 463c8148 的单次 RevCut 在原作用范围拒绝后，附加读取确认单体健康、去料 2199.11485751285 mm³、表面积 5300.884539600076 mm²、质心 (−0.6032980763, 5, 0.6032980763) mm，均符合预期。原件摘要 a8d8aa2353ae02e89de6691c5f616f2e0c21a8b7538451769c38a6891c06d60c，CAD 自然退出 0，worker 与任务均为 1。

新增仅私有的 30 条轴向射线，每条在五个高度判定有无材料。母体必须先返回 60 个有序出入界面，切除后预期 66 个。逐射线核对命中坐标、标记及法向。有限点不能替代完整截面、集合差或保存重开证据。

## R13 私有静态几何对照

仅在原定义拒绝且所有字段与 000138cf 实测值逐项同类型相等时，补读单实体、健康、体积、表面积和带符号质心。测量前后检查文档状态，不触发额外重建或第二次选择访问。保留首错，不升级原生资格。公开操作不变。

## R13 旋转切除作用范围实测

在独立 Windows x64 工作站用 `000138cf` 在新副本上取得 90° RevCut。FeatureScope=true，AutoSelect=false，作用实体计数和数组长度均为 1，该实体和原目标双向 IsSame 均为 1。原构造轴也双向匹配，有序端点为 (0, −5, 0)、(0, 15, 0) mm。由于请求作用范围为 false，原检查继续拒绝。未进入重建后几何检查，未保存。CAD 自然退出 0，worker 和外层均为 1。原包 SHA-256 为 `9f199951d5d742dec71b1e6ec17ad1eb03ae7af2dda812a2af3af38a640160b2`。此前两个封包问题均发生在 CAD 启动前。

## R13 旋转切除作用范围诊断

工作站上 61a0ec2c 仅切换 Merge 后得到 RevCut，角度为 90°，FeatureScope 读回 true，与请求的 false 不符。未保存，CAD 正常退出，监督任务失败。下一轮仅在原选择访问内记录作用实体数量、数组与目标的双向身份，以及轴的身份和端点。即使身份一致，原定义校验仍拒绝。公开创建继续关闭。

## 2026-12-15 · R13 轮廓复核完成，选体对照待执行

`73cc08f6` 的冻结母体只读复核确认单闭环、四线一一归属及单一区域，源文件和副本摘要未变。仅准备[第 20 参数独立对照](design/revcut-candidate.md#自动选体对照)，尚无该对照工作站结果。原切除 NULL 及只读选择类型不符的历史失败保留，公开写入保持关闭。

## 2026-12-15 · R13 只读轴类别与轮廓观察

`d11eb2e9` 在冻结母体的独立只读副本上发现草图 mark 0/type 9、轴 mark 4/type 24，按顺序及 mark 的双向身份均匹配。诊断期望 type 10，故保留该轮失败。新增[轮廓和区域观察](design/revcut-candidate.md#只读轮廓对照)只读脚本及负控，尚未上机，不重复切除。公开写入仍关闭。

## 2026-12-15 · R13 制样成功，私有切除返回空对象

基线 `6029a70d` 在独占 Windows 工作站制样成功。独立进程打开等字节副本后，私有 `FeatureRevolve2` 调用一次返回 NULL。未另存、未重试。详见[只读选择诊断](design/revcut-candidate.md#只读选择诊断)。分支 `codex/r13-selection-audit-1215` 仅增加诊断及离线测试，保留原参数与公开拒绝合同。诊断本身尚未上机。

## 2026-12-15 · R13 工作站制样

分支 `codex/r13-fixture-1215` 从 `6e447119d6f64c5c8cd4a55e278ae03e889dcfb8` 接续。新增[私有制样与单次探针](design/revcut-candidate.md#工作站分阶段制样)及离线负控，未动产品、公开拒绝合同和 CI。独占 Windows 工作站线程负责受监督运行，主导者负责复核、整合与清理。本次未运行 CAD。

## 2026-12-14 · R13 RevCut 候选（未原生验收）

独立分支 `codex/astra-r13-1214` 基于 `bfa9cc751798550769ff2d7ce00f8577a193b92a`。已实现[产品候选与 Windows 专项](design/revcut-candidate.md)：CLI/SDK/MCP 的严格上下文合同、私有单次 RevCut 创建与定义回读、负控和 writer/reader 脚本。公开创建因切除校准缺失保持 `RevCutNotCalibrated`，零激活/零选择/零创建；未增加菜单覆盖。便携测试不代表原生通过。Codex 负责原生调度、独立复核、整合和唯一清理；本分支不修改工作流、不派发原生、不合 main、不发布、不清理。

## D9 宽度驱动的动态标注观察

离线执行 `python scripts/ci/gate_support/drawing_dimension_follow.py <原件ZIP>` 可复核模型宽度、当前边唯一匹配、标注附着、未覆盖的读值及两次提示开关恢复。37 项相关测试通过。仅适用本次未保存的私有观察。

Windows x64、SOLIDWORKS 2025 SP5，独立私有夹具，不保存。原种子只有 3 mm 拉伸深度，没有可直接编辑的草图宽度。新副本上增加水平驱动尺寸后，一次将宽度从 10 改至 12 mm。初轮原持久引用能解析到 12 mm 边，但与重建前旧 COM 对象双向比较为 0，按原判据停止。保留失败原件摘要 4954b1b15d73bd9b1b49efb9a6fe1fd387f7225387253b798f226c3de0d8bfa4。

新副本的独立观察仍记录旧句柄拒绝。原引用的解析结果与重建后重新枚举的 12 条模型边中唯一一条双向匹配。重建工程图后，原显示标注的 SystemValue 从 0.010 m 更新为 0.012 m。两次 GetOverride 均为 false，附着对象对当前视图边及反查模型边均双向匹配。模型和图纸各自的输入提示保护均完成原值恢复及读回，磁盘文件摘要不变，CAD 和监督进程正常退出。原件摘要 7d2f88e5d242a76d52ba98da6e8482b8bc00d1c0649e3392689d66ac00bf3ae1。

此结果仅覆盖单一前视图及一次源宽度变化。原身份判据未改，未证明视图移动、干扰边、保存及独立重开，公开创建继续关闭。

## D9 工程图水平尺寸的静态观察

Windows x64 工作站 SOLIDWORKS 2025 SP5 私有实验。固定前视图比例 2:1，目标模型边长 10 mm，投影长 20 mm。一次水平标注返回非空对象，SystemValue 为 0.01 m，唯一附着对象与视图边和反查模型边分别双向 IsSame 为 1。GetSystemValue3 的当前配置和指定配置读数均为空，类型信息读取报无效索引。原验证失败，CAD 自然退出 0，worker 和外层均为 1。尺寸输入提示在调用后立即恢复并核对。原包 SHA-256 为 `57857b8322dc17e188390a4a5bcfde3965fc27b4207ae8bd02cb65d689490d83`。

本次未保存、未改模。静态附着不能证明改模后自动更新或保存重开后仍关联。此实验使用独立夹具，未开放产品创建。

## D9 只读预检整合候选

从主线 6a7322fc 整合 fc636fc9，复用三入口的请求与回执校验。工作站对原 fc636fc9 SDK 在只读副本验证可见边映射、投影两端和输入提示开关，源与副本摘要未变。整合后 69 项专项、SDK 生成、严格类型及 61 个拒绝用例通过。CLI 预检文本列出目标边、投影端点和输入提示状态，明确创建关闭、关联未验证。新增文本与 JSON 回归通过，尺寸创建仍在进入原生调用前拒绝。后续私有观察不自动授权产品写入。未推送、未发版。

## SDK 线性阵列输入兼容性

基线 6a7322fc。保留 v0.2.10 的 float 输入，生成方法和请求模型都能接受 10.0。运行时仍只接受 8 或 10，返回模型和写入逻辑无变化。52 项专项、SDK 生成、严格类型和 59 项类型拒绝检查通过。仅本地候选，待下批整合。

## 2026-12-15 · B10 与 E22 合并验证

以主线 `69f76af7` 为基线，整合 B10 `7bea715c`、E22 `edd9a410`。CLI、SDK、MCP 共用请求与回执的关联校验分派。普通安装包来自 `a83a5b1732c30efb146828bd3c5ad7e982640a69`，SHA-256 为 `2290d965e4db96ecabda1a3de48fc1436028b5fb822d98b8cffcb2bfe389cb1c`，274 个产品文件与提交一致。合并后 157 项专项、59 项打开与命令行测试、SDK 生成和严格类型检查通过，含 59 个类型拒绝用例。

在原生 Windows x64 工作站用同一个普通 wheel 验证以下 SDK 路径。四个阶段的监督记录都成功，未强制结束进程。

- [B10](design/boolean-subtract-candidate.md) 在固定双盒源件上取得写入资格，生成一个 CombineBodies，主体减少 480 mm³，余 11520 mm³。验证后丢弃临时改动。原包摘要前缀 `c2a1b6b496db`。
- [E22](design/drawing-sheet-edits.md) 拒绝非活动页含线的文件，未写入。在 Alpha、Beta 空图副本上改名、保存并由独立进程只读重开，名称、页序和活动页一致。原包摘要前缀依次为 `990c8d143cba`、`d145e01ddc41`、`0c84357800fd`。

两项只接受文档列出的确切样件，安装包不附带这些文件。本轮未验证 CLI、MCP 原生写入、布尔差保存重开及另一份空图模板，未开放通用布尔差或图页重排。以下为整合前分支记录，按各自基线理解。

## 2026-12-15 · E22 已验证模板副本的活动页改名候选

[使用说明](design/drawing-sheet-edits.md)限定两份空图的同目录独立副本，显式可写打开、独占隐藏宿主、同会话租约和一次性改名。普通安装候选已移除私有包路径和清单依赖。前两轮私有 SDK 已验证两份样件的保存及独立重开，非活动页含线会被拒绝。普通安装复核见上方合并记录。重排及任意用户图更改均拒绝。

## 2026-12-15 · E22 早期双页空图结构验证记录

**仅供隔离实验，不合入主线或发布。** [结构验证候选](design/e22-private-rename.md)绑定监督包内的源与副本、会话、活动页和一次改名。固定空图已通过 SDK 保存及独立只读重开。新样件验证待执行，重排仍拒绝。

## 2026-12-15 · E22 空白双页原生观察入口（未执行）

私有脚本 `scripts/ci/observe-sheet-edits.py` 只接收监督器已验证的独占隐藏实例与全新目录。工作站 33.5.0 类型库中 ISheet.SetName 接收 BSTR、无返回值，IDrawingDoc.ReorderSheets 接收 VARIANT、返回 BOOL。数组封送暂以 VT_ARRAY | VT_BSTR 做一次观察，实机结果待核。只允许固定双页空白图同字节副本，依次改名、重排、另存。仅在外部核对进程正常退出及保存件摘要后，另起独立宿主只读重开。记录页 ID 是否相同，不据此声称跨进程身份。负控覆盖样件、宿主、模型视图、页替换、返回值、另存警告及重开偏差。

公开写入守卫保持关闭。空白图不覆盖模型视图归属和关联，不能授予产品写入资格。未执行原生、远端 CI 或发布。

## 2026-12-14 · E22 图页编辑候选（原生更改阻塞）

基于 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，候选分支 `codex/astra-e22-1214`。[E22 产品说明](design/drawing-sheet-edits.md)及独立合同、Windows 只读前检、CLI/SDK/MCP、负控与 Windows 拒绝 smoke 已实现。仅支持同进程元数据观察与精确 no-op；实际 rename/reorder 固定拒绝，不能视为原生编辑完成或新增菜单覆盖。

本地 E22 与既有导航专项 29 项通过；完整回归、类型检查与普通 CI 结果由对应候选提交及任务状态记录补充。本轮未执行 Windows/CAD；原生绑定、完整多页视图身份及独立进程保存重开仍是 P0。Codex 负责原生调度、复核整合与唯一清理；未改工作流、未派发原生、未合 main、未发布或清理。


## 2026-12-15 · B10 普通安装受限创建候选

基线 `7ea2e21b`。旧私有 SDK 原件已复核。普通构建候选限定[原始双盒文件、独占 x64 宿主和单次票据](design/boolean-subtract-candidate.md)，不自动保存。CLI、SDK、MCP 共用动态准入和失败状态。下一步为独立工作站以正式构建新副本验证。当前不增加菜单计数。

## 2026-12-15 · B10 固定双体 SDK 候选

基线 `bdbdc92f`。已复核[私有原件和限制](design/boolean-subtract-candidate.md)，将 COM 接口、工具数组、两角色原始引用、回滚与释放戳、几何及消费结果核对纳入候选代码。当时普通构建始终拒绝创建，尚待独立受监督 SDK 验证。未更新菜单覆盖，未发布。

## 2026-12-14 · B10 开发候选（未原生准入）

基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，隔离候选分支 `codex/astra-b10-1214`。本对话独立实现，[产品候选与验收边界](design/boolean-subtract-candidate.md)包括 CLI/SDK/MCP 两项操作、原生角色观察、短期单次票据、一次创建候选链、失败回执保真和 Windows 守卫专项。公共接线最小化；Codex 负责原生调度、独立复核、整合和唯一清理。

原生准入保持关闭：SAFEARRAY、回滚角色和消费语义尚未校准，`feature.subtract` 明确零创建拒绝。替身测试不计原生通过；保存重开及续编未实现，不增加菜单覆盖。未派发原生、未改工作流、未合并、未发布或清理。

产品代码 `0fdc4e27f3dc12c9399f901fd0ea0af978867efb` 的[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49173428554)成功：wheel、Windows Python 3.14 / 3.9 均通过；每种 Python 分两片共 4451 项，分别跳过 12 / 21 项。B10 34 项在两种 Python 均通过，SDK 生成、严格类型及 46 项消费者类型拒绝通过。原生作业跳过不计原生验收。

本地最终 B10 34 项通过；最终容差负控加入前加载的完整复跑为 4450 项、37 项跳过，均通过。首轮全量曾因缺 PyYAML 导入错误及既有子进程 deadline 用例失败而不通过：按现有 CI 依赖补齐，原时限用例独立复跑通过，未放宽既有测试。保留各轮原始证据，由 Codex 继续 N0 原生准入与完整拓扑/重开复核。


## G19 与 CI 性能优化整合

以主线 cb394ea6 为基线，合入 G19 与 0b72967d。工作站单实体零件完成 7 个字体字段与 12 次制图标准转换，分别保存重开 3 和 7 轮。字体组全部通过，标准组业务成功但新增字节码触发私有安装清单校验，外层退出 1。两项均保留原件。主线全量回归另计。

## G19 两线垂直

工作站原生 AMD64 的 `999b0d941e340ea246aae738ae3928e35d8f4fa4` SDK 单次创建、保存和独立只读重开通过。单次关系调用、类型 8、两条关系线、端点几何及重开文件 SHA 均已核；writer 与 reader 的 CAD、daemon、worker、外层任务均自然退出 0。原始归档 SHA-256 分别为 `045683759c722cd7ba8c799c2865fb79de6a1e1ba5f46868d3ab786b74f2f5c2` 和 `f610c523df75c241af2e15f7ca99e554d80990da88b7e1a3ba92774bdf5de672`。此为 SDK 定向验证，CLI/MCP 和完整验收仍未覆盖；先前失败保留。

独立只读检查候选：以 e76fef6b 为基线，在没有创建时原句柄时，仅用两条枚举线各自的原生持久引用解析出规范对象，再严格核同草图、完整快照、两线及四端点双向身份，逐项核对两组关系数组各自的持久引用和一一对应。未知状态拒绝；局部 ID 与几何只选候选，不独立证明身份。便携负控和工作站实测须分别记录；未改变公开合同，未经新原生证据不标记通过。

工作站 98f9ae12 观察到关系包装对象双向 IsSame=2。新候选仅在该情形核验两侧完整的两线绑定及零到一的唯一关系图，不认定包装对象相同。待工作站验证。

原生 x64 工作站 SDK 首轮创建两条线并调用一次垂直关系，关系数组与原线身份未能匹配，未保存。增加数组名、位置与快照差异诊断，保留严格身份核验。

工作站隔离诊断显示，两组关系数组对象直接对原线双向 `IsSame=0`，但各自持久引用均能解析到唯一对应原线，端点与草图身份双向吻合；`IsSamePersistentID` 动态调用失败，不用于判定。现有精确候选仅在直接比较明确双向 0 时尝试完整身份链；严格核同一草图、线型、同序端点及交叉非同、局部快照、双方持久引用独立解析和两数组一一对应。未知值、异常或缺少任一条件都拒绝。新候选原生验证待执行，原失败归档 SHA-256 `db0a89c5a4073c5d4032b5938c31090ee202b2f6e73dae7c55f7069bae866299` 保留。

[二元垂直约束](design/perpendicular-lines.md) 是独立候选，要求原生 AMD64 Windows。修正专项脚本对创建、租约、保存、只读重开和草图 ID 的调用。未纳入菜单计数。

## 2026-12-15 偏好测试分组回归

基线 cb394ea6。仅 main 手动 native_full 且 main_acceptance 为 none 时启用分组持久化。常规 GB 模板三类文档的字体保存重开由 21 轮变成 9 轮，制图标准由 36 轮变成 21 轮。保留 36 次双向切换、每字段冲突与同值检查，并对不落盘的中间值独立读取。每次实际重开仍核对只读拒绝、只读和可写快照、清洁状态及文件摘要。

分组不会单独验证全部中间值的持久性。标签、发布、专项和直接运行 verify-document-preferences.py 默认走逐项验证。分组回执记录 persistence_mode 和每个用例的 persistence_steps，不能代替完整逐项专项证据。#1061 使用旧配置，新分组 Windows 实跑待核。

## 2026-12-15 · 完整 CI 成功后精简事件日志

四类文档请求增量读取原生记录并校验最终前缀。标注、字体、显示及制图标准的短写请求按 300 秒预算检查剩余租约，保存及关闭沿用原预算。旧运行 #1058 回放核对 820 份请求证明，预计少 471 次续租，未计为实际 CI 提速。

[恢复入口与限制](verification/modeling-journal-replay.md)适用于普通手动主线完整回归成功后可逐字节恢复的建模事件日志。保留最终 JSON、原生 stderr、失败和发布原件。离线回放 #1058，17 份日志替换为 6,838 字节索引，恢复后 618 个原始文件摘要逐项一致。

## V21 工作站前视样件

中文前视名与标准旋转已核，原只读检查在图页草图处拒绝。新候选仅允许当前图页首个 Type 1 伪视图自己的空草图，双向核对身份并排除模板与其它编辑。aad97886 在工作站通过 SDK 生成并保存对齐上视。写入脚本误读保存前状态，强制清场且整轮失败。独立进程只读重开，前视、上视、变换和母视身份与创建回执吻合，源与图的摘要不变，进程正常退出。母移子随及 CLI、MCP 未验。

## 2026-12-14 · V21 增量投影视图候选

基于 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，独立分支 `codex/astra-v21-1214`，本对话独立实现。[V21 产品与原生验收边界](design/projected-view-v21.md)包含 inspect/create 公共合同、独立原生 adapter、120秒一次性票据、CLI/SDK/MCP 回执绑定、负控及 Windows 阶段执行器。仅限既有 Named 前视到对齐上视，第一/第三角按固定50 mm偏距；未知原生行为拒绝。旧右视图接口不放宽。

当前为可测试产品候选，原生验证尚未执行；普通 CI 和模拟 COM 不能替代母移子随、保存关闭、新CAD只读重开及自然退出原件。`native_verified=false`，菜单计数不变。未改工作流、未合 main、未发布。Codex 负责原生调度、复核整合和唯一清理。完整候选 SHA、普通 CI 与本地测试终态写在任务私有 V21 状态文件；不在仓库记录私人线程或机器绝对路径。

## 2026-12-15 F17 提交后复核

33fe85fd 的工作站隔离对照中，单次写入 0.003 m 后属性仍为 0.002 m。一次 ModifyDefinition 和重建后新定义为 0.003 m，几何半径 3 mm。对照未保存编辑件且强制清场，不算正式通过。

新候选按 33.5.0 类型库显式写入双精度半径。暂存期只接受精确旧值或目标值，复核全部模式、原边、支撑与租约。提交一次后仍须重新获取定义并确认 3 mm 和完整几何，失败不再写入。fffd7b96 在 x64 工作站以 SDK 单次提交并保存 3 mm 圆角，原验收脚本误查保存前状态，强制清场且整轮失败。fd050769 修正了保存状态核验。新进程只读重开同字节副本，实测半径 3 mm、7 面、体积 11980.685834705771 mm³，各进程自然退出。尚未跨进程核实原边身份和完整定义。

## 2026-12-15 · F17 暂存半径

e7f457cf 在工作站完成 2 mm 基线保存，尝试设置 3 mm 后定义半径不符，未调用 ModifyDefinition。新增 setter 后即时半径检查，区分即时读值与完整定义复核，仍要求两者都符合目标，禁止失败后提交或重试。

## 2026-12-15 · F17 租约内选择访问

4235cb5a 的单次 SDK 新件通过了 2 mm 圆角定义、邻接和切向读取，选择访问期间仍按访问前戳校验，写前拒绝。原戳 148，释放后 150，未执行半径 setter 或提交，监督程序强制清场。修正版在访问前、访问中、setter 和提交前复核同一租约和上下文，要求进入回滚及释放各增加一戳；最终读回独立检查。89 项圆角测试通过，该候选仍需 Windows 实测。

## 2026-12-15 · F17 原生面列表

SDK 生成并保存 2 mm 圆角，编辑预检因 GetFaceCount 缺参数停止，未写半径。按装机类型库显式查询单半径面列表 0，要求严格整数零。修复后待复测。

## 2026-12-14 · F17 圆角半径候选（未原生验收）

基于 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，分支 `codex/astra-f17-1214`；隔离检出可移植位置 `DockerSW/.private/swcli-dev-1214/F17/SWCLI`。已实现 [`feature.set-fillet-radius`](design/fillet-radius-edit.md)：同会话/租约创建的准确单边圆角一次 2→3 mm，CLI/SDK/MCP共享合同，独立原边/支撑面身份、完整边面邻接/相切观察、部分失败及一次性绑定。公共文件仅注册接线和生成 SDK。

定向回归 83 项通过（含 F17 专项 34 项）、SDK 生成/严格类型与 46 项消费者负控通过，wheel 构建成功；完整便携回归及普通 CI 终态跟踪在私有 `F17-status.md`。Windows 专项脚本已提供但本轮未运行，也未修改工作流。getter/回滚戳/引用存活和完整独立只读重开尚待原生校准；未知行为严格拒绝，不增加菜单覆盖，不宣称已通过原生验收。Codex 是原生调度、独立复核、整合及唯一清理人；本对话不合 main、不发布、不清理。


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


## 2026-12-14 · D9 候选（原生创建仍阻塞）

基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，独立分支 `codex/astra-d9-1214`。[D9 产品候选](design/drawing-dimension-candidate.md)已接入 CLI/SDK/MCP：只读预检当前绘图、视图、源件和精确模型边，创建入口在原生探测/setter 前明确拒绝。预检成功始终 `ready=false/native_verified=false/association_verified=false`；无写票据、无解锁标志，不增加菜单覆盖。实际创建、动态传播和独立只读重开尚缺原生 G0 校准，不能作为已实现的关联尺寸验收。

本地新增 27 项 D9 测试通过，安装项目后复测的 87 项针对性/相关回归通过；SDK 严格类型与 48 个消费者类型负控通过，独立 wheel 安装/CLI/SDK/零 COM 拒绝冒烟通过。首轮全量因未安装项目和缺 PyYAML 出现环境错误；补齐隔离环境后，产品提交 `671ad7f7726cacd1fc50bb1d06bcac57801c06f9` 的本地全量 4444 项中 4398 通过、46 按平台/可选依赖跳过。后续修正专项文档与测试中的 HOST:PORT 示例、固定 CLI UTF-8 模式并逐字节保留超时输出，补充超时不重试负控；最终 D9 针对性测试 28 项通过，产品源文件与原生范围未改。候选完整 SHA 和普通 CI 终态以派单指定的 D9 状态文件及私有日志索引为准。本轮未接触 CAD/Windows/VM/SSH，未改工作流、未合并、未发布、未清理。Codex 负责后续原生调度、独立复核整合和唯一清理。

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

## 旋转切除 Merge 对照

工作站 570f6e18 的自动选择单体对照返回 NULL。[公开切除宏示例](https://thecadcoder.com/solidworks-macros/create-revolve-cut-feature/)使用 Merge=true、UseFeatScope=false、UseAutoSelect=true。保留当前 90°、单向与精确草图轴，只有第 18 项 Merge 与 570f6e18 实际参数不同。该示例的其他输入也有差异，不能推断根因。34 项离线测试通过。只允许在隔离副本做一次私有观察，不保存，不改变公共入口。
