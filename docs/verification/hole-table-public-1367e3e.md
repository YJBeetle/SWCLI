# 工程图孔表公开原生验收

2026-12-01 Windows Console 1，SOLIDWORKS `33.5.0`。受测产品为 `1367e3e9dbb402db1007ae0be956230a6f39467b` 的原 wheel，SHA-256 `1b9507e4d6e9acdc4d890ff3d729a89b3d328c09ec6c48764a920b432f58d66f`。两轮安装的是同一 wheel。私有原件 anchor 为 `398587850982876065e122866ffd71419f9f86cd`。

首轮 gate overlay `ab4896861ac69185f08f1be0e66c2afc301eb62fe8505ad73d61a256e7ea4316` 新增真实文件打开和保存核验。daemon 已有 owned PID 9720，但首次 checkpoint 在 `record_path.stat()` 报 FileNotFoundError，任何公开 CLI 和 CAD 打开、写入、保存之前即停组。首轮的 14 个原始文件、错误和进程退出记录均保留。正常 COM 退出接口及精确 PID 的 ROT 条目不可用。确认启动时序、PID、会话和零 CAD 请求后，仅终止这一个首轮进程并核实退出。

复验使用新来宾目录 `C:\Workspace\SWCLI-tests\hole-table-public-1367e3e-20261201-r2`。gate overlay `06bc2d5dd8715ee6daae4d30d8477d524da1d230622c4c0cc117867800c01dbe` 在首次 checkpoint 前以独占新建方式落报告。未改 wheel 或 daemon。复验同一 owned host PID 10128、worker PID 4736，组内 64.65 秒，600/1800 秒预算。

| 工程图字段 | CLI 实测改值 | CLI、SDK、MCP bridge 同值 |
|---|---|---|
| `hole.box_border` | `0→1`，一个 setter | `1→1`，零 setter |
| `hole.grid_border` | `0→1`，一个 setter | `1→1`，零 setter |

62 个 CLI 事件，124 条 journal，6 个 SDK/MCP bridge 请求，33 个表格请求，2 个表格 setter、196 个偏好 getter、1 次标脏。六次白名单拒绝（初值同值、反向和厚值），四次完整 CAS 拒绝（含相邻 BOM 字段），竞争 lease、过期 stamp、只读拒绝各一次。只有 lease/stamp 两个预期顶层 error frames。源图和独立前台图的 SHA-256 与私有原件一致，BOM Box/Grid、General Box/Grid 及模板开关保持。修订表两项的隔离证据来自独立私有组。

目标由 `IModelDocExtension.SaveAs3` 另存，Boolean true、Errors=0、Warnings=0。另存图 SHA-256 `c8ad2cd0c9e8dff9922e8c4ade825d80fc7f72afdc2ab302dd56be7a490aa6d5`。关掉旧句柄 `d-m37fqx` 后以 `OpenDoc7` 新 ID `d-m7y5x5` 重开，两项均为 raw 1。显式 resolved 请求的空工程图观测为 unknown，lightweight/resolved/unloaded 三项全为 0，无 observation_error，实际只读为 true，view-only 和 Detailing 为 false。两轮打开前台图和目标共 4 个 OpenDoc7，零 OpenDoc6。独立 peer `d-esv56w` 未变，重新打开 peer 后相同选项仍一致。

最终文档目录为空，daemon stop 和真实进程退出均确认。两次交回检查均为活跃 Console 1，零 CAD、worker 或指定端口。VM 保持 `running / Pause idle off`。

原件与逐文件 SHA-256 长期保存在本工作树的 ignored `.task-evidence/hole-table-public-native-1367e3e/` 和 `.task-evidence/hole-table-public-native-1367e3e-r2/`。复验 20 份来宾原始文件。复跑命令如下。

```sh
python3 docs/verification/audit-hole-table-public-1367e3e.py \
  .task-evidence/hole-table-public-native-1367e3e \
  .task-evidence/hole-table-public-native-1367e3e-r2
```

原生结论归属于上述 wheel 与 r2 overlay。集成候选再纳入 `014faad6e66cf94380ad7aa8c90b6a9db92f68c7` 主线的偏轴改动，原生记录不改写。
