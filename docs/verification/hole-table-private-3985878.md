# 孔表私有原生验收

2026-12-01 在独占 Windows 用户会话运行已校验的 `398587850982876065e122866ffd71419f9f86cd` wheel。SOLIDWORKS revision `33.5.0`，一个 owned host（PID 7928）和一个 worker（PID 7188）。独立 guest 路径 `C:\Workspace\SWCLI-tests\hole-table-3985878-20261201`，Python 3.14.7 x64 / pywin32 312，工程图模板为安装自带 `gb_a4.drwdot` 的独立副本。

| 文档类型 | 字段 | 实测写入 | 实测目标同值 |
| --- | --- | --- | --- |
| 工程图 | `hole.box_border` | `0→1` | `1→1` |
| 工程图 | `hole.grid_border` | `0→1` | `1→1` |

两次整数 setter 分别落在外框和网格的指定阶段。135 次偏好 getter、一次标脏、零应用级偏好 setter。两项同值、过期完整快照、竞争 lease、错误 stamp、只读和未开放的公开写入均无表格 setter。目标其余五项、修订表两项和独立前台图的观测一致。两份源图及保存件均核对原始文件哈希。

目标 `d-gjcst0` 正常另存到新图，`IModelDocExtension.SaveAs3` 返回 true/errors=0/warnings=0。关掉原句柄后真正以只读 OpenDoc6 重开，新 ID `d-rjpkbz`。两项均为 raw 1，且读取、拒写均不改变文件；peer `d-pzm8tt` 保持。两份夹具准备和最终另存共 3 次 SaveAs3，5 次 OpenDoc6 含实际另存件只读重开。

独立审核将两个时钟通过 ExitApp 阶段对齐，逐字段绑定实际 setter 和保存、重开调用。3991 对 native frames 无异常，组耗时约 33.74 秒，最长原生调用约 8.80 秒。wrapper exit 0，cleanup 无误，来宾进程和验收端口空。VM 恢复 `stopped / Pause idle on`。启动预检曾有 PowerShell 命令传参错误，改为脚本文件后修复。原生组启动一次，无原生首错。

原件目录为 `docprops-hole-table-defaults-20261130-main31ad1bc/.task-evidence/hole-table-native-3985878/`，与本候选工作树并列。完整 15 份来宾原件、来宾 SHA-256 清单、复制后校验、独立审计输出、原始失败预检日志和 VM 恢复回执均保留。复核命令如下。

```sh
python3 docs/verification/audit-hole-table-private-3985878.py <hole-table-native-3985878目录>
```

该原件用于固定公开候选范围。CLI、SDK、MCP 的独立公开门禁待 Windows 窗口及结果核验。
