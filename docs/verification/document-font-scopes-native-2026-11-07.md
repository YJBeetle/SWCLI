# 默认字体范围原生验证记录

状态：原生 Windows SOLIDWORKS 33.5.0 上，零件、装配体和工程图的 Notes 七字段已通过公开 CLI 与继承验收，随后合入主线。下文依次保留早期校准及最终验收。

## 首轮：42262037827

- [GitHub run](https://github.com/YJBeetle/SWCLI/actions/runs/42262037827)，head `a1860400953c85cf1cdbd6ca5229ae4c07c6c25d`。
- 参数 `calibrate_font_scopes=true,native_full=false`，目标本分支；普通 portable/package/full-native/release 跳过，Windows 字体便携检查通过。
- 安装 SOLIDWORKS `33.5.0`；内部组 24.058 秒，首失败停止，cleanup 无错误，无 API 重试/回滚/宿主重启。
- 原 artifact ID `13525673864`，ZIP SHA-256 `174f27e8e10a31e153ab0945c7553361a4a65d6d8558f4748f0b299a89097df3`，独立下载重算与 GitHub digest 一致。
- 原 ZIP、解包文件、元数据和独立 trace 审计保存在本 worktree 的 `artifacts/font-scopes/run-42262037827-*`，原文件未改写。
- 只运行到 PRT：三范围各 typeface、bold、italic、underline、strikeout、height_mm，共 18 次变化写入与原生读回。每次已独立匹配唯一 request、1 属性赋值、1 文档 setter、12 次字体 getter，CAS 与其他范围/字段、背景状态保持。
- 未到字号 points、改变后 save/reopen、ASM 或 DRW；不能将上述局部通过升级为范围可写验收。
- 实测官方符号为：dimensions `1/200`，notes `0/0`，tables `17/0`，annotations `19/0`（preference/option）。
- 源夹具 SHA-256 `7523b8d2efcc651c58331152406e6c0c5fc8df6a152c170053acfa3e41cfb67f` 前后相同。

第一真实失败：新校准器把两次打开实例的 metrics 字典逐位比较。
实体数 `1`、体积 `11999.999999999998 mm³`、面积 `3799.9999999999995 mm²` 全部精确相同；
仅 Y 质心从 `6.286572655403011e-16` 到 `5.514537417020185e-16 mm`，差 `-7.720352383828262e-17 mm`。
此结果保留为失败，没有通过重新解释原产物改为成功。

## 经用户批准的修复

用户明确批准替换此新增逐位比较并做一次修复校准：
记录同一 writable 实例写前几何，直接复用现有 `verify-document-annotations.py::same_geometry`。
原固定标准为实体数精确、体积/面积 rel=1e-9 abs=1e-6、质心 abs=1e-6 mm；没有改动该 helper。
既有 analytic box 断言保留，并增加毫米和磅值模式保存重开后的几何比较。
新增便携回归保留首失败数值，另断言实体数量、体积、面积、1e-5 mm 质心偏移均被拒绝。

后续结果必须以新的精确 head 和新原产物记录；当前不宣称原生、继承或公共 CLI 门禁完成。


## 预原生取消：42266550762

[Run](https://github.com/YJBeetle/SWCLI/actions/runs/42266550762) 的 head 为 `64e26324b2afd801dd6520c600fcc7082397d839`。
便携检查和两个 PowerShell wrapper 解析通过，随后仍处于磁盘清理。
补核官方 [swRebuildOnActivation_e](https://help.solidworks.com/2024/English/api/swconst/SOLIDWORKS.Interop.swconst~SOLIDWORKS.Interop.swconst.swRebuildOnActivation_e.html)
发现恢复前景的选项 0 会请求用户决定；已改为 no-rebuild=1。
为避免已知的隐藏宿主弹窗风险，仅取消了这个尚未开始安装/原生测试的本分支 run，保存取消前步骤元数据。
这不是 CAD API 失败或通过，不计为原生校准结果，不涉及其他分支或本地 VM。


## 修正内部校准通过：42266956658

- [Run](https://github.com/YJBeetle/SWCLI/actions/runs/42266956658)，head `3f5434c593da2ae2c00c4a3b2ecd7e7a313af626`，整体 success。
- Artifact `13529107224`，原 ZIP SHA-256 `615b979b4adb667cade7bf3448a7c3c898392d1638b862904debba8bfca37eca`，独立重算一致。
- PRT/ASM/DRW 各 21 次变化写入，63 次 request 均独立匹配 1 ITextFormat 属性 setter、1 文档 setter、12 scoped getters；CAS、其他字段/范围、背景身份与 mutation 语义保持。
- 三类文档分别毫米/磅值保存重开；完整快照和模式一致，六份最终归档文件的 SHA-256 与当时保存记录一致，源夹具 hash 未变。
- PRT 写前/改变后/两种重开都采用经用户批准的同一既有几何 helper；没有对 ASM/DRW 外推物理几何结论。
- 组耗时 55.480 秒，cleanup 无错，600/1800 预算不变。审计 JSON、原 ZIP、解包文件与元数据均保存于本工作树 `artifacts/font-scopes/`。
- 内部校准不含既有 Notes 的 UseDoc/局部覆盖或公开 CLI 链路，因此**不能作为公开验收**。
- 已准备 public-notes 门禁及明确受限的 Notes 范围补丁；自动审批要求对新公开写入能力直接具名授权，用户随后直接批准了原生 Windows 33.5.0/PRT ASM DRW/Notes 七字段及一次公开门禁，才应用该补丁。原生校准实现与公开复用实现已核对 AST 等同，公开 gate 仍待新 head 的结果。


## 公开首失败与审查修复

- Run [42274572361](https://github.com/YJBeetle/SWCLI/actions/runs/42274572361)，head `e17d7bed8101aead914b952eccbe13928028f535`，在继承夹具 seed 首失败，公开 CLI 与 observer 均未运行。
- 原 artifact `13532858844`，ZIP SHA-256 `4126e58df265cf01ca3dbd4143906be78a0a813be9e36c485a39fb38a008e2ff`，独立核对一致；原 ZIP、元数据及解包文件保存在 `artifacts/font-scopes/`。
- `IAnnotation.SetTextFormat(0, True, None)` 返回 COM Type mismatch（参数 3）。改用仓库既有 `_null_dispatch()` 提供 `VT_DISPATCH` 类型的空指针；一次调用，False/异常即停止，没有 fallback 或 API 重试。
- 审查修复一：字体 handler 最终 describe、worker 上下文恢复/结果验证失败时保留可信 mutation receipt 和第一个业务错误，另附后置错误；逐请求重置 result，防止前一请求回执泄漏。
- 审查修复二：另一个前台文档的 dirty/stamp、path/title、configuration、访问模式和编辑上下文在每个边界完整核对；不激活或回滚文档。目标本身位于前台时允许自身合法 dirty 改变。
- 审查修复三：CI 首先执行无机密 dispatch-policy；错误分支、font+native_full、未选择字体入口的 public-notes 都明确失败，合法请求只进入一个验证路由，避免全部跳过的绿色运行。
- 字体专项 64 项通过；完整便携回归 1,883 项通过、32 项跳过、57.981 秒，日志 `artifacts/font-scopes/portable-postreview-final.log`；SDK 生成检查与 actionlint 通过。
- 下一步在修复后的精确 head 执行 public-notes 门禁，当前仍非 merge-ready；首失败不能升级为公开验收。

## 最终公开 Notes 验收

[公开验收 42279469524](https://github.com/YJBeetle/SWCLI/actions/runs/42279469524)
在精确提交 `15d32ceea38b123c3cd3503b34d86663a65f5f3c` 通过，随后由
[be82ac29](https://github.com/YJBeetle/SWCLI/commit/be82ac29) 合入主线。
[集成证据索引](../evidence/font-scopes-main-integration-2026-11-07.json) 记录原始 GitHub
artifact ID `13537375331`、六份保存件的摘要及集成检查。

原始 ZIP 的 SHA-256 为
`67fec36badcdfd5cb9d29218efbad91aa601aad4d4a6ca9e24fe35b86ef942c3`。
从旧工作树持久归档恢复原始 ZIP 后，重放现存审计脚本所得 JSON 与历史审计完全一致。

- 120 个唯一请求包括 45 次读取、21 次变更、21 次同值及 33 次拒绝。变更各触发一次属性及一次文档 setter，同值和拒绝均未触发 setter。
- 三种文档共六份保存件覆盖毫米和磅值。独立 SOLIDWORKS 进程以只读方式打开保存件，核对完整字体快照。使用文档字体的 Notes 跟随默认值，局部 20 pt Notes 的字体和覆盖标志保持原样。
- 原件记录了三阶段清理及 daemon stop 成功。验收范围是三种文档的 Notes 七字段，覆盖字段及宿主限制见集成索引。

## 2026-12-11 私有总维度观察与工程图退出对照

### 总维度保存与独立只读读回

SOLIDWORKS 33.5.0 运行在 Parallels Windows ARM64 客体，Python 和 CAD 实际均为
AMD64 ABI，使用活动 Console 1。一次私有总维度 `(1,200)` setter 将字体从
Century Gothic 改为 Arial，SaveAs3 成功。写前图 SHA-256 为
`e6f442b605320ac1209d80a4893bf2e00591ae0616c12a3f6311fe3d84b0a35e`，
保存件为 `6152217f4825cc2f42e9716bc331f7387f12a5c60fceae5f2f6e50739e8f9e30`。

最终 VM reader 用 OpenDoc6 依次打开两图，证实两图均实际只读，且保持普通纸面
与文件 SHA-256。记录 20 次默认字体 getter、零 setter 和零保存。保存件读回
总维度为 Arial，Linear `(1,206)`、D1 注解和显示均保持 Century Gothic，
D1 高度保持 3.5 mm。D2 注解与显示均保留局部 Courier New。该样件的总维度
默认变化已持久化，Linear 和 D1 未跟随。

| 原始运行 | 首错与边界 | 原始 ZIP SHA-256 |
| --- | --- | --- |
| VM writer | `close-writer`：父留柄记录 CAD 自然退出 1，保存已完成 | `f11a62b1ffb321d5226370ed2b0e7050dbe183f62221c35674b4cd1a36e3a2ae` |
| 原生 AMD64 RDP reader | `start-reader`：COM `0x80080005`，未开图，无已确认 CAD PID 或数值退出 | `5f26536817cb6eb322ab743bf72086ec365e541fc0bf5e13c9460223ee5a76c8` |
| 较早 VM reader | 证据写入遇到 `CDispatch` JSON 序列化错误，第二图未打开；CAD 退出 1 来自强制清理 | `ad7ed5be801e8235db6473b537e16bfb83d8ba7f4d28f028a715e56dac383a8f` |
| 最终 VM reader | `exit-reader`：双图只读观察通过，父留柄记录 CAD 自然退出 1，整票失败 | `f15ab4d0fc06cc654534f4e4e7f3db8ba4564c28672646478ffc3b0a714de0df` |

### 独立 OpenDoc7 对照

同一 VM、版本、ABI 和会话，三组各启动一个独立隐藏 CAD，由父进程验证身份并
保持进程句柄。两张图各用 OpenDoc7 只读打开，核对实际访问方式、活动文档身份
和文件 SHA-256，随后 CloseDoc。三组均在空文档目录调用 ExitApp，调用正常返回，
进程自然信号，未触发强制清理。对照没有读取字体、调用 setter 或保存。

| 组 | 打开与关闭证据 | CAD / worker / 外层 / 计划任务退出 |
| --- | --- | --- |
| 空宿主 | 未开图 | 0 / 0 / 0 / 0 |
| 普通无表工程图 | 实际只读、resolved；三个视图均解析到同目录归档配套零件 | 1 / 1 / 1 / 1 |
| 总维度写前原图 | 实际只读，单个无模型视图的正常纸面；OpenDoc7 原始模式字段为 `unknown` | 1 / 1 / 1 / 1 |

两张图的首错均为 `natural-exit`：独立 CAD 自然退出非零。原始 ZIP SHA-256 为
`59349b8457bc62c6a05347715fa4e9d7af6393979758c3634ae26ed8eb78038f`。
独立解包重放验证了各组同 STA 时序、原生返回、留柄数值退出、文件摘要及清场。
三个有界 Application/WER 查询均无相关候选。

在本次对照中，只读开关普通图已复现退出 1，复现无需总维度样件或字体读取。
OpenDoc7 对照无法归因旧 OpenDoc6 的退出，也未确定崩溃、故障模块或 ABI 因果。
这些回执只支撑样件上的私有观察。公开范围见
[Linear](../handoffs/font-scopes-linear.md) 与 [General](../handoffs/font-scopes-general-table.md)。
