# A12 三孔线性阵列改距

## 重开后显式准备改距

创建时用 `include_references=True` 留下阵列、种子和方向边的三条原始引用。保存后记录文件 SHA-256。重开时选择可写、无未保存修改的 SLDPRT，获取当前文档的租约与更新戳。下例把已保存的 12 mm 改为 6 mm。

```sh
swcli --session modeler feature linear-pattern-verify-axis --references "$REFS_JSON" \
  --prepare-edit-sha256 "$SHA256" --document "$DOC_ID" --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

确认回执 `prepared_edit_sha256` 与文件摘要一致。用本次返回的 `feature_id` 和 `snapshot.update_stamp` 作为下方的 `PATTERN_ID` 与 `NEW_STAMP`。选择访问会推进更新戳，使旧实体 ID 失效。

```sh
swcli --session modeler feature linear-pattern-set-pitch "$PATTERN_ID" --expected-pitch-mm 12 --pitch-mm 6 \
  --document "$DOC_ID" --if-update-stamp "$NEW_STAMP" --lease "$LEASE" --json
```

SDK 与 MCP 参数为 `prepare_edit_sha256`（64 位小写十六进制）和 `expected_pitch_mm`。原间距限 6、8、10、12 mm，目标限 6、10、12 mm 且须不同。文档、文件路径及摘要、会话、租约、更新戳和原生身份均须匹配。一次准备只允许一次改距。确认结果后另行保存。普通只读核验不传摘要，不授予编辑权限。

Windows 33.5.0 公开 SDK 在 12 mm 副本上准备时更新戳 174 → 176，写入与提交各一次，保存后为 184。错误摘要、以种子替代方向边、错误旧值、再次改距均遭拒绝。独立进程只读重开后使用最初 8 mm 创建时的三条引用，双向身份全部匹配，定义和特征树与保存时一致，孔心 X 为 0、6、12 mm。核验后戳为 186，文件摘要不变。两阶段均自然退出。CLI 和 MCP 仅测参数传递。

## 同一会话连续改距

从本会话创建的 8 mm 三孔阵列开始。首次编辑省略旧间距，后续编辑须先显式保存，沿用原特征 ID、创建会话、有效租约和上次编辑返回的更新戳。示例假定已将 8 mm 改为 10 mm 并保存。

```sh
swcli --session modeler feature linear-pattern-set-pitch PATTERN_ID --expected-pitch-mm 10 --pitch-mm 6 \
  --document DOC_ID --if-update-stamp CURRENT_STAMP --lease CREATION_LEASE --json
```

SDK 的 `client.feature.linear_pattern_set_pitch` 和 MCP 的 `execute` 使用 `expected_pitch_mm`。后续旧值与目标值均限 6、10、12 mm，且必须不同。创建时可用 `include_references=True` 保留三条引用用于独立核验。后续每次改距都要重新解析原阵列、种子切除和方向边，核对完整定义、孔心及孔底。修改不确定、重建失败或清理失败时不再授权。只有本会话创建的 8 mm 阵列可开始连续编辑。重开件须走上方的一次性准备流程。

Windows 33.5.0 公开 SDK 验证同一特征 8 → 10 → 6 → 12 mm，每次各一次间距写入和提交，每次显式保存，更新戳依次为 158、166、174。10 mm 时故意传入旧值 12 mm，返回 `DocumentUpdateConflict`，文档保持干净，戳与文件摘要不变。独立进程以 resolved、只读方式打开同字节副本，使用创建时的三条引用调用 `feature.linear-pattern-verify-axis`。三项原生身份双向匹配，定义和特征树一致，孔心 X 为 0、12、24 mm。选择访问释放后更新戳从 174 变为 176，修改标记仍为 false。源件和副本哈希未变，两轮 CAD、工作进程及任务自然退出 0。CLI 和 MCP 验证参数传递。

## 早期单次改距验证

基于 1b95334a 在 Windows 宿主用三个独立零件分别创建 8 mm 阵列、保存基准、改距一次、重建并显式保存。每次回执记录一次 D1Spacing 写入和一次 ModifyDefinition。新 SOLIDWORKS 进程以 resolved、只读方式打开同字节副本，用编辑前的三条原始引用调用 `feature.linear-pattern-verify-axis`。原阵列、种子、方向边分别双向匹配，完整定义和特征树与写入后相同。重新注册的特征 ID 与写入时不同。

| 节距 mm | 孔心 X 坐标 mm | 重开质心 X 坐标 mm |
|---:|---|---:|
| 6 | 0、6、12 | −0.05069014 |
| 10 | 0、10、20 | −0.08448357 |
| 12 | 0、12、24 | −0.10138029 |

三孔底均在 Z=4 mm。核验轴时选择访问与释放使更新戳从 158 变到 159、160，文档保持未修改，文件哈希不变。两进程自然退出 0。写入归档 SHA-256 为 `aaf1a550da39b8b0e8014c15e87831e01c461c3376ef35c1dd1b52cb3f0179f2`，独立重开归档为 `c685a9449c9d1bc7fa79b343ecaa8ff933d4a495715fb48ca4a6e8453a74cc7f`。本轮三入口仅做便携参数转发测试。当时创建仅允许 8 或 10 mm，普通只读重开核验不恢复写入权限。

## 状态与边界

2026-12-15，Windows ARM64 客体、AMD64 进程。SDK 在提交 `876a1cd` 上完成一次改距和保存。原验收脚本误拒请求边界序号 0，原轮次失败。修复后在真实日志上核实关键原生操作各一次，未重复编辑。当前不增加插入菜单创建计数。

现有 `feature.linear-pattern` 仍然创建阵列，`feature_id` 仍表示 Cut 种子。新增编辑操作的 `feature_id` **只表示原 LPattern 本身**；两者不混用。

- `feature.linear-pattern-set-pitch` / `client.feature.linear_pattern_set_pitch(...)`：只允许目标 6、10 或 12 mm、含种子总数 3 的固定阵列，保持创建或准备时的租约，每次校验当前更新戳。
- `feature.linear-pattern-inspect` / `client.feature.linear_pattern_inspect(...)`：读取固定 6/8/10/12 mm 定义、原生身份与实际几何。可传已注册 `feature_id`，或原始三角色 `references`，后者只在完整原生验证后发新短 ID。**被动检查或仅打开文件不授予编辑资格**。
- MCP 统一使用 `execute` 和上述 operation；能力、参数、结果、SDK 同源生成。两项都要求明确文档且原文档已经活动，不临时激活。

## 调用

```text
swcli feature linear-pattern-set-pitch PATTERN_ID --pitch-mm 10 --document DOC_ID --if-update-stamp CREATION_STAMP --lease CREATION_LEASE --json
swcli feature linear-pattern-inspect PATTERN_ID --document DOC_ID --json
```

```python
result = client.feature.linear_pattern_set_pitch(
    feature_id=pattern_id, pitch_mm=10, document_id=document_id,
    expected_update_stamp=creation_stamp, lease_id=creation_lease,
)
observed = client.feature.linear_pattern_inspect(
    document_id=document_id, references=original_references,
)
```

MCP `execute` 的编辑参数为 `{"feature_id":"f-…","pitch_mm":10}`，文档、更新戳、租约放在上下文。只读重开可用 CLI `--references` 传包含 `pattern`、`seed`、`direction` 三个 Base64 字符串的 JSON 对象，不传旧短 ID。

## 实现与拒绝

主体是四个独立模块：`linear_pattern_edit.py`、`hosts/windows_linear_pattern_observation.py`、`hosts/windows_linear_pattern_edits.py`、`daemon/linear_pattern_edits.py`。共享文件仅注册操作/命令/结果、生成 SDK、文档条目和创建后绑定钩子。无工作流改动。

创建成功且完整结果校验通过后，登记原阵列、原 Cut、原方向边的实际 COM 对象、会话、租约、配置、创建戳。直接创建 10 mm、外来同形件、关闭后重新打开、另一个会话或过期租约都不能得到资格。绑定保留于文档条目；不写入模型、全局表或文件。关闭文档时清除。

写前要求：SOLIDWORKS Revision 33.5.0；活动单配置零件、空选择、无草图编辑/运行命令；无方程、设计表、冻结、回滚、抑制、view-only；写入须非只读。完整树只有一个原 LPattern、一个原 Cut。未知原生类型、状态、访问失败直接拒绝，无启发式同名重绑。

定义检查包括间距、实例数、SpacingAndInstances、非实体/非几何阵列、无第二方向、无跳过、无可变实例/草图、原种子数组和原方向。原方向必须为 Y=15、Z=0 的精确板边，原反向设置必须与 +X 一致。种子为原生 4 mm 盲 Cut。每个角色使用原始持久引用解析，并严格要求双向 `IsSame` 的整数返回 1；不把 `True`、未知值、同名或同形当身份。

只读阶段直接通过 `GetDefinition` 读取完整定义，禁止调用 `AccessSelections`。种子数组或方向引用不可读时立即拒绝。读取前后更新戳和状态必须一致，再核验三孔几何。写阶段重新取得定义与访问权，仅一次 `D1Spacing = pitch_mm / 1000`、一次**原对象** `ModifyDefinition`。成功后由提交负责恢复旧定义。编辑前后各在租约内用独立定义访问方向边并释放，逐次检查戳 +1、+2，重新获取几何句柄。写入窗口要求原创建戳 +3，setter 前和提交前都检查。重建后重新核验原引用及间距，返回最终戳。独立重开采用显式 verify-axis，被动 inspect 仍禁止访问选择集。

消费资格发生在 setter 前。setter、提交、重建、后验或最终描述失败均不重试；可能变化时撤销资格并退役旧拓扑句柄。提交 false/异常意味着访问所有权未知：记录首错、清理错误、`may_have_changed=true`，不猜测释放、不 Undo、不删后重建。读访问未恢复也撤销资格。当前更新戳的第二次请求依然拒绝。

几何要求固定 60×30×10 mm 单可见实体、零片体、12 面，孔径 4 mm、盲深 4 mm。孔 X 从 0/8/16 到 0/p/2p，p 为目标节距。验证外板平面、圆柱壁、底部圆边中心和墙—底面真实邻接、体积、面积、质心；任意平面参数点的 X/Y 不用作孔心。体积与面积相同不能证明节距编辑。

## Windows 三路专项（仍需完整运行）

使用匹配候选 SHA 的安装 wheel 与脚本；记录产品/验收 SHA、wheel SHA-256、Python/OS/CAD 架构、Revision 和安装文件对比。不得以脚本目录 SHA 代替所装产品 SHA。脚本基于已有专用宿主管理器，要求 `python -I`，独占 SOLIDWORKS 33.5.0、无已有 CAD 进程、安装模板可用。每轮使用新的 `RUNNER_TEMP` 直接子目录。

```powershell
python -I scripts/ci/verify-public-linear-pattern-edit.py --output "$env:RUNNER_TEMP\a12-writer-01"
if ($LASTEXITCODE -ne 0) { throw "A12 writer failed; preserve first error and original files" }
python -I scripts/ci/verify-public-linear-pattern-edit-read.py --writer "$env:RUNNER_TEMP\a12-writer-01" --output "$env:RUNNER_TEMP\a12-reader-01"
if ($LASTEXITCODE -ne 0) { throw "A12 reader failed; do not retry mutation" }
```

Writer 每条 CLI / typed SDK / MCP stdio 路线分别创建隔离 8 mm 件、保存真实 before 文件、拒绝旧戳/9 mm 越界目标/种子代阵列/错租约，独立核拒绝后几何；然后公开编辑一次、核当前戳重复拒绝与旧拓扑句柄失效，保存 after、关闭。保存 before 若改变创建戳则停线，不更新绑定绕过。每份 checkpoint 使用排他新建并 fsync，不复用报告名、原地替换正在打开的文件或循环重试 WinError 5。

Reader 先校验 writer 自然退出、原件摘要与三个路线，再启动新宿主；比较 CAD/daemon 进程、拒绝旧短 ID、用 writer 的原始三角色引用重新解析，实际 resolved/read-only 打开，核定义、原生身份、几何、健康和关闭后字节不变。观察失败不得切换为可写、重建或保存。复用的宿主管理器在失败超时可能强退**其自身**进程；任何强退都会使验收失败，必须保留该事实。

## 证据缺口与完成判据

- 被动检查在当前实机拿不到方向边，仍严格拒绝。三路完整的创建、改距、保存与独立重开证据尚未齐备。运行时逐项严格核；不支持即拒绝，而非预先宣称校准成功。
- 普通 CI 和模拟 COM 不证明 native 编辑、身份或只读重开。`identity_preserved` 仅是当前请求实际检查结果，不是通用跨版本拓扑保证。
- 原生日志只有显式包裹覆盖；专项 trace 核一次 setter/commit/rebuild/error-check 与已记录的禁用调用，**不宣称“没日志就绝无删除”**。需源码审查、原对象双向身份与原始参考相互印证。
- 1213 离线包的 20 类归一化判据不是本产品结果格式。当前脚本可跑三路正控与指定负控，不伪造完整 20 类原生证据；同名删除重建校准、直接 10 mm/外来件、更多 UI/配置/错误注入负控需由 Codex 另行在独立校准件执行。禁止在正控件制造第二次写。
- 合入前必须补齐三路原生 writer/reader 成功、精确安装来源、原件摘要、首错及清理记录、必要负控与独立复核。普通分支原生 job skipped 不是通过。

本地复跑：`PYTHONPATH=src:tests python -B -m unittest test_linear_pattern_edit test_linear_pattern_edit_observation test_linear_pattern test_linear_pitches`；`python -B scripts/dev/generate-sdk.py --check`；`python -IB scripts/ci/verify-sdk-types.py`（依赖与普通 CI 一致，`mypy>=1.15,<2`）。

## 原生调用记录的复核范围

三路编辑分别绑定不同请求。拒绝项一旦进入间距写入、提交或重建，即使成功请求本身完整也判失败。调用序号在单个请求内递增，开始和结束配对，进程号与序号必须是正整数。检查依赖已有 native_call 记录，不能证明未记录的调用不存在。方向边的原生身份仍须单独核对，缺失时继续拒绝。

## 8 mm 保存件的方向轴对照

2026-12-14 在 Windows ARM64、AMD64 应用、SOLIDWORKS 33.5.0 上使用同字节副本只读打开，沿用原创建进程的引用。归档 SHA-256 为 `c4da789cbf69578bcfb2b7738626bc66d315b0cdfa7d83a6fac16eb83f459959`。

| 阶段 | 更新戳 | 方向轴 |
| --- | ---: | --- |
| 直接读新定义 | 150 | GetD1AxisType 为 1，D1Axis 为空 |
| 新定义获得选择访问权 | 151 | 与原方向边双向 IsSame 均为 1 |
| 释放选择访问权 | 152 | 未再次取轴 |

三阶段均未标脏，选择数为零，配置不变。种子在前两阶段均匹配。没有设置间距、保存或重建，源件和副本摘要不变，进程均自然退出 0。

直接读取缺少方向身份。获得选择访问权可核对身份，但会改变更新戳，写前检查同样受影响。不能用轴类型、几何相似或固定加二替代身份和并发检查。下一步应将需要回滚的核验隔离到独立副本，明确区分原文档与副本状态，并在实际写入会话重新核对方向和目标。当前公开入口继续拒绝。

## 父特征无法唯一确定方向边

2026-12-14 的只读对照归档 SHA-256 为 `fae60af94129787099c44044ffee902be9222124a0964f206680db35b40eccc6`。GetParents 返回种子切除和拉伸凸台，种子双向匹配。18 条边中有四条平行于 X 轴。原引用仅匹配 y=15、z=0 mm 的边，其余三条双向 IsSame 均为 0。此处原引用来自创建时的记录，不能据此推断当前阵列仍使用该边。被动读取 D1Axis 仍为空，更新戳保持 150，文件摘要不变。

禁止用父特征、平行方向或唯一坐标命中代替当前定义中的选边。后续试验保留被动 inspect 的不改戳承诺。需要回滚的核验应单独验证独占租约、进入前的预期戳、释放后的真实戳和旧戳拒绝，并以同一凸台的另一条平行边作为负控。若原目标、配置、租约或方向身份无法证明，禁止进入间距写入。

## 2026-12-15 独立重开的方向边核验

被动查询保持原合同。当前实机在未访问选择时 D1Axis 为空，单凭父特征和四条平行边不能证明被选边。未传准备摘要时，`feature.linear-pattern-verify-axis` 用于只读打开的干净 SLDPRT。传入原始 pattern、seed、direction 三条持久引用，明确提供文档、租约和更新戳。

```sh
swcli feature linear-pattern-verify-axis --references '<原始三条引用的 JSON>' --document <document-id> --if-update-stamp <stamp> --lease <lease-id> --json
```

SDK 方法为 `client.feature.linear_pattern_verify_axis`。MCP execute 使用相同操作名和上下文。仅当被动方向缺失时执行一次选择访问，核对方向、种子和持久引用，在 finally 中释放成功获得的访问权。按已有私有观察严格检查进入和释放各增加一次更新戳，释放后重取边句柄并核几何。成功回执携带 axis_access 三个戳与最终 snapshot，旧实体绑定失效。此操作不提供编辑授权，不执行 setter、ModifyDefinition、重建或保存。单独核验不能替代 8→10 mm 编辑测试。SDK 已在原 8 mm 保存件上验证三个角色和更新戳，释放后文件哈希不变。

独立 SDK 进程重开 `876a1cd` 的 10 mm 保存件，原阵列、种子和方向边引用均双向匹配。孔心 X 为 0、10、20 mm，孔底 Z 为 4 mm。更新戳 158→159→160，modified=false，旧边引用失效，源件和副本摘要不变，独立读取各进程正常退出。原写入脚本的序号判定失败另保留，CLI 与 MCP 编辑仍待专项验证。
