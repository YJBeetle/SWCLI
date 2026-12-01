# Linear 尺寸 22 pt 公开原生验收

2026-12-01 在原生 Windows、SOLIDWORKS 33.5.0 和中文 GB 合成工程图上验收。
安装态产品提交为 `4f0099e4c5915ca68f8a1eb63cc7e6bb6ff499d6`，基线为
`5effff83fe466c7392c07aa2051677553d622a72`。普通 CI 绑定该产品提交。
[候选 CI 46565941458](https://github.com/YJBeetle/SWCLI/actions/runs/46565941458)

## 精确包及原件

| 文件 | SHA-256 |
| --- | --- |
| `linear-height-points-public-source-4f0099e4c591.zip` | `0fa02c26741f64f8d5ee6b78e22f060eadfd8096216b991205f652e9d78e4335` |
| `swcli-0.2.8-py3-none-any.whl`（安装态） | `65b22dced2d61828544f2b3968532ad346a8f4a205379ffedf03aad4694d851f` |
| `linear-height-points-public-windows-4f0099e4c591.zip` | `602f58a9cd0aff40e27d034f7bc2618c953972a7353dbf03eddcedc3cf628b29` |
| `dimensions-fixture-seed.SLDDRW` | `e6f442b605320ac1209d80a4893bf2e00591ae0616c12a3f6311fe3d84b0a35e` |
| 私有 22 pt 参照原件 | `a76d88708997535c9f379a73ed444dcf192cf9453b2cbd0a560af4329797ab61` |
| 公开 `windows-original.zip` | `71c8bf144718ed7f91d3bfbf65f42566d34473d1719288b662333b5be38926ae` |
| 公开 `linear-public-saved.SLDDRW` | `b93b1c6f735e36425908ca06d5e153e49248116b06363017c43390254af1a831` |

原件索引根为候选工作树的
`artifacts/font-scopes/linear-height-points-public-4f0099e4c591/windows-dec1-public/`。
`windows-original.zip` 保留实际 CLI 回执、daemon 原生调用轨迹、另存图纸和独立
重开报告。相邻 `host-terminal-audit.json` 为宿主独立复算原件后的终态审计。

## 公开调用和零写对照

实际安装的 `swcli.exe` 经独占 daemon 发出 `document font-scope-set linear height_points 22`，
绑定显式文档、租约、stamp、旧四范围完整 CAS 与独立 Linear 完整 CAS。

| 对照 | 实际结果 | 字体赋值／文档 setter |
| --- | --- | --- |
| 实际只读工程图 | `ValueError` | 0／0 |
| 仅旧四范围 CAS 不匹配 | `DocumentFontScopeConflict` | 0／0 |
| 仅 Linear CAS 不匹配 | `DocumentFontScopeConflict` | 0／0 |
| stamp 不匹配 | `DocumentUpdateConflict` | 0／0 |
| 无效租约及错误会话 | 分别返回 `DocumentLeaseConflict` | 各 0／0 |
| 目标已为活动 22 pt | 成功，`changed=false` | 0／0 |
| 从活动 22 pt 请求 3.5 mm | `DocumentFontScopeNotCalibrated` | 0／0 |
| 从活动 3.5 mm 请求 22 pt | 成功，`changed=true`，一次 `SetSaveFlag` | 1／1 |

正向写入一次 `CharHeightInPts`，调用一次 `SetUserPreferenceTextFormat(1, 206, …)`。
随后一次 `SaveAs3` 返回 `true / 0 / 0`。

## 实际只读重开与终态

写入宿主 7976 退出后，独立宿主 2432 实际只读打开固定源图和另存图。
原生错误／警告分别为 `0 / 0` 和 `0 / 2`，两图均保持 `modified=false`，字节摘要保持。

| 原生读取位置 | 源图 | 另存只读图 |
| --- | --- | --- |
| Linear 文档默认 | 活动 3.5 mm，非活动 13 pt | 活动 22 pt，非活动 `0.005820833333333333` m |
| D1 继承注释格式 | 活动 3.5 mm，非活动 13 pt | 活动 22 pt，非活动 `0.005820833333333333` m |
| D1 实际显示高度 | `0.0035` m | `0.005820833333333332` m |

D1 在索引 0 的唯一显示片段从 `" 1.57 "` 到 `"1.57"`，只移除首尾各一个 U+0020。
两个尺寸的系统值、精度、公差精度、单位、数值覆盖状态和逻辑文本保持。D2 的完整
Courier New 20 pt 局部格式、实际显示和其他受保护字体默认保持。

预检、CLI gate、daemon、独立读取、外层及宿主审计均退出 0。北京时间 11:07:45 与
11:07:48 两次确认 Console 1 活动、zh-CN 保持，相关进程及端口为空。Windows 保持
运行，空闲暂停关闭，Console 1 已交回。
