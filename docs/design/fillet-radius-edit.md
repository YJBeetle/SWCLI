# F17 单边与双边圆角半径编辑

## 小半径编辑（开发版）

`feature.set-fillet-radius` 接受 0.1 至 0.3 mm 之间的任意目标（含边界），并保留 1.5、2.5、3 mm。2 mm 仍是创建基准。零件、边和会话条件不变，不能据此编辑任意边集合。新旧半径之差须大于 0.00002 mm，以免两次几何读回的容差区间重叠。

单边圆角在同一创建会话显式保存基准后，可执行以下命令。收到成功回执后另行保存。写入状态不确定时先检查模型，勿重发。

```sh
swcli --session f17 feature set-fillet-radius "$FEATURE_ID" --expected-radius-mm 2 --radius-mm 0.2 \
  --document "$DOC_ID" --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

Windows 33.5.0 上，`ac3ebdc3` 公开 SDK 单次将 2 mm 改成 0.2 mm，重建后读回定义和几何，核对邻接及相切后保存。独立进程以只读、完全解析方式重开同字节副本，实测单实体 7 面、半径 0.2 mm、面积 3799.124425 mm²、体积 11999.914159 mm³。圆角面 9 点最大距离小于 0.000001 mm。源文件和副本 SHA-256 均为 `56086995da2a4f6ab909337900bdfdc3f1ce330f34a6edecc8cb6bb99729de0c`，读前读后相同。

另一个新件在同一公开 SDK 会话中依次从 2 mm 改为 0.1、0.3、0.173 mm，每次重建后复核定义和几何，分别保存，更新戳为 155、162、169。第一次保存后传入错误旧值 0.15 mm，返回 `FilletEditSourceMismatch`，五项变更标志均为 false，戳仍为 155。该件核对关闭时的文件摘要，未独立重开。

本轮重开核对几何，未跨进程核对小半径的原始边及支撑面引用。CLI、MCP 只测参数转发及拒绝处理。

## 重开后单次改径

适用于下述 40×30×10 mm 单实体、单配置样件的正 X、正 Y 交线。创建时指定 2 mm 半径，传入明确的文档、更新戳、租约，并要求返回持久引用。

```sh
swcli --session f17 feature fillet "$EDGE_ID" --radius-mm 2 --include-references \
  --document "$DOC_ID" --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

保存响应中的 `references` 对象，包括 `fillet`、`edge`、`support_x`、`support_y`。创建前无法确认源引用会拒绝创建。若创建后无法取得圆角引用，先查看变更回执和模型状态，避免重复创建。显式保存并记录 SLDPRT 的 SHA-256（64 位小写十六进制）。

用新会话打开可写、无未保存修改的文件，获取当前文档 ID、更新戳和租约。先从 `features` 取得唯一圆角的当前 `feature_id`，再交给改径命令。下例从 2 改到 3 mm。

```sh
swcli --session reopened feature list --fillets --document "$DOC_ID" --if-update-stamp "$STAMP" --json
swcli --session reopened feature set-fillet-radius "$FEATURE_ID" --expected-radius-mm 2 --radius-mm 3 \
  --references "$REFS_JSON" --reopen-sha256 "$SHA256" \
  --document "$DOC_ID" --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

SDK 和 MCP 对应参数为 `include_references`、`fillets`、`references`、`reopen_sha256`、`expected_radius_mm`。枚举不授予编辑权。写前核对当前文件、原圆角、回退时的原边与两张支撑面、定义及几何。旧值可为 2 mm 或任一支持的目标半径，改变量须满足上方限制。修改后单独保存。本次打开不续发下一次编辑权限。早先未留四条引用的文件无法直接使用这条路径。

Windows 33.5.0 公开 SDK 使用三个独立进程。首个进程创建 2 mm 基准并保存。第二个进程打开同字节副本，错误摘要和错误旧值均在选择访问前被拒绝，戳保持 148。改到 3 mm 后戳为 155，显式保存成功，错误和警告均为零。带或不带引用的重复改径都被拒绝。第三个进程以 resolved、只读方式重开，单实体 7 面，半径 3 mm，圆柱轴线通过 (17, 12) mm，9 个采样点最大距离小于 0.000001 mm，体积 11980.685835 mm³，文件摘要未变。三阶段均自然退出。该末次读取核对几何，CLI 和 MCP 仅核参数传递。

## 同一创建会话连续改径

沿用下方的 40×30×10 mm 样件及原始 2 mm 圆角。首次改径省略 `expected_radius_mm`。每次编辑成功后，必须先显式保存并检查保存后的文档状态，再用相同文档、特征、创建会话和有效租约提交下一次编辑。以下示例假定上一次已保存为 3 mm。

```sh
swcli --session f17 feature set-fillet-radius FEATURE_ID --expected-radius-mm 3 --radius-mm 1.5 \
  --document DOCUMENT_ID --if-update-stamp CURRENT_STAMP --lease LEASE_ID --json
```

SDK 的 `client.feature.set_fillet_radius` 和 MCP 的 `execute` 均在原业务参数上增加 `expected_radius_mm`。后续旧值须匹配上次保存的目标半径，改变量须满足上方限制。旧值缺失或不符会在进入选择访问前拒绝。每次写入消耗当次授权，仅在提交、重建、定义和几何核验、清理及最终上下文检查均成功后生成下一次绑定。继续沿用原边及支撑面引用，重开后不继承创建会话的权限。

Windows 33.5.0 公开 SDK 在同一新件完成 2 → 3 → 1.5 → 2.5 mm，三次显式保存，更新戳分别为 155、162、169。当前 3 mm 时故意传入旧值 2.5 mm，返回 `FilletEditSourceMismatch`，五项变更标志均为 false，戳仍为 155。独立进程只读打开同字节副本，复核单实体、7 面、圆柱半径 2.5 mm、轴线位置、圆角上 9 个点及体积 11986.587385 mm³。两进程自然退出，源件与副本哈希不变。重开仅验证几何。CLI 和 MCP 仅验证参数传递，`native_acceptance=false`。

此前首次脚本在 3 mm 保存后误从 `document_after` 读取文档 ID，任务失败并强制回收自有实例。修正后从 `document` 读取身份，从 `document_after` 读取保存后状态，使用全新样件完成上述验证。

## 独立重开核对原边与支撑面

Windows 宿主用三个新件复用下述编辑流程。专用验证程序保留创建前的原边、两张支撑面引用及创建后的圆角特征引用。写入进程对各件仅修改一次并显式保存。独立进程只读打开同字节副本，将原特征引用解析到唯一圆角。访问选择期间，原边与定义中的唯一边双向匹配，原支撑面引用分别匹配不同的相邻面。重新核实半径 1.5、2.5、3 mm 和单边定义，释放后复核特征健康及几何。三个样件的更新戳均为 155→156→157，选择恢复为空，修改标记保持 false，原件与副本摘要未变。

两次 CAD 和计划任务均自然退出 0。写入归档 SHA-256 为 `0e8f194cc819a821e8411f92a6e5c218d5e62e0551175939cbab9132502a7400`，重开归档为 `4c9c49b3b2ba5fc52ddca1d0a72e8c28af583183cd6e58cccf41e0404cf86c37`。该轮引用仅供专用程序复核，当时未开放重开后编辑权限，未补测三入口传输。

## 早期单次编辑验证

在 5a610e85 基础上扩展目标半径。每个样件从 2 mm 开始，只能编辑一次。写入值按毫米转米，提交前只接受旧值或本次目标值。提交后重新获取定义，核对请求半径、几何半径、体积及面积。其他合法目标值也不能替代本次请求。

Windows 33.5.0 的宿主操作入口分别创建三个独立样件，保存基准、修改、重建并显式保存。新进程以 resolved、只读、非 view-only 打开同字节副本。三个样件均有 7 面、15 边、10 点，邻接与 6 处相切采样通过。观察前后更新戳不变，文档保持干净，原件和副本哈希未变。

| 目标 mm | 重开体积 mm³ | 重开面积 mm² |
|---:|---:|---:|
| 1.5 | 11995.171459 | 3792.596237 |
| 2.5 | 11986.587385 | 3786.587385 |
| 3 | 11980.685835 | 3783.261057 |

写入及重开进程均自然退出 0。原始归档 SHA-256 分别为 `1e34eac02e1e2694860d5cccedf74bac8c006f43682359f58364facb047e53c1` 和 `6d1a4c9a81b041180d8df0b27663c8371b80a4520c5139db25f65962d1c3a9d2`。三入口参数转发经便携测试覆盖。该轮未验证各入口原生传输和跨进程原边身份，保留 `native_acceptance=false`。

## 2026-12-15 F17 提交后复核

33fe85fd 的工作站隔离对照中，单次写入 0.003 m 后属性仍为 0.002 m。一次 ModifyDefinition 和重建后新定义为 0.003 m，几何半径 3 mm。对照未保存编辑件且强制清场，不算正式通过。

新候选按 33.5.0 类型库显式写入双精度半径。暂存期只接受精确旧值或目标值，复核全部模式、原边、支撑与租约。提交一次后仍须重新获取定义并确认 3 mm 和完整几何，失败不再写入。fffd7b96 在 x64 工作站以 SDK 单次提交并保存 3 mm 圆角，原验收脚本误查保存前状态，强制清场且整轮失败。fd050769 修正了保存状态核验。新进程只读重开同字节副本，实测半径 3 mm、7 面、体积 11980.685834705771 mm³，各进程自然退出。尚未跨进程核实原边身份和完整定义。



### 初版候选记录（历史）
基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，候选分支 `codex/astra-f17-1214`。本次由一个独立对话直接开发，不使用子代理；Codex 负责原生调度、独立复核、整合及唯一清理。本功能不增加插入菜单创建项计数。

## 实际入口

```sh
swcli --session f17 feature set-fillet-radius FEATURE_ID --radius-mm 3 \
  --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE_ID --json
```

Python SDK 使用 `client.feature.set_fillet_radius(feature_id=..., radius_mm=3, document_id=..., expected_update_stamp=..., lease_id=...)`。MCP 使用通用 `execute`，操作名 `feature.set-fillet-radius`，parameters 为 `feature_id` 和 `radius_mm`，上下文在顶层。三路共享请求/结果合同；不会自动启动 daemon、激活背景文档、保存、删除重建或重试。

1. 用公开创建链在活动零件中生成中心 40×30×10 mm 长方体，完整列出边。
2. 在明确文档 ID、更新戳及租约下，对 `(20,15,0)→(20,15,10)` mm 那条原边调用 `feature.fillet` 创建 2 mm 圆角。保留返回的准确 `feature_id`。创建前捕获原边及两支撑面的验证持久引用，成功后在该文档注册私有一次性绑定。
3. **保持同一 daemon、创建会话及同一有效租约**，显式保存 2 mm 基准，再读取当前更新戳。操作要求 clean、可写、活动、单配置、单实体、无选择、无活动命令和草图编辑。
4. 首次调用上述编辑时省略旧半径。成功后显式保存，后续改径按下述条件提交。旧边/面短句柄已退役，必须重新发现。

仅凭同形几何、名称或重新枚举得到的短 ID 不授予写权限。重开件须按上面的单次改径流程核对单边四条或双边七条引用及文件摘要。零/负/bool/非有限/错误单位以及 2、30 或其他不在允许集合内的目标在请求层拒绝；此限制不是一般几何半径范围。

## 实现与未知行为边界

- 独立模块：`fillet_radius_contract.py`、`daemon/fillet_radius_edits.py`、`hosts/windows_fillet_radius_edit.py`、`hosts/windows_fillet_geometry.py`。公共文件仅增加注册、一个文档私有绑定字段、CLI 路由及生成 SDK。
- 候选平台限定 native Windows 33.5.0，不外推 Wine、其他版本或 Windows ARM64 原生 Python。版本匹配**不代表 F17 已校准**。
- 完整读取 `Type`、profile、asymmetric/multiple/constant-width/curvature/partial/propagation 和 edge/face/loop/feature/hold-line/setback 数量。缺字段、整数冒充 BOOL、BOOL 冒充整数、未支持枚举全部拒绝，不默认 False。
- `GetDefinition → AccessSelections → 完整定义与原边/支撑身份 → 最后上下文/租约检查 → 消耗票据 → DefaultRadius=radius_mm/1000 → 回读 → 一次 ModifyDefinition → 一次 EditRebuild3 → 全树 GetErrorCode2 → 独立定义/几何后验`。
- AccessSelections 的回滚过程中若更新戳改变，当前实现**写前拒绝**，不猜测或归一化戳。这是必须原生校准的行为，不为让测试通过而放宽。
- 成功 commit 后不释放旧 data；独立后验访问用新 GetDefinition 并释放。未 commit 且确认获得的访问释放一次。AccessSelections False/非 BOOL/异常和失败/异常 commit 的访问所有权未知，不猜测释放、不强制重建修复；保留 `rollback_restored=null`、可能影响及消费票据。
- setter 前即标记可能写入并消费票据。setter、commit、后验或清理失败均保留首错与部分特征；清理错误独立列出。没有自动回滚、修复 missing references、重放、删除特征或隐式保存。
- 成功回执含 before/after 定义和几何摘要、mutation、ticket_consumed、rollback_restored、cleanup_errors。`native_acceptance` 固定 False，表示回执不能自认证整套原生验收。

## 真实观察而非只比体积

完整原生 face/edge 枚举和准确 body 身份；7 面、15 边、10 个不同原生顶点；六平面、一解析圆柱；每条边的两个准确相邻面与解析边界匹配，枚举顺序无关。两端边是圆弧，利用 **IEdge.GetClosestPointOn 的裁剪边中点**区分 90° 小弧与补弧，不猜测 Sense/U 区间，也不调用不存在的 IEdge 长度接口。

两条纵向相切线上各采 z=1/5/9 mm：IFace2.GetClosestPointOn 返回 xyzuv，再用 ISurface.Evaluate(u,v,0,0) 取得点/法向；按 FaceInSurfaceSense 校正外法向，不以绝对点积掩盖反向。圆弧与端平面不要求相切。同时核解析体积和表面积；轴反向/沿轴平移允许，错角、错邻接、补弧、分裂面、异常法向或只有正确体积均拒绝。

长度 1e-5 mm、方向 1e-7、定义半径 1e-12 m、体积/面积各 1e-5（mm³/mm²）均是候选阈值。未经真实返回校准，不宣称适用于任意模型。

## 便携测试与 Windows 专项

```sh
PYTHONPATH=src:tests python -B -m unittest test_fillet_radius_edit test_fillet_radius_geometry test_fillet_radius_daemon -v
python -IB scripts/ci/verify-sdk-types.py
PYTHONPATH=src:tests python -B -m unittest discover -s tests
```

模拟覆盖三路接线、当前戳/租约/来源/重复编辑、完整模式和 BOOL 类型、错原边与支撑、邻接/法向/补弧/拓扑/物性反例、setter/commit/access 不明结果、首错及清理记账。它们不是原生证据。

专用脚本 `scripts/ci/verify-public-fillet-radius.py` **不接入或修改工作流**。由 Codex 在经授权的隔离 Windows x64 runner 上安装对应候选 wheel 和 MCP 依赖，核对 SHA 后运行：

```powershell
python -IB scripts/ci/verify-public-fillet-radius.py --expected-head FULL_CANDIDATE_SHA --output "$env:RUNNER_TEMP\f17-radius"
```

脚本验证安装代码与检出逐文件一致，拒绝任何已有 CAD/共享用户宿主和已存在输出目录。复用既有 owned-host harness：三路各自创建、保存 2 mm 基准、单次改至指定半径（默认 3 mm，可传 `--radius-mm 0.2`）、拒绝过期/越界/重复请求和旧拓扑句柄，检查原生日志只有一次 setter/commit，然后保存关闭；writer 自然退出通过后才启动全新 reader daemon/CAD，实际 resolved/read-only 重开，检查半径/体积/文件摘要/状态不变。首错与自然/强制退出沿用 harness 原件，强制退出不算 smoke 通过。发生失败不会重试产品调用。

**专项 smoke 仍不是完整原生验收**：reader 当前通过公开 entity/document 读口核半径、面数及物性，不声称已在只读新进程中重新读取全部圆角定义、持久原边/支撑身份、全邻接或切向采样。必须由 Codex 补独立 collector/原始返回值映射及 TLB 校准；脚本成功仍输出 native_acceptance=False。旧离线 F17 synthetic JSON 不被导入为产品证据，也不认证任何真实日志。

## API 依据与交接遗留

官方 2025 接口语义（文档支持候选路线，不等于 late-bound 返回已校准）：

- [ISimpleFilletFeatureData2 members](https://help.solidworks.com/2025/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.ISimpleFilletFeatureData2_members.html)：模式、目标数及半径访问。
- [swFeatureFilletProfileType_e](https://help.solidworks.com/2025/english/api/swconst/SOLIDWORKS.Interop.swconst~SOLIDWORKS.Interop.swconst.swFeatureFilletProfileType_e.html)：枚举 0 在 symmetric 下是圆形、asymmetric 下是椭圆，因此必须同时拒绝 AsymmetricFillet。
- [IFace2.GetClosestPointOn](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFace2~GetClosestPointOn.html)：五元素 xyzuv。
- [ISurface.Evaluate](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISurface~Evaluate.html)：零阶六元素点/法向，模型点单位米。
- [IEdge.GetClosestPointOn](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IEdge~GetClosestPointOn.html)：五元素结果，第五项未使用。

待 Codex：核 mode getter/返回封送及回滚前后戳；验证 source 引用跨创建/回滚存活；完整三路原始调用与负控；补完整新进程只读重开和错误路径访问所有权；复核证据后再决定整合。开发对话未触碰 VM/SSH/CAD、未原生派发、未合 main、未发布或清理。

## 双边同半径原生试验

SOLIDWORKS 2025 SP5 x64。在 40 × 30 × 10 mm 长方体上选取两条沿 Z 的对角棱，在同一特征中创建 R2 圆角，保存特征、两条边及四张支撑面的引用。首轮编辑驱动在打开零件前误读任务退出码路径，CAD 正常退出，任务退出 1。改由外层核对归档退出码后，在新副本上单次提交 R0.2，另起进程只读重开。两处圆角均通过核验，体积 11999.82831853 mm³，表面积 3798.24884901 mm²，12 个相切采样通过。编辑及重开进程和任务均正常退出，重开前后 SHA-256 为 `76057f2f78693764f89d784a0cd8ba522ac5bedc31c4bf6a3ab72ab2334e5966`。

本试验直接使用原生接口，未覆盖边集合增删或切线传播。

## 对角双边创建（开发版）

清理选择前再次核对数量、标记、顺序和双向边身份。只清除仍可确认属于本次操作的选择。若原生调用已消耗选择则跳过清理，混入外来对象或无法核实时保留现场。

在单配置 40 × 30 × 10 mm 长方体上用 `entity list` 枚举边。按端点识别从 Z=0 到 Z=10 mm 的两条竖边。本例先传 (20, 15) mm 处的边，再传 (−20, −15) mm 处的边。两条边必须来自同一文档、配置和更新戳。限定 Windows SOLIDWORKS 33.5.0、R2、单个等半径特征，不启用切线传播。以下调用任选一种。

```sh
swcli --session build feature fillet "$POSITIVE" --second-entity-id "$NEGATIVE" \
  --radius-mm 2 --include-references --document "$DOC_ID" \
  --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

```python
reply = client.feature.fillet(
    entity_id=positive, second_entity_id=negative, radius_mm=2,
    include_references=True, document_id=doc,
    expected_update_stamp=stamp, lease_id=lease,
)
```

MCP 使用 `execute` 调用 `feature.fillet`，参数同 SDK。检查 `verification.edge_count` 为 2，保留完整 `references`，显式保存后记录文件 SHA-256。双边创建不发放同会话连续编辑权限。若创建或验证失败，先检查 `mutation` 和当前特征树，不自动重试。

## 重开后对角双边改径（开发版）

`feature.set-fillet-radius` 也可修改同一等半径圆角中的两条竖直对角边。基体范围为 X ±20、Y ±15、Z 0 至 10 mm。双边路径需要创建时保留七条原生持久引用，无法用当前边编号代替。

沿用上文重开命令和文件摘要。传入的 `references` 包含下列 Base64 字段。

| 对象 | 边 | X 支撑面 | Y 支撑面 |
|---|---|---|---|
| 正 X、正 Y 角 | `edge` | `support_x` | `support_y` |
| 负 X、负 Y 角 | `second_edge` | `second_support_x` | `second_support_y` |

另传 `fillet` 指向共同特征。第二组必须完整，对角布局的七条引用必须互异。相邻布局见下节。宿主按身份匹配两条边，允许定义枚举次序变化。一次提交同时改变两处半径，无法单独调整其中一处。读取 `before` 和 `after` 的 `definition.edge_count` 应均为 2，几何应为 8 面、18 边、12 顶点，含 12 个相切采样。

`cb92cfc2` 公开 SDK 实测，在上述原生 R2 样件的同字节副本上登记圆角、改为 R0.2 并显式保存。独立进程只读重开，经原生接口复核七条原始引用、两处圆角、12 个相切采样及体积 11999.82831853 mm³。选择访问前后更新戳 155→157，修改标志均为假。保存件 SHA-256 保持 `6f9b18f71b461c8aa6e595a53a754b560241222741cb43fef225bd9be9b7f90d`。两阶段进程及任务均正常退出。CLI 和 MCP 仅验证参数转发。

### 从空白零件到重开改径

`cadc02ee` 在 SOLIDWORKS 33.5.0 x64 的三个独立进程中完成以下验证。

1. 公开 SDK 新建零件、绘制矩形、拉伸、枚举 12 条边，选定两条对角竖边，在单个特征中创建 R2 圆角，取得七条引用并显式保存。
2. 公开 SDK 打开基准件副本，重新登记特征，以原始七条引用和文件摘要改为 R0.17321，显式保存并关闭。基准件摘要未变。
3. 原生接口只读打开编辑件副本，七条引用均与对应对象匹配，复核体积 11999.87123158 mm³ 和相切关系。更新戳 155→157，修改标志始终为假。编辑件 SHA-256 保持 `d8ef6d1593998ca1e4bf266972e9a57403de359a7ee6c295bd49224ce0bf0d55`。

三阶段均正常退出。CLI 与 MCP 双边创建只测参数转发，未在实机写入。


## 相邻双边圆角（开发版）

沿用上面的创建和重开命令。以下三例选取的第一条竖边在 (20, 15) mm。用同一更新戳下的端点定位第二条边，按下表核对返回的七个字段。保持原始字段和值，勿自行拼接引用。

| 第二条竖边 XY (mm) | 共同支撑面 | 引用关系 |
| --- | --- | --- |
| (−20, 15) | Y 正面 | `support_y` 与 `second_support_y` 相同 |
| (20, −15) | X 正面 | `support_x` 与 `second_support_x` 相同 |
| (−20, −15) | 无 | 七项互异 |

共享引用只反映两条边是否共用同轴支撑面，不能单独确定角点。创建时要验证两个相邻面集合的双向原生身份。重开后访问圆角定义，再核对原边的端点、支撑面角色和对应关系。提交前后按同一布局验证完整边界、圆弧中点、邻接和相切关系。更换边集合和各边独立半径仍未开放。

`ef09b929` 在 SOLIDWORKS 2025 SP5 x64 上对两种相邻布局分别运行三个独立进程。公开 SDK 创建 R2 并显式保存，重新打开副本改为 R0.17321 再保存。第三个进程通过原生接口只读重开，逐一核对七个角色对应的六个对象。两件均为 8 面、18 边、12 顶点，12 次相切检查通过，体积为 11999.87123158 mm³，表面积为 3798.48739895 mm²。选择访问使更新戳从 155 变为 157，修改标记始终为假。两件的质量属性相同，仍需分别检查圆弧位置与共享面的身份。

| 共享面 | 编辑后只读重开前后不变的 SHA-256 |
| --- | --- |
| Y 正面 | `5ed7743c7128a15e9e232bac1bbad1a9797e11961acb7262313fad14d5eff778` |
| X 正面 | `e355be2ebcbc466aeb9af32c5acb33881264f7c4002b1f2643a437b2e34eea19` |

六个进程均正常退出。CLI、MCP 仅做参数转发测试。两面同时复用、跨轴复用、伪造共享面与错位布局均有离线拒绝测试。

## 双边选边顺序（开发版）

在上述长方体的四条竖边中选任意两条不同的边。第一条边对应 `edge`、`support_x`、`support_y`，另一条对应三个 `second_` 字段。保留返回值的分组，重开时无需指定角点。单边改径仍限正 X、正 Y 角。

宿主在访问圆角定义前通过两处圆柱面确定角点集合。访问期间分别解析原边和支撑面，核验两端坐标及共同支撑面的双向身份。定义中的边可以按不同次序枚举，原始引用对应的角点必须在提交前后保持一致。重建后重新检查每条圆弧、相切位置和完整边界。仅凭体积和面积无法区分这些布局。

`85d9c1b2` 在 SOLIDWORKS 2025 SP5 x64 上新增两组公开 SDK 验证，均从新建 R2 圆角保存件重开改为 R0.17321，再由独立进程只读核对。两件均有 8 面、18 边、12 顶点，12 个相切采样通过，体积 11999.87123158 mm³。六次任务均正常退出。全部 12 种选边顺序有离线验证，CLI 与 MCP 未做新布局的实机写入。

| 首边 → 次边 XY (mm) | 七个字段中的不同引用数 | 改径后只读重开前后不变的 SHA-256 |
| --- | --- | --- |
| (−20, −15) → (20, −15) | 6 | `9e9838ec34aa9051f1af51c6f64ec894b35813f94d91e9125ed662393dab10db` |
| (−20, 15) → (20, −15) | 7 | `4859642e3e27ec8584204d3b4efe3153961bc99a7c54f1f70fd3e5cb625bb6ce` |
