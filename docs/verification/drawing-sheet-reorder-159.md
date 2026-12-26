# 三页空图重排、逐页重建与独立重开

**公开 SDK 的图页写入、显式保存、独立只读重开及文档关闭通过。三轮 SOLIDWORKS 都自然退出 1，整组验收未通过。** 本轮没有强制终止进程，也未验证 CLI、MCP 原生调用、两页对照、含模型视图的工程图或其他宿主。

## 候选与原件

- 产品提交 `0454f9dbf8ac597389cbdfa58bbf7d7813051e7f`，本地候选构建 159。wheel SHA-256 为 `3deb5c29669d949f6012be48c3892078b11a240865a06cfd86e25100504aa24d`。三份部署包内的 374 个产品文件、wheel 内对应文件和本次检出的源码逐字节相符。部署包内的 [SDK 验收脚本](../../scripts/ci/verify_sheets_130.py)也与提交相符。此项不代表已发布版本的验证。
- Windows 中文 SOLIDWORKS 33.5.0，三个独立的 daemon 自有隐藏实例。三个阶段均请求 resolved，空图实际模式为 `unknown`，轻量、已解析和未加载模型计数均为零。实际只读位分别为真、假、真，均未处于 view-only 或 detailing 模式，打开错误和警告均为零。
- 已核对三份回执归档的 CRC 和 SHA-256。按 request ID 和操作名配对 24 组请求与响应，按结果合同检查全部响应，另对 7 条图页操作执行请求关联校验。未见逐次原生 COM 调用的完整轨迹，重建顺序来自产品回执。

| 阶段 | 归档 SHA-256 | 业务请求数 | CAD PID | worker / CAD / 任务退出 |
| --- | --- | ---: | ---: | --- |
| 原图只读对照 | `a9cd96c044a7f918110ce0dad5f36229093380ba25f3e758726a411d8ebe40c9` | 7 | 9432 | 0 / 1 / 1 |
| 重排与保存 | `c51ff13bcfed8fd44321935a45aaaf8e7d4895e9bcb75360f643b4a80b57c142` | 11 | 5952 | 0 / 1 / 1 |
| 保存件只读重开 | `33c825ee30d94e0dd0d82a870aa6fd6db1d1863cfe82fc88e832ed478cd0065e` | 6 | 7684 | 0 / 1 / 1 |

## 这次验证了什么

[首轮自建空图](../design/drawing-sheet-edits.md#逐页重建选项与历史失败)的 SHA-256 为 `22b7c0a3497eb100c60b4f71bd5702504ede462e96d9f24b307f19dd5afd803a`。原图只读对照和写入端使用不同的同字节工作副本。写入端保留的原图摘要不变。

1. 原图只读打开即为 `modified=false`。两次检查均为 Sheet1（5）、中间-2（10）、Review-3（14），活动页 10。未重排、重建或保存。
2. 写入端以可写方式打开另一副本。同序请求为 no-op，两个 mutation 标志均为 false。随后在租约保护下显式传入原件摘要和 `rebuild_sheets=true`，按 ID 14、10、5 重排。回执 `api_reordered=true`，`rebuilt_sheet_ids=[14,5,10]`，最终活动页 10。操作后图纸在内存中已修改，`persistence_verified=false`。
3. 单独执行 `document.save`，API 成功，错误及警告为 0。保存前 `document.modified=true`，保存后 `document_after.modified=false`。保存后再检查为 Review-3（14）、中间-2（10）、Sheet1（5），活动页 10。
4. 独立读端打开保存件的同字节副本，首次 `document.open` 和随后的 `drawing.sheet.edit-inspect` 均为 `modified=false`。页名顺序、ID 顺序和活动页分别与写端一致。各阶段更新戳均为 105。跨进程仅比对 ID 数值，未据此断言同一 COM 对象。

写端保存件与读端副本 SHA-256 均为 `9b86839e625c3e587c4fb67ccdfc308c2d1bbf4090f96fad63d1bb83a52415d0`。两端的页表清单摘要均为 `6e784f0f68164e4bdda60a7ad16c33b7735dfc2569a250796a409b9e0b013caf`。

**保留旧失败。** 同源首轮未逐页重建，保存件摘要为 `5792f3dd83a470c5549c4a221d54c8e45727469af34d158dba7068a3a4d340ca`。该件保存后干净，独立只读重开即已修改，尽管页表、活动页和文件摘要一致。该轮读端未正常关闭，监督器强制清理。新结果只证明本例加逐页重建的路径得到干净重开，尚未分离逐页激活与强制重建各自的作用。

## 退出异常

三轮都返回 `closed=true`、`discard=false`，立即及脚本等待两秒后的两次 `document.list` 均为空，文件摘要未变。停止请求均返回 `success=true`、`stopping=true`。监督器持有的 CAD 进程句柄均已发出退出信号，实测退出码为 1，触发外层退出断言，任务退出 1。该断言首先检查 CAD 退出码，失败即短路，不能凭此确认最后一次进程枚举为空。

原图只读对照也出现同一退出码，说明不需要重排、保存或重开即修改就能出现该结果。[另一环境的开图对照](document-font-scopes-native-2026-11-07.md#独立-opendoc7-对照)曾观察到空宿主退出 0、只读打开普通图后退出 1，不能直接推断本机原因。

[worker 停止逻辑](../../src/swcli/daemon/server.py)先确认没有活动文档并答复停止，随后在 finally 中调用 ExitApp，异常未向调用方传递。worker 退出 0 无法证明 ExitApp 正常返回。下一步宜在同一环境分开跑空宿主、仅开关自建原图和开图加页表读取，沿用[原生退出诊断](../../scripts/ci/diagnose-drawing-exit-x64.py)记录同一 COM 线程上的 ExitApp 调用前后、异常、释放对象与消息处理时序，以及进程句柄信号和退出码。若仍为 1，再按 PID 和时间窗核查应用程序事件与 Windows 错误报告。目前没有证据把退出码归因于特定插件、崩溃或 COM 释放顺序。
