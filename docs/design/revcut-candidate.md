# R13 · 90° 旋转切除产品候选

## 当前结论

此公开候选仅允许在原生 x64 Windows 的 SOLIDWORKS 2025 SP5 上，从已保存且干净的活动零件创建一次固定的单实体旋转切除。公开入口复用内部提交 `bac4c0a5` 已实际保存、重开验证的单体分支。公开 SDK、CLI、MCP 实测进展由主交接页单独记录。当前实现不自动保存，不保证全局集合差和 Check3，无论单次操作结果如何都保留 `full_acceptance_eligible=false`。

- [请求和回执](../../src/swcli/revcut.py)约束参数、实体数、去料量、面积和有符号质心。
- [原生实现](../../src/swcli/hosts/windows_revcut.py)要求精确 21 项母体树、唯一活动配置、无草图编辑、空选择和空闲命令。最后一项须与当前文档注册的未吸收草图双向同一。
- [几何校验](../../src/swcli/hosts/windows_revcut_geometry.py)核对两端盖、圆柱面、轮廓和区域、30 条射线的每个进出交点、法向和 5 层共 150 个位置。
- [公开路径测试](../../tests/test_revcut_public.py)覆盖临写前失租、写后失租、写后注册失败、NULL 与清理失败并存的回执。

## 公开合同

操作 `feature.revolve-cut`，对应 CLI `feature revolve-cut`、SDK `client.feature.revolve_cut`，MCP 通用 `execute` 的 operation 同名；不改变既有 `feature.revolve` 或 `feature.set-revolve-angle` 的语义。

必填：准确 `document_id`、非负整数 `expected_update_stamp`、准确有效 `lease_id`，以及：

| 参数 | 唯一候选范围 |
| --- | --- |
| `sketch_id` | 已注册的该文档独立草图短句柄 |
| `expected_profile_mm` | `[2, -5, 12, 15]` |
| `axis_mm` | `[0, -5, 0, 15]`，保持有序 +Y |
| `angle_deg` | 90，不接受弧度输入、布尔、NaN/Inf、负角或其他角度 |

CLI 示例（句柄和戳须替换为本次会话真实值）：

```sh
swcli feature revolve-cut s-ab12cd --expected-profile-mm 2 -5 12 15 --axis-mm 0 -5 0 15 --angle-deg 90 --document d-ab12cd --if-update-stamp 12 --lease l-abcdefghjkmn --json
```

```python
response = client.feature.revolve_cut(
    sketch_id="s-ab12cd", expected_profile_mm=[2, -5, 12, 15],
    axis_mm=[0, -5, 0, 15], angle_deg=90,
    document_id="d-ab12cd", expected_update_stamp=12, lease_id="l-abcdefghjkmn",
)
```

验证须使用原母体 SHA256 `c787c84a469a62e1f56db9a2eea5e26792905c772c5fb066ea0048f3ad25bbcb` 的全新可写副本。产品用原生结构及身份作准入，不要求按路径或文件摘要识别用户模型。圆柱半径 15 mm，沿 Y 从 −10 到 20 mm，Front 矩形含两条构造对角线和一条有序轴。通过 `sketch.list` 取唯一 `absorbed=false` 的草图，按实际活动文档 ID、更新戳和租约替换示例值。预检和临写前均复核当前文档、已注册草图和有效租约。无临时激活。

按 mark 0 和 4、类型 9 和 24 逐项核对选择顺序、数量和双向身份。只调用一次 FeatureRevolve2，IsCut=true、Merge=true、UseFeatScope=false、UseAutoSelect=true。原生回读须为 RevCut、FeatureScope=true、AutoSelect=false，选择访问期间唯一作用实体与原体双向同一，轴类型 10，角度 π/2，方向和轴身份一致。释放选择访问后重建，查健康、单实体、末项特征身份、几何、更新戳和租约。每次可能写入均退役旧实体句柄。NULL 或原生异常不重试，写后拒绝也保留 mutation 及清理错误。

成功回执含 `feature.feature_id`、`removed_mm3`、`evidence` 及实际最终 `document.update_stamp`。验证时由调用方显式保存，核对保存后文档状态、退出码和文件摘要。独立只读重开可取唯一 RevCut 的首个 ProfileFeature 子项，按其构造轴调用 `observe_revcut_definition(..., single_target=body)`，再核物性和 `axial_observation(..., cut=True)`。选择访问会推进更新戳，须另核释放后 modified=false 和字节不变。

内部单体路径的原始写入 ZIP SHA256 为 `0a0a7db14db8925f1e4bbe7566ac7e15cb19baa082f000484036cfe40e05980b`，重开为 `b74a2cfc733acaba57c9f82591e1787eb66579c8c85d7e2003765aa4cbcdcff1`。本次离线复核树、母体表面、物性和两份原件中的全部射线数据通过。

## 历史私有试验

以下为公开开放之前的原始对照，包括双 false 参数和失败记录。仅供故障追溯，当前执行以上述公开合同为准。

冻结夹具：标准 Front 上上述偏轴闭合矩形、两条构造对角线和唯一 +Y 构造轴；已有一个半径 15 mm、轴向 y=-10 至 20 mm 的圆柱。目标是 +X 朝 -Z 的四分之一扇环内腔。预建草图不是公开任意草图创建能力。

候选要求 native Windows 33.5.0 与安装 TLB 常数一致；文档已激活、可写、非草图编辑、单配置、空选择、无原生 UI 命令、准确未吸收草图、内置 Front 身份、完整矩形拓扑、唯一有序构造轴、一个含隐藏枚举的 solid 且无其他体；写前再比较状态与目标体。母体质量属性是必要检查，不被宣称为任意 B-rep 的唯一形状证明。

只调用一次 `FeatureRevolve2`：solid=True、thin=False、IsCut=True、ReverseDir=False、单方向、角度 π/2、方向2为0、Merge=False、UseFeatScope=False、UseAutoSelect=False。准确 profile mark0 与轴 mark4 均回读身份。NULL/异常不重试、不改用凸台或拉伸切除、不自动回滚。

成功返回对象也必须读回真正 `RevCut`（不以名称包含 Cut 判断）、boss=False、thin=False、一方向、两个角度、ReverseDirection=False、FeatureScope=False、准确轴及有序端点。Merge 只记录 bool，不套用凸台 Merge=True。未知属性、作用域不符、方向2角缺失均阻塞。`AccessSelections` 的 release 失败与首错分别保留。重建、完整健康诊断、单体、实际体积/面积/质心继续核验。

解析必要值：母体体积 6750π mm³；去料 700π mm³；结果体积 6050π mm³、面积 1560π+400 mm²、质心约 (-0.603298076293245, 5, +0.603298076293245) mm。面积增加来自内腔壁，不能误报增料。同体积镜像方向被质心拒绝。

有限探针匹配时 `probe_passed=true`，但仍为 `ok=false`、`RevCutEvidenceIncomplete`。缺失项不会用 expected 填 actual 或以零代替未测值：

- 母体/结果全局差、去料对称差，不增加材料的集合证明；
- 原生 Check3 / IFaultEntity 故障解析；
- 5 个轴向截面及 150 个方向/轴向见证点；
- 公开三路原生创建，以及原生上下文和身份负控；
- Codex 对保存、独立只读重开、自然退出全部原件的复核。

## Windows 手动专项（仅供 Codex 调度）

前置：独占原生 Windows + SOLIDWORKS 2025 SP5，匹配产品完整 SHA 的干净检出；安装 pywin32/jsonschema。输入必须是经独立核对、预先冻结 SHA-256 的 SLDPRT 夹具。目录是全新路径，脚本不覆盖旧证据。

```powershell
python scripts/ci/verify-revcut-candidate.py --expected-head <完整产品SHA> --fixture <冻结夹具.SLDPRT> --fixture-sha256 <夹具SHA256> --output-dir <新证据目录> --swconst-tlb <swconst.tlb> --sldworks-tlb <sldworks.tlb> --executable <SLDWORKS.exe>
```

脚本在任何 host 存在时拒绝，不附加用户实例。复用现有安装 TLB 和 owned-process 识别，**不是继承旧凸台的切除校准资格**。writer 在私有输入副本调用一次候选，有限探针通过后才另存；writer CAD 自然退出 0 后，reader 在独立 Python/CAD 进程重新发现 RevCut/吸收草图/轴/支撑，核实际 resolved-readonly、定义、质量属性、健康和文件哈希。保留 CAD 实际退出码与 worker 退出码；超时不强杀、不重放、不继续 reader，交回 Codex 处理。报告使用一次性独立文件，避免替换在用报告。

- 退出 1：候选/生命周期/输入/读取受阻；保留首错，不自动重试。
- 退出 2：有限 writer/reader 探针完成，但完整原生验收仍缺证据。**这是预期的非绿门槛，不是原生全验收通过。**
- 不提供 exit 0 的完整验收路径。私有 worker 的 0 仅表示其有限阶段完成。

该脚本已实现但未在 Windows 运行，可能首先暴露 TLB 封送、FeatureScope 或只读回读行为差异。遇差异应保留原始记录并停止，不能按观测翻转方向或放宽容差。当前没有自动生成冻结母体夹具，也没有全局 B-rep 独立收集器，不应把缺口说成已完成。

## 便携验证与整合

```sh
PYTHONPATH=src:tests python -B -m unittest test_revcut test_revcut_harness -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -B scripts/dev/generate-sdk.py --check
python -IB scripts/ci/verify-sdk-types.py
```

主要实现与新增测试/脚本独立。公共文件只有 operation/result catalog、daemon handler、CLI 接线和由 catalog 生成的 SDK 两文件，以及少量文档链接。MCP 复用现有通用 execute，不新增私有通道。未修改工作流。菜单覆盖保持 14/160、13 个已支持创建操作；本候选不增加计数。

Codex 负责后续原生调度、复核、整合与唯一清理。本候选没有合 main、发布或清理。

## 工作站分阶段制样

2026-12-15 新增独立[受监督入口](../../scripts/ci/gate_support/revcut_workstation.py)，补齐前述手动脚本缺少的圆柱母体。脚本只依赖标准库及用于本次验证的安装包。由外层独占 x64 Windows 工作站，在交互桌面自建隐藏 CAD，留持操作系统进程句柄、验证身份、安装与版本、限定超时、采集实际退出码并负责清场。模块接收该进程的 STA 对象，不自启、不附着、不调用退出。每阶段使用独立进程和全新空目录，写入 `admission.json`、`native.jsonl` 与 `fixture-report.json`。脚本要求模板和两个类型库字节摘要匹配，并核对四项安装常量。

1. 只调用 `run(app, root)`。Top 上半径 15 mm 圆双向拉伸 20 和 10 mm。检查一实体三面、端盖位置和外法向、圆柱轴和半径、质量属性与健康。Front 上直接创建四线、两构造对角线和有序轴，不切换应用推理偏好。复核唯一未吸收草图及原句柄，保存并关闭 `stock.SLDPRT`。
2. 仅在制样成功、自然退出、完整文件哈希与身份经独立复核后，外层在新进程固定该文件和 SHA-256，调用 `run_probe(app, root, source=path, expected_sha256=digest)`。打开新目录内的等字节副本，复核写入模式、母体和草图，再调用已有私有单次探针。核对调用记录中至多一次 FeatureRevolve2，结果必须保留切除定义、实际有符号质心及去料量。仅有限检查全部匹配才另存 `candidate.SLDPRT`。失败时保留现场记录，不重试、不重复写入。
3. `success` 只表示该阶段完成，`native_acceptance=false`。仍需独立只读重开和上列缺失证据。公开操作仍返回 `RevCutNotCalibrated`。使用 `PYTHONPATH=src:tests python -B -m unittest test_revcut_workstation test_revcut test_revcut_harness` 复跑离线控制。

## 只读选择诊断

在 `6029a70d97a19dfe947ce1990e9c2b09f1033664` 两份原件中，制样 ZIP 摘要为 `ff4a2954d3b96d2ae47528be0f1913240a79a2e6b37180271a280cbcb616b6c4`，探针 ZIP 为 `c5761ee029bef6f868fbb019cc35eb881e37b89881dfc6cb042768fa4d365643`。两份原件 CRC 已复核。制样 CAD、worker、launcher 均退出 0。母体与探针输入副本均为 `c787c84a469a62e1f56db9a2eea5e26792905c772c5fb066ea0048f3ad25bbcb`。探针输入实际为 resolved、可写、clean，三面、端盖、半径、体积、矩形和有序轴均与制样一致。

探针 trace 481、483 分别记录草图与轴选择，484 记录唯一一次 FeatureRevolve2 正常返回。模型回执为 NULL，attempted 和 may_have_changed 为 true，creation_returned 为 false，未另存。CAD 自然退出 0，worker、launcher 退出 1。精确 wheel 的调用表达式与装机 IFeatureManager 的 DISPID 198、20 参数类型逐项核对，无静态错位。按调用路径，mark 0、4 的单向对象核对已过。trace 没有捕捉实际 COM 参数封送、按选择序号的类型或反向身份，不能据此指定 NULL 根因或更改方向、作用域、合并标志。

可在独立宿主用 `run_selection(app, root, source=path)` 对上述制样件的全新只读副本执行选择诊断。仅临时选择相同草图和轴，采集按顺序与按 mark 的类型、数量、双向身份及选择前中后状态，最后恢复空选择，核对源与副本字节。此入口不调用创建、重建或保存。只读模式的诊断结果不能推断可写切除成功。

## 只读轮廓对照

选择诊断原件 SHA-256 为 `10e25807f20157906e87ccf187151520e33d45f2818470ace51178405e349b98`。两项选择 mark 为 0 和 4，各一个，按序及按 mark 均双向匹配，选择前中后戳均为 142。装机 [swSelectType_e](https://help.solidworks.com/2025/English/api/swconst/SOLIDWORKS.Interop.swconst~SOLIDWORKS.Interop.swconst.swSelectType_e.html) 中 24 为 swSelEXTSKETCHSEGS，10 为 swSelSKETCHSEGS。前者为这次选择列表的实值。后者来自历史旋转凸台定义 GetAxisType 的检查。两者不能直接等同，也不能据此次诊断推断切除接受或拒绝该轴。

按既有 [FeatureRevolve2 合同记录](revolve-feature.md)，当前标记已在文档列出的范围内。没有证据支持更换 mark、方向、Merge 或特征范围。原 `observe_rectangle_profile` 核了坐标闭环，并未在冻结样件中实读 [GetSketchContours 和 IsClosed](polygon-sketch.md)。与早期旋转凸台的复合矩形生成路径不同，该母体由四条独立直线生成，原生轮廓和区域能否识别仍需单独观测。

把[只读入口](../../scripts/ci/gate_support/revcut_topology.py)与同目录 `revcut_workstation.py` 一起封装，保持两份脚本的 Git 原始字节。在独占持柄宿主调用 `run(app, root, source=path)`，传入原制样件。仅以只读方式打开等字节副本，不重选、不调用建模、重建或保存。实读闭合轮廓、四个非构造段一一归属、单一区域及外环四条直边端点。原始值写入 `fixture-report.json`，失败仍保留首次异常及关闭结果。即使通过也只排除已检查的轮廓异常，不能证明切除有效。

## 自动选体对照

轮廓复核 ZIP 摘要为 `e73d3052374bcf4f106b206919ff0fed1795a5007ce01b83982f450355ead336`。只读实测一个闭合四线轮廓、一个区域、一个外环，未混入构造轴或对角线，戳 142、clean。Front 上每一点转过角度 θ 后坐标为 (r cos θ, y, −r sin θ)，r ∈ [2, 12] mm、y ∈ [−5, 15] mm。母体半径 15 mm、y ∈ [−10, 20] mm，径向和轴向分别至少留 3 和 5 mm。两种旋向都完整落在实体内部，理论四分之一环去料量均为 700π mm³。方向仍按预先冻结的质心符号核验。

[既有凸台原件摘要](../evidence/revolve-offset-public-vm-2026-12-01.json)覆盖相同平面、轴和截面，120°、无已有实体、IsCut=false、Merge=true。它不检验从已有体中去料时的选体行为。[FeatureRevolve2](https://help.solidworks.com/2024/english/api/sldworksapi/solidworks.interop.sldworks~solidworks.interop.sldworks.ifeaturemanager~featurerevolve2.html) 的第 20 参数控制自动选择受影响的实体，备注只对 UseFeatScope=true 且 UseAutoSelect=false 要求 mark 1。[旧 FeatureRevolveCut](https://help.solidworks.com/2024/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IFeatureManager~FeatureRevolveCut.html) 则注明禁用自动选体时须提供目标体。旧接口不能直接推导新接口的结果。[同版本贯穿切除对照](through-all-cut.md)也记录了在 UseFeatScope=false 下自动选体影响范围回读，限于该操作。以上依据只支持检验选体行为这一假设，无法证明原 NULL 由它导致。

[独立入口](../../scripts/ci/gate_support/revcut_autoselect.py) 与原 `revcut_workstation.py` 同目录封装，在单独持柄监督的全新进程执行一次 `run(app, root, source=path)`，仅用原冻结母体的独立可写副本。验证单体、旧戳、mark 0/4、选择类别 9/24 与双向身份。20 参只将 UseAutoSelect 改为 true，不加入 mark 1、保持第 19 参数 false。意图、原生返回和最终记录分别在 `intent.json`、`return.json`、`fixture-report.json`。NULL、抛错或任何检查异常都停止，不试第二组参数。原切除定义与几何断言保持，FeatureScope=true 仍拒绝。不保存，交外层监督回收本次独占宿主；任何结果都不算公开验收。

## 单实体作用范围与轴向采样实测

在 Windows x64、SOLIDWORKS 2025 SP5 的独立副本中，私有脚本按 Merge=true、UseFeatScope=false、UseAutoSelect=true 组合得到 RevCut。与原候选的差异仅用于研究，公开操作仍拒绝。工作站的定义回读 FeatureScope=true、AutoSelect=false，选择访问中计数与数组长度均为 1。唯一实体与原目标双向同一，轴和原构造线双向同一，轴端点与方向一致。严格的 FeatureScope=false 校验仍失败。

在提交 58dcf7e3 上，附加观察没有再次重建或修改特征。母体和切除后实体分别测得 60 和 66 个射线交点。每条射线沿 +Y，从 y = −20 mm 出发，半径取 1、7、13.5 mm，角度从 +X 朝 −Z 依次取 10、45、80、100、135、170、210、260、280、350 度。各射线均核验交点的进入与离开标记、位置和法向。

| Y 高度 (mm) | −7 | −2 | 5 | 12 | 17 |
|---|---:|---:|---:|---:|---:|
| 母体内的采样点数 | 30 | 30 | 30 | 30 | 30 |
| 结果体内的采样点数 | 30 | 27 | 27 | 27 | 30 |

每个中间高度处的三个去料点均位于半径 7 mm 处，角度分别为 10、45、80 度。实测去料量 2199.11485751285 mm³。有限点无法覆盖采样间的微小缺陷。完整截面和集合差、故障实体、保存重开、公开入口仍未验证。

原件 SHA-256 为 `ddda650a09eeeb7d18bc4638d3d786663a9cab7a30e2bc9cd4d64a694d479e49`。模型未保存，源与副本 SHA 未变。CAD 正常退出 0，worker 和外层退出 1。保留原定义拒绝。
