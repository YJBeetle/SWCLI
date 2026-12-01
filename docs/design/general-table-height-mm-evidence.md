# General 表格 4.5 mm 公开原生验收

2026-12-01 在原生 Windows、SOLIDWORKS 33.5.0 和中文 GB 合成工程图上验收。
产品提交为 `f9315e2b7adaeeaab552cc34cb97b353a36d47ce`，基线为
`7e3769ea2300c49812acd1ad373977d3bbcaad3d`。普通 CI 在同一提交通过 Windows
Python 3.9、Windows Python 3.14 与 wheel 构建。 [CI 46557307955](https://github.com/YJBeetle/SWCLI/actions/runs/46557307955)

## 输入和原件

| 文件 | SHA-256 |
| --- | --- |
| `general-height-mm-public-source-f9315e2b7ada.zip` | `ce88d7476b45e7e0ab368a12982b3faa9b81ad93369fbf884bc152ae6afe6c03` |
| `swcli-0.2.8-py3-none-any.whl`（公开验收使用） | `8a83c1c5d89b3e1d8c8fcc2441e910e81ab5307470ab0ff106a20776c394e103` |
| `general-height-mm-public-windows-f9315e2b7ada.zip` | `4332cf055e64d4129f1bfe30a5f80727d7f21a855bc263a5b1c75ad80f1cb0f2` |
| `font-tables-fixture.SLDDRW` | `e8e60fb74c178c2adad6e71da0384f96a4dc10afd029f1e170b0669a0dbdd974` |
| `windows-original.zip` | `aefca7c382c856ad17938065e8e366c4ccb472bee799181083e2f8b0d026e940` |
| `general-public-saved.SLDDRW` | `4d0dc6dd90e6ad41682be34e26a3909e52dab668ae54fc8f0c46a01b1e923695` |

原件索引根为候选工作树的
`artifacts/font-scopes/general-height-mm-public-f9315e2b7ada/`。
`windows-dec1-public/` 中的 `windows-original.zip` 保留真实 CLI 回执、daemon
原生调用轨迹、另存图纸和独立重开报告。相邻 `host-terminal-audit.json` 是对所收原件
独立复算后的终态审计。

## 公开命令和边界

实际安装的 `swcli.exe` 经专属 daemon 执行
`document font-scope-set general_table height_mm 4.5`，绑定显式文档、租约、stamp、
四范围完整 CAS 和独立 General 完整 CAS。所测字体为 Century Gothic，活动毫米字号从
3.5 改为 4.5，原生非活动点值由 13 变为 17。

| 对照 | 实际结果 | 字体赋值／文档 setter |
| --- | --- | --- |
| 实际只读工程图 | `ValueError`（文档不可写） | 0／0 |
| 仅四范围 CAS 不匹配 | `DocumentFontScopeConflict` | 0／0 |
| 仅 General CAS 不匹配 | `DocumentFontScopeConflict` | 0／0 |
| 过期 stamp | `DocumentUpdateConflict` | 0／0 |
| 非持有会话使用该租约 | `DocumentLeaseConflict` | 0／0 |
| 基线请求 3.5 mm、目标请求 4.5 mm | 各自成功且 `changed=false` | 0／0 |
| 反向请求 4.5 → 3.5 mm | `DocumentFontScopeNotCalibrated` | 0／0 |
| 正向请求 3.5 → 4.5 mm | `changed=true`，一次 `SetSaveFlag` | 1／1 |

`SaveAs3` 实际调用一次并返回 `true / 0 / 0`。独立 SOLIDWORKS 宿主以实际只读方式
重开另存图纸，文件字节和 `modified=false` 保持。表格及继承左格读回 4.5 mm，右格完整
Courier New 20 pt 局部格式保持。四个原有范围、Linear 及 BOM、Hole、Revision、
Title Block 的原生字体默认保持。源夹具和写入前使用的副本摘要保持。

公开 gate、daemon、独立读取进程、外层入口和终态审计均返回 0。02:09:12Z 与
02:09:14Z 两次确认 Console 1 活动、相关进程及端口为空、zh-CN 保持。Windows 在
`running`、`Pause idle: off` 状态交回。
