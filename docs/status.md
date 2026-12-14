# SWCLI 进度与交接

[协作约定](../AGENTS.md) · [三批建模路线](modeling-roadmap.zh-CN.md) · [插入菜单](insert-menu.zh-CN.md) · [Windows 验收入口](verification/main-acceptance.md)

## 2026-12-15 H8 重开作用域

`ffd09b1b` 三路创建和 SDK 保存重开通过。重开后被动作用域数量为 -1，原查询安全拒绝。新增[显式租约核验](design/simple-hole-candidate.md)候选，返回访问后的更新戳，旧查询不进入回滚。仅定向测试通过，真实重开核验待测。

## 2026-12-14 · H8 隔离产品候选（未原生验收）

分支 `codex/astra-h8-1214` 基于 `bfa9cc751798550769ff2d7ce00f8577a193b92a`。[实现和原件边界](design/simple-hole-candidate.md)包含专用 SimpleHole2/SketchHole 创建与只读发现、CLI/生成 SDK/MCP 合同、单实体 FeatureScope 分支核验、贯穿 BREP/物性及失败 mutation 证据。不调用 Cut。原件已纠正 IFace2 显式 QI/方法分派、最近点 XYZ+UV 五项返回和 23 参数；只有六项已知定义的旧记录仍被拒绝，不能补造 AutoSelect 作为成功证据。

本轮仅本地便携开发，未运行 CAD、VM、SSH 或派发原生，未修改工作流。30 项 H8 定向测试、SDK 生成检查、strict 类型及 46 个既有类型负控、安装能力自检通过；wheel 构建包含全部 5 个 H8 模块。完整回归/普通 CI 状态在候选交接中更新。新增 [Windows 专项脚本](../scripts/ci/verify-public-simple-hole.py)，只连接统筹既有宿主，逐路创建/检查/只读重开；增厚、宿主身份及退出证据留给 Codex。原生验收、真实树完整类型、类型化定义、范围读回、10→25 贯穿保持与保存重开仍是合入阻塞。菜单计数维持原值。Codex 负责复核整合及最终清理。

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
