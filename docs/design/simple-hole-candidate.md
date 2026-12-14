# H8 SimpleHole2 产品候选（2026-12-14，未原生验收）

基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，候选分支 `codex/astra-h8-1214`。这是可执行的受限产品入口，不是离线设计稿；但仍是 **native acceptance pending**。便携模拟、类型检查、普通 CI 不能将其升级成原生通过，菜单覆盖计数不变。

## 原件复核和三项纠正

只读核对了主导者指定的两份私有原件，未执行其中脚本、wheel 或 CAD：

| 原件 | SHA256 |
| --- | --- |
| h8-hole-private-writer-r4.zip | `8747c35a875fd51f4ae5cfb88f1e05b325db0b2232610e14e16d96b6ece56d7e` |
| h8-hole-writer-04-original.zip | `1a088d9cd19d8d7ebf28c2e739c130633547e21fdcb9863191e28785ab97ddf3` |

索引为 r4 的 `scripts/h8_simple_hole_probe.py` 和 04 的 `case/reader.json`、`supervisor.json`。包内 README 是旧的工程图退出对照说明，**不替代 H8 实际 calls 与终态**；原始探针和实际日志的细粒度打点亦不完全相同。这里只对一致的调用、参数和原始返回取证，不从旧标题推导 H8 验收结论。私包、机器路径、会话和进程标识不提交公开仓库。

1. **IFace2 不是任意动态 face wrapper。** 原件显式 `DumbDispatch(face)._oleobj_.QueryInterface(IFace2 IID, IID_IDispatch)`，对新 wrapper 执行 `_FlagAsMethod('GetClosestPointOn')`。候选新增独立分派模块，QI 或方法分派失败即拒绝；不降级到原 face getter。选择及 IsSame 仍使用原始实体。
2. **最近点不是三个返回值。** 原件为 `(0.007,-0.004,0,-0.007,-0.004)`：前三项为模型 XYZ 米，后二项为原生曲面 UV。候选严格验证五个有限数，仅以前三项判定点在面上；保留完整五项，既不将 UV 当坐标，也不乘以毫米比例。三项、四项、非有限 UV、bool 均拒绝。
3. **模拟值不能替代实际参数/树/范围。** D1 从未有证据的 `0.001` 纠正为原件 `0.0`；23 个参数逐项按值和 Python 类型回归。枚举真实特征树，并用双向 IsSame 将唯一 SketchHole 与 API 返回绑定，记录真实类型序列。原件 `FeatureScope=true` 原样保留，绝不改写成请求的 false；原件未记录 AutoSelect 或显式范围实体，回放这六个已知字段必然拒绝，不伪造其余字段让回放通过。

原件证实：SimpleHole2 返回非空；返回及树中唯一特征为 SketchHole，双向身份为 1；Diameter=0.006、Type=1、ReverseDirection=false、DraftWhileExtruding=false、DraftAngle=0、FeatureScope=true。选择观测为 count=1/type=2/mark=0，模型点 `(0.007,-0.004,0)`，双向身份为 1。首次错误正是旧探针强断言 FeatureScope=false。随后关闭自有文档并退出；监督记录原生退出码 0、worker 失败 1。**未走到 rebuild、几何、25 mm 增厚、保存或重开。** r4 只能支撑上述局部观测；不能证明单体范围或贯穿成立。

## 产品接口

- 创建：`feature.simple-hole`；CLI `feature simple-hole`；SDK `client.feature.simple_hole(...)`；MCP `execute` 的 operation 同名。
- 检查/重开后发现：`feature.simple-hole-inspect`；CLI `feature simple-hole-inspect [feature_id]`；SDK `simple_hole_inspect`；MCP 同合同。
- 两者均要求显式 document_id 和非负整数 expected_update_stamp。创建另需精确 writer lease 和 entity.list 当期 face handle。无临时自动激活、无隐式 CAS 刷新、无重试。
- 创建参数固定为直径 6 mm、模型孔心 `[7,-4,0]` mm、`end_condition='through-all'`。不接受深度、方向、草图替代、双向、锥孔或任意尺寸。
- Windows SOLIDWORKS 33.5.0、hidden、唯一活动零件、单配置、无打开草图/命令/既有选择、无需重建。创建必须未保存且可写。矩形原始轮廓居中 40×30 mm，实体从 Z=0 至 10 mm。只读检查允许同样模型 10 或 25 mm，允许已保存/只读文档。

CLI 示例（标识和戳必须来自当前会话，不可照抄）：

```text
swcli feature simple-hole <face-id> --diameter-mm 6 --center-mm 7 -4 0 --end-condition through-all --document <document-id> --if-update-stamp <stamp> --lease <lease-id> --json
swcli feature simple-hole-inspect <feature-id> --document <document-id> --if-update-stamp <stamp> --json
```

SDK 使用同名参数 `entity_id, diameter_mm, center_mm, end_condition` 与上下文；检查时省略 feature_id 仅在完整树中唯一 SketchHole 可重新绑定，不按显示名或旧 handle 猜测。

## 原生写入和证据

固定调用顺序及全部参数：

| 参数（顺序） | 值 |
| --- | --- |
| Dia, Sd, Flip, Dir | 0.006, true, false, false |
| T1, T2, D1, D2 | 1, 0, 0.0, 0.0 |
| Dchk1, Dchk2, Ddir1, Ddir2 | false, false, false, false |
| Dang1, Dang2 | 0.0, 0.0 |
| OffsetReverse1, OffsetReverse2, TranslateSurface1, TranslateSurface2 | false, false, false, false |
| UseFeatScope, UseAutoSelect, AssemblyFeatureScope, AutoSelectComponents, PropagateFeatureToParts | false, true, false, false, false |

深度占位符不代表实际贯穿距离；Dir 不从 FeatureCut4 借用映射。原生 ReverseDirection 原样记录，实际材料方向通过入口/出口的 Z 坐标、外向平面法向和有界圆柱判定，不将无向圆柱轴符号当作切削方向。

唯一创建 API 为 `IFeatureManager.SimpleHole2`。选面前后重复核对 lease、stamp、活动文档、原始 body/face 身份；写前核实选择数据 Mark/X/Y/Z 的回读及已选对象、模型点。返回只能是 SketchHole。重建必须返回严格 true。

检查同时要求：真实特征树唯一孔、类型化 ISimpleHoleFeatureData2 成功解析、被动观察阶段无 AccessSelections/ModifyDefinition、无额外薄片或隐藏实体、定义直径/贯穿/无拔模、完整六个外平面与十二条外线、唯一归属孔特征的圆柱壁、入口/出口两个完整圆及 inner loop/相邻面、圆柱高度和两端位置、体积/表面积/偏心质心。额外或未知树节点/拓扑/分派一律失败，保留真实类型序列以供后续原生校准；原件未提供完整树类型序列，不能声称白名单已覆盖实机。

### 单实体 FeatureScope

- false：按文档为全体，仍须完整的唯一实体和 BREP 核验；不读取此时不适用的 AutoSelect。
- true + AutoSelect=true：按文档自动全体，仍须唯一实体和完整 BREP 核验。
- true + AutoSelect=false：要求 GetFeatureScopeBodiesCount=1，FeatureScopeBodies 恰好一个，且双向 IsSame 对应当前唯一原生实体。
- AutoSelect 缺失、非 bool、范围读不全、实体身份不明、只读查询仅 AccessSelections 后才能读、未知行为：拒绝。原件只有 FeatureScope=true，不能直接进入任一成功分支。

参考 API（文档语义，不是实机通过证据）：[SimpleHole2](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~SimpleHole2.html)、[FeatureScopeBodies](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISimpleHoleFeatureData2~FeatureScopeBodies.html)、[AutoSelect](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISimpleHoleFeatureData2~AutoSelect.html)。

### 失败边界

`mutation` 区分 attempted、creation_returned、may_have_changed。写前拒绝保持三者 false；调用开始即标记可能已改，NULL/异常/重建或验证失败都不改成“未写”。实体 scope 在可能写入或清理失败后退休；原生返回句柄可保留注册，注册/最终 describe 失败不掩盖首次错误和 mutation。`native_evidence` 保留 IFace2 分派、五项最近点、全参数、实际树序列和已读定义。首错独立，后续清理异常另列。

只清除本操作从空状态建立的选择。不关闭 CAD、不回滚撤销写入、不删除失败特征、不保存失败模型、不主动结束未知命令，也不调用 Cut。命令状态不明另报清理阻塞，交由唯一统筹处理。

## 可测性与待完成的原生门槛

便携：输入/结果合同、CLI/SDK/MCP 接线、注册/戳/lease/身份、未知作用域、失败 mutation、QI/方法分派及原件回放、反符号孔心/盲孔/错误圆柱/缺失出口/错误 loop/非有限数等负控。

专项入口：[Windows 公共接口脚本](../../scripts/ci/verify-public-simple-hole.py)。它只连接统筹已经拥有的 daemon，不创建或接管 CAD，不派发任务，不改工作流。支持 create / inspect / reopen 与 CLI / typed SDK / MCP stdio；请求发送前持久化 permit，失败不重发，保存仅在检查通过后且显式给新路径。需要 exact checkout SHA、Windows、全新证据目录和显式执行开关。

**本轮未运行 Windows 专项。** 统筹必须补齐：三路分别新建 10 mm stock 的单次 writer；完整 Scope 及树类型证据；同一孔不重建的 stock 10→25 mm 修改和定义/原生身份保持；10 和 25 mm 原件保存、独立 readonly/resolved 重开、文件 SHA 前后不变；真实 MCP 传输；强制退出与否、实际 CAD 自然退出码、首错及最终清场。现有通用 feature.set-depth 不保证支持带 SketchHole 的 stock，专项脚本不越权假设可用，也不暗中修改该公共能力；增厚由统筹在同 STA 的专门已审验收夹具执行，随后用 inspect 验证既有 feature_id。脚本单阶段通过不等于最终验收完整。

禁止将这份候选合 main 或发布，直至上述证据完成并复核。主导者负责最终整合、原生调度和清理。

## 作用范围回执复核

成功回执必须与实际读取路径一致。FeatureScope 关闭时不应出现 AutoSelect，只有显式选择实体时才能出现 GetFeatureScopeBodiesCount。AutoSelect 必须是布尔值且原生类型标记为 bool。五个矛盾回执的负控先复现误接收，修复后均被拒绝。失败回执仍保留原始观测。此改动不改变 SimpleHole2 参数，真实作用范围和保存重开仍待验证。

## 单实体作用范围对照（2026-12-14）

在 Windows ARM64 客体、AMD64 进程上，两轮分别使用全新单实体样件，每件只调用一次 SimpleHole2。23 个参数中只改第 19 位。两个原件的 ZIP 摘要及 CRC 均已核对。

| 私有观察 | UseFeatScope / UseAutoSelect | 原件 SHA-256 |
| --- | --- | --- |
| r6 | false / true | `2b7659c958422765fd00a87934795049e7d870cbd325ea43145f0796d9f48ff2` |
| r7 | true / true | `1fdc2d7cc4e7edd3ca690c7e5cf9ce4453c71c5855d3151db95defcea1f0af89` |

两轮直接读取的 FeatureScope、AutoSelect 和 GetFeatureScopeBodiesCount 均为 true、false、-1。两次枚举模型实体相同只证明文档中有一个实体，不能证明该实体属于孔的显式作用范围。r7 最后记录的是文档状态，失败原因是前一步观察到的计数异常。CAD 自然退出 0，worker、外层及计划任务均退出 1。没有增厚、保存或重开。保留原创建参数和拒绝条件。

## 创建后核验与只读查询分离

r8 私有原件 SHA-256 为 `a9f0991953589b1fea43bdf882f7b051dae5c972a283d010692ec345a9758752`。原参数下直接读到 true、false、-1，取新定义并获得选择访问权后计数为 1，数组唯一项与创建前后两个实体引用双向一致。更新戳 146 → 147 → 148，配置、选择及修改标志保持。该对照未增厚或保存。

只有单次创建成功且重建后，才允许在同一写请求中对显式范围的 -1 做独立核验。保留被动读数，另记访问期间的计数、身份核对、释放与更新戳。释放后重新检查文档及实体，再开始原有的被动几何与定义观察。`observation_unchanged` 仅覆盖该被动阶段。只读 inspect 不取得选择访问权，计数 -1 仍拒绝。公开创建、增厚贯穿与新进程重开尚未通过原生验收。

Windows 专项按实际 CLI 扁平返回核对 action、request_id、退出码与重放标志，原始 stdout 另存。创建后的独立只读 inspect 若无法读取作用域，专项仍会停止。

## 2026-12-14 交接

产品提交 `ba56391aeffc2ff54e9224e959128fad651b80b5` 的[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49263324355) 通过。此前 cd05ac2 的 SDK 类型未同步，修复后已复核生成器输出。Mac 完整测试运行 4453 项，跳过 37 项，其余通过。86 个本机通信相关测试方法另行复跑全部通过。便携测试需要允许绑定本机回环端口，并确认 Python 隔离子进程和主进程加载同一检出的 SWCLI。

私有单实体测试 r9 首次在几何探针把元组当成方法调用，原件 SHA-256 为 `82f4b1cb918f245af06edc4be24d7b826c39b3dbf51f1a1b9c8431041f2ec20b`。修正探针后在全新样件上单次创建。10 mm 增厚到 25 mm 后仍贯穿，独立只读重开半径 3 mm、体积 29293.141653 mm³。取得选择访问权后作用域内只有一个匹配实体。重开时更新戳 155 → 156 → 157，未标脏，文件摘要不变。

- 写入归档 SHA-256 为 `38418b4b80911a7fb5ed12ef24495df0701687d9aa179c56922de2d2c89a868e`。
- 重开归档 SHA-256 为 `d53e0b4eb5d70d26952d5b608df00fba29e1bc2713968799278d6cbfc4f82ce3`。

以上两份原件均为私有探针。尚需将改变更新戳的检查与公开被动查询隔离，并在实际安装的候选上验证 CLI、SDK、MCP 创建、增厚、保存与独立重开。保留被动 -1 拒绝及多体限制，不合入主线。

## SDK 创建试验 c25669b7

[分支 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49265745692) 已通过。首轮私有驱动在读取矩形草图 ID 时误取顶层字段，未拉伸。第二轮完成母体及选面后发送一次 SDK 请求，特征树检查拒绝，三个写入标志均为 false，未调用 SimpleHole2。两轮未保存，内层监督因活动文档强制终止本轮 CAD 与 daemon，退出码为 1，已清场。两份原件 SHA-256 分别为 `b017d1442096ade913f8f8fb403a4c9796855737a8535b31be249ebde0b85a91` 和 `1aa0603f23b28503f2adf3fc52f170ed3b4b933b2a5592a93a4be9feac19ba4a`。

补充匹配实测 27 项模板前缀及矩形草图、拉伸顺序。检查方程数、设计表和内部配置表子节点；新增尾部草图须归属孔。创建后树形仍待原生确认。未知节点、附加切除、重复文件夹和配置异常继续拒绝。

## SDK 创建后定义接口转换

[普通 CI](https://github.com/YJBeetle/SWCLI/actions/runs/49269448037) 通过的 f51afab 在第三轮单次 SDK 请求中已返回特征且重建成功。随后 CastTo 自动生成 makepy 包装失败，写入标志均为真。保留该失败，不复用模型。候选改用装机类型库的 ISimpleHoleFeatureData2 IID 直接查询接口，未取得接口时停止，不回退到未核实的定义。该转换仍需独立新件实测。

## 2026-12-15 显式核验重开后的作用域

`ffd09b1b` 在 Windows ARM64 客体、AMD64 进程下完成 SDK、CLI 和真实 MCP stdio 各一次创建，另完成 SDK 保存和独立进程只读重开。重开后被动读取返回 `FeatureScope=true`、`AutoSelect=false`、数量 -1。原有 `simple-hole-inspect` 仍拒绝把未知数量当作一个实体，实测更新戳保持 148。

新增候选 `feature.simple-hole-verify-scope` 只接受已保存、干净且只读打开的单一活动零件。必须显式提供文档租约与当前更新戳。SDK 调用为 `client.feature.simple_hole_verify_scope(document_id=..., expected_update_stamp=..., lease_id=...)`，MCP execute 使用空参数对象及相同上下文。

```sh
swcli feature simple-hole-verify-scope --document <document-id> --if-update-stamp <stamp> --lease <lease-id> --json
```

此操作只用于上述被动数量为 -1 的单孔场景。访问选择会暂时回滚模型。核对唯一作用域实体，释放选择后再次核对实体身份、特征树和几何。操作不调用建孔、改定义、重建或保存。成功时 `observation_unchanged=false`，`mutation.attempted=true`、`creation_returned=false`、`may_have_changed=true` 表示发生了影响更新戳的选择访问。调用方须使用返回的新戳，重新取得实体 ID。访问后失败也要重新查询状态，禁止自动重试。独立入口随后由 b07600e 在同一保存件的只读副本上实测通过。原始数量 -1，选择访问后 1，双向身份相同，释放后戳 148→150，旧面 ID 失效。原件和副本 SHA 相同，全链自然退出 0。原始归档 SHA-256 为 f3eb91d2bcc360f7b4e73b9ad2c72392119d58ce991b658527d593992bf3484c。
