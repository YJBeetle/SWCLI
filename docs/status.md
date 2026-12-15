# SWCLI 进度与交接

[协作约定](../AGENTS.md) · [三批建模路线](modeling-roadmap.zh-CN.md) · [插入菜单](insert-menu.zh-CN.md) · [Windows 验收入口](verification/main-acceptance.md)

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
