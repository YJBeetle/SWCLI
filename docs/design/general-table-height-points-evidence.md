# General 表格 22 pt 公开原生验收

2026-12-01 在原生 Windows、SOLIDWORKS 33.5.0 和中文 GB 合成工程图上验收。
产品提交为 `8a6e1b5f00b85ff8f6373d1b88fb5e5cee356e64`，基线为
`7a9b5571a2612b01a96464ef53656878c9f3199e`。普通 CI 在同一提交通过 Windows
Python 3.9、Windows Python 3.14 和 wheel 构建。 [CI 46560573726](https://github.com/YJBeetle/SWCLI/actions/runs/46560573726)

| 文件 | SHA-256 |
| --- | --- |
| `general-height-points-public-source-8a6e1b5f00b8.zip` | `54795b68b7e1edcc0ac108173576bc5e86a2888f7527d79c6da8350452a947f2` |
| `swcli-0.2.8-py3-none-any.whl`（公开验收使用） | `a859cce68a7d927acfc7c68b8ae02b2bcad9d27b1ea9c614dea6188058f71108` |
| `general-height-points-public-windows-8a6e1b5f00b8.zip` | `a13ccbbc0cf1d3812af5096093401d455a3ff9793ab6e99bec394b2a07db22d5` |
| `font-tables-fixture.SLDDRW` | `e8e60fb74c178c2adad6e71da0384f96a4dc10afd029f1e170b0669a0dbdd974` |
| 私有 22 pt 参照原件 | `37428bdb257cb9197e0aade24d99cbab7022b0532aead5b0818d10c6577a479e` |
| 公开 `windows-original.zip` | `b75426fdf48be05dd2230c40143c7d41651b63cafd9142603c6d7c4beef29b83` |
| 公开 `general-public-saved.SLDDRW` | `d80fc7663966aa8fd5258d307e39d4d65aea64a64c840c9d7fa2a2497af1671c` |

原件索引根为候选工作树的
`artifacts/font-scopes/general-height-points-public-8a6e1b5f00b8/windows-dec1-public/`。
`windows-original.zip` 内保留实际 CLI 回执、daemon 原生调用轨迹、另存图纸和独立重开报告。
`host-terminal-audit.json` 是在宿主上对原件独立复算的终态审计。

实际安装的 `swcli.exe` 经独占 daemon 执行
`document font-scope-set general_table height_points 22`，绑定显式文档、租约、stamp、
旧四范围完整 CAS 和独立 General 完整 CAS。

| 对照 | 实际结果 | 字体赋值／文档 setter |
| --- | --- | --- |
| 实际只读工程图 | `ValueError` | 0／0 |
| 仅旧四范围 CAS 不匹配 | `DocumentFontScopeConflict` | 0／0 |
| 仅 General CAS 不匹配 | `DocumentFontScopeConflict` | 0／0 |
| stamp 不匹配 | `DocumentUpdateConflict` | 0／0 |
| 非持有会话使用该租约 | `DocumentLeaseConflict` | 0／0 |
| 目标已为活动 22 pt | 成功，`changed=false` | 0／0 |
| 从活动 22 pt 请求 3.5 mm | `DocumentFontScopeNotCalibrated` | 0／0 |
| 从活动 3.5 mm 请求 22 pt | 成功，`changed=true`，一次 `SetSaveFlag` | 1／1 |

一次 `SaveAs3` 返回 `true / 0 / 0`。独立 SOLIDWORKS 宿主实际只读重开产生原生
错误／警告 `0 / 2`，文档仍为 `modified=false`，文件字节保持。General 默认、表格和
继承左格均为活动 22 pt，原生非活动米值为 `0.005820833333333333`。右格完整
Courier New 20 pt 局部格式、四个原有范围、Linear 及 BOM、Hole、Revision、Title Block
的原生字体默认保持。原夹具和工作副本摘要保持。

实际 CLI gate、daemon、独立读取进程、外层入口和终态审计均返回 0。02:32:15Z 与
02:32:17Z 两次复核活动 Console 1、zh-CN、相关进程和端口为空。Windows 以
`running`、`Pause idle: off` 状态交回。
