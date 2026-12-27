# Windows 任务栏重建后的托盘恢复

开发分支基线为 `f574c46f`，本项不进入 v0.6.0。

## 缺口与修复

在模拟窗口消息泵中，首次添加图标和设置版本成功。随后收到 `TaskbarCreated`，模拟 Shell 暂时拒绝 `NIM_ADD`，旧回调抛出异常。监控器只在连接状态变化时更新提示，因此稳定连接时可能再也没有更新尝试。

[托盘实现](../../src/swcli/windows_tray.py)在原有窗口线程处理恢复。收到广播时先按原窗口句柄和图标 ID 1 添加。如果注册已存在，尝试修改同一图标并设置通知版本 4。常规状态更新时若修改失败，也会尝试补登。

首次恢复失败后用该窗口的 `WM_TIMER` 分别延迟 250、500、1000、2000、4000 毫秒，最多补试五次。等待期间合并重复通知，保留最新连接提示和重连菜单状态。窗口关闭时撤销定时器，过期消息无效。持续失败时记录 `tray.unavailable` 并停止本轮重试，后续新广播或新状态仍可发起恢复。首次启动的图标注册失败沿用原有 `auto` 和 `on` 处理。

这些动作仅操作本进程的通知图标。不打开、关闭或切换 SOLIDWORKS，不发出状态、停止或重连请求。当前桌面会话的实例选择、用户确认、持柄身份校验和附加实例所有权保持原规则。

## 验证

[专项测试](../../tests/test_tray_shell_recovery.py)覆盖暂时失败后恢复、重复广播、最新 PID 和重连权限、旧计时消息、隐藏与关闭、持续失败、计时器申请失败及初始注册拒绝。下列命令同时运行原有托盘和重连测试。

```sh
python -B -m unittest test_tray_shell_recovery test_windows_tray test_tray_reconnect
```

运行前将仓库的 `src`、`tests` 和根目录加入 Python 搜索路径。Windows 交互桌面可单独运行 `test_tray_shell_recovery.NativeShellRecoveryTests`。该用例只移除测试自身的图标，向其窗口单独投递 `TaskbarCreated` 消息，模拟首轮拒绝，再以真实窗口计时器检查补登线程，并以 Shell 修改同一标识成功验证存在。不会重启 Explorer，也不会修改用户通知区显示偏好。

## Windows 复核

在 Windows x64、Python 3.14.11 下复核 `5085a312`。桌面会话已断开远程连接，Explorer 仍在运行。启动前核对 431 份产品文件、两份测试文件和运行脚本。真实任务栏注册、移除及恢复两项测试均通过，未跳过，进程和一次性任务退出码均为 0。未启动 daemon 或 SOLIDWORKS。

恢复测试向私有窗口投递消息并模拟首次注册失败。窗口线程用真实计时器补登，Shell 随后接受了对同一图标的修改。没有重启 Explorer 或进行人工菜单点击。此结果也不覆盖多实例切换和 CAD 重连。

测试包 SHA-256 为 `0614aade168309ba47fc477c28e59470970a99acbd93dfdad0cca7377a6f6c81`，本地保存的回执 SHA-256 为 `4ff11c3231dccbf53eb271ca10fce2729b379342c5f2362a412bb062c8bf61d0`。

## 两个共享实例的独立连接

开发提交 `0ca4a1af` 的[普通 CI #1408](https://github.com/YJBeetle/SWCLI/actions/runs/52151648634)通过。另在 Windows x64、SOLIDWORKS 2025 SP5 的同一交互会话创建两个独立实例，用隔离 wheel 的 CLI 入口分别运行 `daemon serve --attach-existing --attach-pid`。两个服务各用一个本机回环端口，一侧开启托盘，另一侧关闭。

| 验证项 | 两端实测 |
| --- | --- |
| 目标 | 各自报告指定 PID、共享所有权，能看到另一个进程 |
| 文档 | 两份合成零件分别以 resolved、只读模式打开，体积为 180 和 300 mm³ |
| 重用 | `daemon start` 指定同一 PID 复用现有服务，指定另一 PID 返回 `HostTargetConflict` |
| 隔离 | 同一 SDK 会话名下，两边交叉读文档均返回 `DocumentNotFound`，交叉续租均返回 `DocumentLeaseNotFound` |
| 停止 | 停第一端后，第二端仍可读原件并持有自己的租约。各端停止后共享 CAD 仍可用，测试程序最后关闭两者 |
| 退出 | 文件摘要、体积和各自的更新戳不变。两个监听进程、启动器、CAD 和验证任务均正常退出 0，无强制清理 |

首轮脚本假定虚拟环境启动器直接监听端口，在打开零件前停止，任务退出 1。修正后通过进程句柄、父子关系、启动时间、命令行和端口核对实际监听子进程。保留首轮失败。两轮归档的 SHA-256 依次为 `4a121c2e22f9ff400ee657d5ddbcdf6ebbaeff3066cb3fa27d8cf17b08c59cda` 和 `6a90ba8ed1fed402413a54d37254db61cfa735988fa1ae460a94694c5f7ddbce`。测试 wheel 的 SHA-256 为 `6fa1a730a450ac3ec15cd367fea124fceb1ef29330d428d511c03af6e95861e0`。

## MCP 后台首次启动

同一 wheel 另用两个新建的空白共享实例验证后台启动。Windows 作业中的真实 `mcp serve` 通过标准输入输出接受 `daemon_start`。客户端从 `tools/list` 读取 `attach_pid`，指定 `attach_existing=true` 和进程 9104。此前端口空闲。启动服务的单次任务同时传递进程号和原始创建时间。服务报告的 SOLIDWORKS 为共享、可见、PID 9104。

同一端点再指定进程 7104 返回 `HostTargetConflict`，同时报告请求值与实际值。MCP 退出后独立查询仍指向 9104。正常停止该服务后两个共享实例均存活，未打开任何文档。MCP、服务、两个 CAD 和外层任务的退出码均为 0，两项临时任务均已注销。回执 SHA-256 为 `bc9b60e685bc5ed8057ceb6cddaafa8fabc4d4f3576a59ded276743ba5f123a7`。

这里只验证同一原生 Windows 桌面上的目标选择、端点隔离和后台留驻。未覆盖人工点击托盘、在线切换或用户接管正在编辑的文档。
