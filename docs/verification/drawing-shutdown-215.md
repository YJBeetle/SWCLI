# 工程图关停与 WPF 触笔线程对照

在同一台 Windows 11 x64 工作区，独立进程只读打开同一张合成图再关闭。**默认、临时启用指针输入、恢复默认**三轮的 CAD 退出码依次为 **1、0、1**。两次退出 1 都在对应关停时间内记录到同一条 WPF 触笔线程异常。四轮公开 SDK 复核在临时配置下均正常退出。默认配置下的原失败仍成立。

## 试验条件

- Windows 11 内部版本 26100，.NET Framework 4.8.1，PresentationCore 4.8.9363，中文 SOLIDWORKS 2025 SP5（33.5.0）。各轮独占交互会话，使用新实例与新副本。只记录本轮持有句柄的进程退出值，未强制终止。
- 候选 wheel 的 SHA-256 为 `c102173b073470560935f8e365cd04064a94de31036f675c77e956cb76cdff56`。部署包内 431 个产品文件逐项与 wheel 及 `e1c98b79` 源码一致。七轮均为本地专项，未验证其他机器、CLI 或 MCP。
- 原安装目录没有 `SLDWORKS.exe.config`。经授权只在独占对照时临时设置 `Switch.System.Windows.Input.Stylus.EnablePointerSupport=true`。控制程序排他创建文件，进程启动前再次核对摘要，最后核对文件身份和字节后移除。每轮复查文件不存在，未改注册表。尺寸输入提示是另一项设置，复核结果见下文。
- [微软的 WPF 说明](https://learn.microsoft.com/en-us/dotnet/framework/migration-guide/mitigation-pointer-based-touch-and-stylus-support)列出了此选项对触摸、手写和拖放的影响。SWCLI 与验收脚本均不自动修改安装配置。本次结果只说明此环境对该开关敏感，未证明其他环境的非零退出有相同原因。

## 只读对照

三次使用相同程序包（SHA-256 `b2f6670d2f874fac290e40e2323838612467db789a990d4b6f653a8ce3f78e05`）和三页空图（SHA-256 `22b7c0a3497eb100c60b4f71bd5702504ede462e96d9f24b307f19dd5afd803a`）。直接以 OpenDoc7 只读打开，无标注、重排、重建或保存。三次均确认图纸未修改，关闭后文档数为零，ExitApp 已返回，图纸摘要未变。

| 试验 | 输入设置 | CAD PID | CAD / 任务退出码 | 关停异常数 | 触笔栈 |
| --- | --- | --- | --- | --- | --- |
| pen2151 | 默认 | 8364 | 1 / 1 | 1 | 命中 |
| pen2152 | 临时指针输入 | 1708 | 0 / 0 | 0 | 未命中 |
| pen2153 | 恢复默认 | 4504 | 1 / 1 | 1 | 命中 |

在 [独立工程图诊断程序](../../scripts/ci/diagnose-drawing-exit-x64.py) 的工作进程回执中，`cad_exit_code` 用于判定实际退出结果。`shutdown_log` 仅作辅助诊断。[日志读取器](../../scripts/ci/gate_support/drawing_shutdown.py)限定在当前用户 SOLIDWORKS 2025 性能日志，最多读取 2 MiB，检查文件身份、大小、修改时间和最后一段关停时间戳。日志时间只有秒级精度，不能单独证明进程归属。

`time_correlated` 表示日志与关停时间吻合。`pen_shutdown_rcw=true` 要求同一异常段按序出现 `GetCOMIPFromRCW`、`IPimcContext2.ShutdownComm`、`PenThreadWorker.RemovePenContext` 和 `PenThreadWorker.ThreadProc`。只输出状态、计数、标记和摘要，不复制日志原文。文件缺失、超限、变化中或时间不符均无法判定。诊断结果不改变退出断言。

## 公开 SDK 复核

下列每轮 CAD、工作进程、任务均退出 0。关停时间内均读到零条异常。按请求 ID 配对 39 组回执，其中 37 组成功，2 组按预期拒绝遮挡边。

| 试验 | CAD PID | 核对结果 |
| --- | --- | --- |
| pen2161 | 2448 | [重排](../../scripts/ci/verify_sheets_130.py)前同序请求零写入。随后一次 ReorderSheets，按 14、5、10 重建三页，再单独调用一次 Save3，错误和警告均为 0 |
| pen2162 | 7324 | 新实例只读重开上轮保存副本，页序 14、10、5，活动页 10。名称、ID、未修改状态与文件摘要相符。无模型视图，打开模式如实为 `unknown` |
| pen2163 | 1684 | [关联尺寸](../../scripts/ci/verify_drawing_130.py)在原视图的可见边上创建，读回 18 mm，标注原点的平面坐标 (142, 91) mm |
| pen2164 | 288 | 在预先平移过视图的另一张图上创建，读回 18 mm。对照上轮原始回执，原点 (149, 87) mm，差 (+7, −4) mm |

[图页重排](drawing-sheet-reorder-159.md)的保存件 SHA-256 为 `34ecb56fe21ab8a8cd491de1c5aa7392f55e7b149ff54d6fa5cb1b36daa7f476`。空白图重开通过不能推及带模型视图的图纸。

[关联尺寸](drawing-dimension-130.md)两轮各有一次 AddHorizontalDimension2，均已附着且无数值覆盖。两次输入提示均从开启恢复至开启，标注均未保存。遮挡背边在预检阶段被拒绝，三项写入标志均为 false。两次独立创建仅验证标注位置与视图位移一致。既有标注的动态跟随、保存重开后的关联、源件变化与动态遮挡仍未在本组验证。`ready`、`native_verified`、`association_verified` 均保持 false。

## 原始回执

原件均核对 SHA-256 和 ZIP CRC。独占试验用的临时控制程序与机器文件不随产品分发。

| 试验 | 回执 ZIP SHA-256 |
| --- | --- |
| pen2151 | `c9b5e4837a5daf52d5685878048b28554501c6fe3765ba19ae5cd5b84d075e0e` |
| pen2152 | `fc78065a8f912dcc1dad6c91a25740bb3b626572a4c18e6013b02e6dff400cc8` |
| pen2153 | `d4bb18f38e7a38e67a9c4eaf0c400bb8595dfad8b7173d746bd90b3356fa5656` |
| pen2161 | `35f13d58417779f5e41601989d0d091b75d6c731f85a4c65e4ecacd7f751ae5e` |
| pen2162 | `bdfff65a2c396ff95e9c8c194af2243ff9aae8d77c99e1083b0ac19414b6f71e` |
| pen2163 | `f5478cb67bb4b3a905bff7dce35e1184e5ed40ef093008f0e61813916199ffc6` |
| pen2164 | `84bbed72490816e3558d573513f46e21391a000d3e89f29b33416388863d444f` |

## 默认设置下的独立对照

使用 `6d7e27ce` 的同一组自建文件，在上述工作区分别新启三个独占进程。每轮确认不存在 `SLDWORKS.exe.config`，未改注册表、输入设置或系统配置。

| 操作 | 业务检查 | CAD 退出码 | 同一退出时间窗中的 WPF 触笔异常 |
| --- | --- | --- | --- |
| 仅通过 SDK 打开源零件 | 成功 | 0 | 0 |
| 直接调用宿主打开函数读取工程图 | 成功 | 1 | 1 |
| 通过 SDK 和 daemon 读取同一张图 | 成功 | 1 | 1 |

工程图 SHA-256 为 `ea797a13ca74d6f908ca2fd67c6d6d578e606009063b743a71287fb7771dbc1b`，源零件为 `898299deb98fdccb41f64aeb43c4a3f06a97f5d74371ab75f403d65d137e552a`。两条绘图路径均实际只读、resolved，原生错误和警告为 0。文档数降为零，文件摘要未变。直接调用复用同一个 `open_explicit_document` 宿主函数，绕开 SDK 和 daemon，`ExitApp` 正常返回。SDK 路径的停止请求成功，工作进程退出码为 0。三轮均无强制清理。

两次开图都在进程退出阶段失败，说明复现无需客户端传输。结合前面的输入设置对照，这条线索指向本机 WPF 触笔线程关停。日志按时间关联，无法由此确定唯一根因，也无法外推到其他 Windows 环境。遇到同类情况，先保留打开、保存、关闭的原始回执，确认文档数和文件摘要，再分别记录工作进程与 CAD 的退出值及相同时间段的异常。不要因退出异常自动重放写入。产品未调整机器设置，验收保留非零退出。

| 试验 | 提交 | CAD / 任务 | 原件 ZIP SHA-256 |
| --- | --- | --- | --- |
| `partonly22910` | `6d7e27ce` | 0 / 0 | `072b7ff7f24e72a8dd7d597f74c1605187f72a2163d22d6d7bb4ee472a0eaf59` |
| `drawdirect22909` | `6d7e27ce` | 1 / 1 | `101b05ff2435ec844437b61c45b71d9eb59a0f9a6f103eecee7db6257eb95354` |
| `drawsdk22908` | `6d7e27ce` | 1 / 1 | `0ab7ad2fa702efc913b895448257493057a6fce3df9657e34155d03e866fc965` |
