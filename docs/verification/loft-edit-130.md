# 现有放样切除原位编辑

开发候选已接入 `document edit-loft --plan`、SDK `client.document.edit_loft` 和 MCP `execute` 的 `document.edit-loft`。离线测试覆盖协议和模拟原生对象。[Windows SDK 双实体三组实测](#三组编辑与独立重开)与[单实体显式修复](#单实体显式修复对照)均通过，单实体自动选择仍失败，CLI 和 MCP 仅做了离线测试。没有从错误码 71 推断失效原因，也没有修改原来的 `document.verify-loft-scope`。

## 计划

先通过 `document.diagnose(parametric=True)` 确认当前配置、树末端、唯一切除特征名称和索引。指定当前有序截面和引导线，原生定义与预计顺序不一致时拒绝。默认单配置下，多实体必须在当前戳获取 `entity.reference-snapshot`，通过返回的面或边识别目标，提交完整令牌和这份快照内的下标。单实体省略这两项。使用显式文档 ID、租约和同一更新戳。

```python
plan = dict(configuration="默认", feature_name="切除-放样1", feature_index=23,
            intent="replace-profiles", expected_scope="explicit",
            profiles=["截面A", "截面B", "截面C"], guides=["左引导", "右引导"],
            replacement=["截面A", "新截面B", "截面C"])
reply = client.document.edit_loft(**plan, document_id=doc_id, lease_id=lease,
                                  expected_update_stamp=stamp)
```

CLI 使用 `swcli document edit-loft --document "$doc" --lease "$lease" --if-update-stamp "$stamp" --plan "$plan_json" --json`，其中 `plan_json` 为上面计划的 JSON。MCP 的参数字段与计划相同。修改后需要显式另发保存请求，切勿重放失败写入。

| intent | 行为 |
| --- | --- |
| `check` | 可在只读件核验显式单目标或单实体自动范围。会暂时访问选择并推进戳。 |
| `replace-profiles` | 对已有显式目标，按 `replacement` 原位替换截面列表，保持数量。 |
| `replace-guides` | 同一条件下等量替换引导线，或按原相对顺序增加、移除引导线引用。 |
| `repair-explicit` | 从关闭范围 `disabled`、显式空范围 `empty` 或单实体自动范围 `automatic` 设为调用者指定的唯一目标。 |
| `repair-auto` | 开发版保留请求字段。有效请求在宿主选择访问前返回 `LoftAutoSelectUnverified`，不写入，不自动转为显式目标。旧守护进程可能在提交后才报错。 |

默认单配置、无活动草图或选区，回退条位于树末端。按名称和索引指定一条 `BlendCut`，该切除之后可以存在已验证的圆周阵列。支持 2–8 个单闭合直线多边形或完整圆截面、1–8 条独立单段三维方程引导线。替代草图须位于切除之前且未被消费。每条引导线须在各截面平面有唯一的原生交点，与曲线求值、截面边界和顺序一致，允许端点超出截面。多实体沿用完整引用快照的数量和拓扑限制。暂不支持重排同一组来源、开放轮廓、混合弧段、一次修改多种属性、多个目标、从另一非空显式目标改绑或自动扩大范围。

### 增减引导线引用

`replace-guides` 的 `guides` 仍须传入完整的原生顺序，`replacement` 给出提交后期望的完整顺序。例如从四条引导线保留第一和第三条，可设置以下字段，继续使用原文档 ID、租约、当前更新戳和目标快照。

```python
plan.update(intent="replace-guides", expected_scope="explicit",
            guides=["引导甲", "引导乙", "引导丙", "引导丁"],
            replacement=["引导甲", "引导丙"])
```

增加时新列表须按原顺序包含所有原引导线，新增草图须在切除之前且尚未被消费。减少时新列表须为原列表的非空有序子序列。数量变化时不允许同时替换其他引导线，最多保留 8 条。移除仅解除该放样对草图的引用，重建后还会核对被移除的原草图存在、有效且身份未变。保留的每条引导线按名称匹配，写前和重建后逐截面复核交点，容差 0.000001 mm。若新旧定义产生相同体积，仍以新定义的有序原生身份和完整作用范围判定是否修改成功。

### 增减引导线的原生对照

SOLIDWORKS 2025 SP5，公开 SDK `457387fe`。在三截面、双实体、显式单目标切除的独立副本中，从四条引导线保留第 1、3 条。写前核对 12 个交点，重建及保存后在独立 CAD 进程只读重开，核对有序的两条引用、6 个交点和目标范围。四份原草图仍在，旁体不变。目标体积前后均约 2318.39449 mm³，仅看体积无法判断引用是否已更新。

- 写入归档 `vdedit23301` SHA-256 为 `fe68be5dd177a70ced790833e79100691e6df688b28f9d66a131dfe2337f2a05`。
- 重开归档 `vdedit23311` SHA-256 为 `bf63fbf0b2b22500f7687c0df288e67f907424425544bdf07707f1747f223ac0`。

再从上述两引导保存件的新副本按原序插回第 2、4 条，重新得到四条引导线。另一个 CAD 进程只读重开后确认全部 12 个交点、显式目标和未选实体。文件 SHA-256 保持 `dae98f36b1e906c521bc1eaacd6659a1b7d1cea6833ec7ea00dd8d6afb5e9cbc`。四个阶段均正常退出。这里实测的是原有草图的解除引用和重新引用，未覆盖配置切换。

- 恢复归档 `vdrestore23304` SHA-256 为 `7875e72d49232a85cdb92dbecaa99ce491fc15facb7a7a9aaf8e0e9f4494f6c6`。
- 重开归档 `vdrestore23314` SHA-256 为 `8a0db111788edc57569eabe350ee004b76b25a10be28412dd0a03a2bedd3b0c5`。

## 回执和失败处理

`loft_edit.before` 与 `after` 区分被动读值和选择访问期间读值。被动计数 −1 不等于空范围。提交后强制重建，再取全新的定义，逐项核对有序身份和作用范围。记录交点矩阵（外层按引导线，内层按截面，模型毫米）、体积、切除面数、未选实体拓扑与质量属性核对结果以及前后诊断。交点不保证切除面与引导线在全域重合，质量属性也不能证明所有局部曲面未漂移。

查看 `attempted`、`may_have_changed`、`completed`、`cleanup_errors` 及 `loft_edit` 的 `setter_attempted`、`commit_attempted`、`committed`。修改提交后读回失败仍保留已提交事实。已经调用 ModifyDefinition 后不假设仍持有选择访问；单独读取及提交前失败才释放已取得的访问。最终 `released` 指最近一次访问的显式释放。结果不明时保留当前文档并检查实际状态。没有自动保存、撤销或重试。

## 原生复核入口

每个模式独立新根、独立宿主，保留各轮原始事件。选用 SOLIDWORKS 2025 SP5 x64。三个阶段均要求空宿主。

1. `scripts/ci/direct_loftedit_130.py` 的 `run(mode, app, base, record)` 自建双实体、三个矩形截面和双引导线的放样切除。分别以 `profiles`、`guides`、`repair` 制备带备用截面、备用引导线和显式关闭作用范围的三个样件。最后一种只对照已关闭的范围，不声称复现空范围或错误 71。
2. 将该件 `seed.SLDPRT`、`seed.json` 复制到独立目录。调用 `scripts/ci/verify_loftedit_130.py` 的 `run("write", endpoint, base, record)`。公开 SDK 对新副本单次编辑，检查实际定义与目标、未选实体和体积，显式保存并核对关闭后摘要。
3. 将对应的 `edited.SLDPRT`、`edited.json` 复制到新目录，另开宿主运行 `run("read", endpoint, base, record)`。SDK 只读重开，多实体时取得新快照，重新核对定义、范围、体积与文件摘要。任何阶段首错停止，记录退出和清场情况。

接口参考 [Profiles](https://help.solidworks.com/2019/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ILoftFeatureData~Profiles.html)、[GuideCurves](https://help.solidworks.com/2019/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ILoftFeatureData~GuideCurves.html) 和 [FeatureScopeBodies](https://help.solidworks.com/2024/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.ILoftFeatureData~FeatureScopeBodies.html)。

### 单实体自动选择对照

第一阶段另选 `run("repair-auto", app, base, record)`，只制作一根 Ø10 × 30 mm 圆柱，保留三个矩形截面和两条引导线。制样时记录被动值和选择访问值。若自然得到 `empty`，保留并复核。若已有显式单目标或自动范围，只关闭 FeatureScope 一次并强制重建。保存前重新访问定义，核对来源、唯一实体及释放，要求起点为 `disabled` 或自然出现的 `empty`，且模型健康。实际分类写入 `seed.json` 的 `starting_scope`。不删除目标引用或破坏草图来制造故障。

当前用 `run("reject-auto", endpoint, base, record)` 读取上述母件副本，核对拒绝类型、零写入、文档状态、关闭回执与文件摘要。旧 `write` 模式不再接受自动修复计划。需要指定目标时请独立选择 `write-explicit`。

历史试验的后两阶段沿用上述 `write` 和 `read` 及同名输入。SDK 写入前检查单实体，计划中无多实体快照、目标下标或替代草图。仅设置 FeatureScope 与 AutoSelect，提交后强制重建。重取定义和独立重开均须在选择访问期间得到两个标志为真，计数允许 0 或 1，两轮访问的实际值必须相同。计数为 1 时还须匹配唯一实体。核对释放、诊断健康、六个交点、四个切除面的归属与体积。若无法验证唯一实体或自动选择被原生端改回显式单目标，停止且不保存编辑件。

[历史单实体对照](parametric-diagnostics.md#自动选择与几何冲突对照)曾在提交后回读为显式单目标，未得到持续存在的显式空范围。这里验证健康件上的范围切换，无法据此证明修复错误 71。

**首轮原生记录**。制样归档 `directauto1931` 的 SHA-256 为 `79c8ef71346a08ba1cec6afbd9d5c746dc0cc59eff11e87d71fd410f0be09f7b`。初始显式非自动范围访问时计数为 1。关闭范围后得到健康单实体件，SHA-256 为 `4bfed617d625801b00420410358936c2daaa7b83045f32cc3b6f58855b9d78c8`。写入归档 `eloftauto1932` 的 SHA-256 为 `32f6241af49f233101e2bcd35491811abbe3394a7bf34ec726e0976b102a5665`。两份归档均通过 CRC。SDK 写前 FeatureScope 和 AutoSelect 均为假，计数从被动 −1 到访问时 0。提交和强制重建各完成一次，核验旧实体时首错 `rebuilt incomplete solid binding direct=[-1], resolved=[-1]`。旧实现没有捕获单实体持久引用，第二个数组沿用了直接匹配结果。未进入新定义核验，未保存、未独立重开，磁盘副本与来源摘要相同。自有 CAD 强制退出 1，整轮失败。

**自动选择仍未通过**。`eloftauto1942` 使用同一来源的新副本，原始 ZIP SHA-256 为 `623c760e497f0d0f3d1693129b1dead58e31480e8b8744468f85772ce7a592dc`，CRC 通过。写前作用范围仍为关闭，选择访问时更新戳 226 → 227，计数 −1 → 0。设置 FeatureScope、AutoSelect 后各提交和强制重建一次。旧实体直接匹配为 `[-1]`，原持久引用解析后唯一匹配 `[0]`，四个切除面均在该实体上。重新取得定义，更新戳 253 → 254，FeatureScope=true、AutoSelect=false，计数从被动 −1 到访问后 1。该结果与请求的自动范围不符，首错 `unexpected accessed loft scope`。已释放第二次选择访问，文档修改标志为真，更新戳 255。持久引用只完成 `initial`、`rebuilt`，未进入释放后的身份核验，也未核实定义返回的作用实体身份。未保存、未重开，磁盘副本摘要不变。停止请求因文档仍打开被拒，受监督强制清理自有 CAD，CAD 与任务均退出 1。不得重试该次写入或按显式修复改判。

### 单实体显式修复对照

将 `directauto1931` 的原始 `seed.SLDPRT` 与原始 `seed.json`（SHA-256 为 `27450c26cfe6699c80b3f9f5a23e5002e4b208e98ee8823ca84e1f1a97bbf7d0`）复制到独立新目录。保留来源清单中的 `mode=repair-auto` 和 `starting_scope=disabled`，不使用前两轮的编辑副本。明确选用 `verify_loftedit_130.run("write-explicit", endpoint, base, record)`，计划为 `repair-explicit`，设置唯一实体为目标。要求 FeatureScope=true、AutoSelect=false、访问后计数 1，双向身份、六个交点、四个切除面、体积和健康状态均通过才显式保存。保存成功并关闭后，新清单另记 `writer_intent=repair-explicit`、配置和切除索引。

仅成功后将 `edited.SLDPRT` 和 `edited.json` 复制到新的独立宿主目录，调用 `run("read-explicit", endpoint, base, record)`。以 resolved、只读、非 view-only 打开，核对会话、文档 ID、路径、配置、切除索引、更新戳及未修改状态，执行一次 `check` 并复核显式目标和几何。关闭后再次核对文件与清单摘要。普通 `read` 和 `read-explicit` 拒绝混用两种写入意图。两个试验互不回退。

**独立审证**。SOLIDWORKS 33.5.0 上的 `eloftsole1972` 从 `directauto1931` 重新取得种子，模型和来源清单均逐字节相同。1932、1942 和 1972 共享制样来源，各自使用独立目录中的新编辑副本。1972 未打开或继续修改两份失败件。来源清单中的 `mode=repair-auto` 只标识制样模式。调用者在写入前明确指定 `write-explicit`，SDK 原始请求为 `intent=repair-explicit`、`expected_scope=disabled`，新清单记录 `writer_intent=repair-explicit`。自动选择两轮失败的结论不变。

| 阶段 | 更新戳（访问前 → 访问中） | FeatureScope | AutoSelect | 被动计数 | 访问后计数 |
| --- | --- | --- | --- | ---: | ---: |
| 1972 提交前 | 226 → 227 | false | false | −1 | 0 |
| 1972 强制重建后重新取定义 | 253 → 254 | true | false | −1 | 1 |
| 1973 独立只读重开 | 255 → 256 | true | false | −1 | 1 |

写入阶段的 CAD 进程 PID 3888 以 resolved 可写方式打开干净副本。默认配置中的“切除-放样1”索引为 27。同请求轨迹中三个属性各设置一次，ModifyDefinition 和 ForceRebuild3 各一次。提交残留的唯一选择为类型 22、标记 0，确认与该切除相同后取消，计数归零。唯一实体持久引用捕获一次、解析三次，`initial`、`rebuilt`、`released` 均完成。重建和释放后旧句柄直接匹配均为 `[-1]`，持久引用解析均匹配 `[0]`。新定义中的作用实体身份核验通过。释放后更新戳 255，显式保存成功，错误和警告均为零，保存后修改标志为假。

1973 使用 1972 保存件及清单的同字节副本，独立 CAD 进程 PID 8440 以 resolved、只读、非 view-only 打开模型。新会话重新取得文档 ID 和租约，按相同配置、特征索引及来源执行 `check`。一次选择访问和释放后更新戳 257，未设置、未提交、未保存，修改标志仍为假。写入前后及重开的三个矩形截面、两条引导线顺序、六个交点和体积 2318.3944901967043 mm³ 一致。写后和重开均有四个切除面归属唯一目标，诊断扫描 28 项、零问题、无需重建。两轮均关闭文档并确认空列表，停止成功，CAD、worker 和任务退出码均为 0，无强制清理。两份 ZIP 均通过 CRC，SDK 回执与计划核对通过，同请求的选择访问、提交及引用调用记录均成对完整。

| 原件 | SHA-256 |
| --- | --- |
| `eloftsole1972` | `eff11074b8df7a277023d59fa1f98374d64a6bb13fe1b6d4a3f434f8d7a8c472` |
| `eloftsole1973` | `a1e6d5ab85b6ad4b2ab78b0739f8d5a4d3a01e0d14bed499e0dedbe79fc9d0ab` |
| `edited.SLDPRT` | `903b5b28dd9d18bdb88ff251f29929af2463c4302be849a2e6a9a8e122940937` |
| `edited.json` | `684186886fdd6396b876d781e78002af18d53acaf378ed9f6bcd97f615d5c272` |

本次 SDK 实测仅覆盖健康单实体件从关闭范围改为显式指定唯一实体并持久化。未证明自动选择、失效空范围修复、错误 71 恢复、单实体截面或引导线替换、跨进程旧引用复用或 CLI/MCP 原生执行。交点及体积相同也无法证明全部局部曲面未漂移。

### 单实体写入的持久引用

无快照的 `repair-explicit`、`replace-profiles` 和 `replace-guides` 在首次选择访问前对唯一实体捕获请求内的持久引用，立即解析并双向核实身份。重建和释放后均重新解析同一引用，原生状态必须为 0，解析对象必须与当前唯一实体双向相同，全部切除面必须属于该实体。旧句柄可明确双向不等，未知和非对称仍拒绝。两次访问回退期间均须直接匹配各自访问前的实体，重建后实体也须与释放后的实体直接匹配。回执 `sole_reference_phases` 依次记录 `initial`、`rebuilt`、`released`，任何阶段失败都不以实体数量或体积代替身份。该引用不作为调用者参数或跨进程凭据。未绑定引用的路径在直接匹配失败时报告 `resolved=not-attempted`。已解析但对象未匹配时报告 `resolved=[-1]`。原生解析失败另记为 `persistent binding failed`。

## 原位替换后出现选择或活动草图

首轮矩形截面替换在 SDK 返回失败。原始回执显示进入选择访问前更新戳为 207，访问期间为 208，作用实体计数由被动 −1 读到 1。ModifyDefinition 已返回真，文档的修改标志为真，戳为 211。下一次空闲检查在强制重建之前拒绝，未保存。原件没有记录活动草图与选择数量的独立读值，也没有逐次 COM 轨迹。仅凭这份回执无法断定哪个对象被选中。进程强制退出 1，保留首错。

后续候选在写入路径通过 `loft_edit.selection_history` 记录选择访问前、访问后、属性设置后、提交后及重建后的选择数量和活动草图状态。初始必须为空。只在守护进程自有、隐藏且只有这一个文档的实例里处理一种提交残留。它必须是唯一未标记的实体特征（类型 22、标记 0），按全部选择和未标记选择分别读取时都与刚提交的切除特征双向同一。复核文档、路径、租约、更新戳、配置、活动草图、宿主和特征身份后，再读一遍选择，才调用一次 [ISelectionMgr.DeSelect2](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISelectionMgr~DeSelect2.html) 取消该项。保留原生返回值并验证空闲。共享或可见实例、其他对象、非零标记、多选及身份未知均不清理。不会自动退出草图、清空整个选择集或重复提交。第二轮和下述三组新副本均实测到这种残留。

## 重建后重新确认实体

第二份独立副本在真实 SDK 写入中通过选区检查。提交前选择为空，提交后唯一项类型 22、标记 0，双向身份与切除特征一致。DeSelect2 返回 1，选择计数归零，强制重建成功。第二次访问前更新戳 237，访问时为 238，显式范围计数 1。随后旧代码在将编辑前的实体直接映射到本次回退实体时拒绝。选择访问已释放，戳为 239，未保存，进程受监督强制退出 1。该次回执没有逐实体的直接身份矩阵，无法判断具体哪条对应关系失效。

后续候选与[引导放样创建](guided-loft.md)共用树末端实体核验。多实体在重建后、第二次选择访问释放后分别解析初始快照的每条实体持久引用。解析必须成功，并与当前完整实体集合形成双向一一映射。旧句柄若与所有当前对象明确双向不等，可按上述解析结果重新定位。有直接匹配时必须与解析一致。任何非对称、未知、重复、错误归属或未解析的引用都停止。未选实体逐面逐边重新解析，所有切除面均须归属指定目标。单实体使用上述请求内引用。以往未记录单实体持久引用阶段的显式修复和原位替换成功回执，只有两次直接匹配均成功才予以接受。

`loft_edit.target_identity` 记录 `rebuilt`、`released` 两次结果。每行的 `direct` 和 `order` 均按初始快照顺序列出当次原生枚举索引，`direct` 中 −1 仅表示旧句柄无直接命中。选择访问期间只与本次访问前刚确认的树末端句柄进行双向直接比较，写入 `before.rollback_order` 或 `after.rollback_order`，不按几何或枚举顺序推断身份。三组编辑均实际走过两阶段重绑。

## 三组编辑与独立重开

`519e35b8bcf47aee89a3b0cfe0e44477e7f59b39` 在 Windows SOLIDWORKS 2025 SP5（33.5.0）上通过三组公开 SDK 写入和三次独立只读重开。六份部署包内的 366 个产品 Python 文件分别与该提交逐字节一致。样件由独立原生脚本制作，SDK 在副本上编辑已有切除。本轮没有通过公开入口创建这些样件。

| 操作 | 实际编辑 | 目标体积变化（mm³） | 写入更新戳 | 重开检查更新戳 |
| --- | --- | ---: | --- | --- |
| `replace-profiles` | 中间矩形由草图4换成草图6，保留首末截面及两条引导线 | 2318.394490 → 2309.993769 | 207 → 239 | 239 → 241 |
| `replace-guides` | 第一条引导线由 3D草图1换成 3D草图3，保留第二条和三个矩形截面 | 2318.394490 → 2317.767306 | 209 → 241 | 241 → 243 |
| `repair-explicit` | 指定快照下标 1 的唯一目标，保留全部截面及引导线 | 2318.394490 → 2318.394490 | 232 → 263 | 263 → 265 |

三次写入的同请求轨迹各有一次 ModifyDefinition 和一次 ForceRebuild3。提交后的唯一选择均为类型 22、标记 0，与切除双向相同，DeSelect2 返回 1 后计数归零。重建后和第二次选择访问释放后，两个旧实体的直接匹配结果均为 `[-1,-1]`。两次持久引用解析在截面组都得到 `[0,1]`，引导线和范围组都得到 `[1,0]`。三组的四个切除面均属于指定实体，未选实体的三面、两边和质量属性检查通过。

写入均以 resolved 可写方式打开。显式保存返回成功、错误和警告均为零，保存后修改标志为假。每个重开进程都用同字节副本，以 resolved、read-only、非 view-only 模式实际打开，重新取得快照并执行一次 `check`。三组重开的来源顺序、六个交点及目标体积分别与写入回执相同，显式范围均唯一匹配。只读检查各访问和释放一次选择，未提交、未保存，修改标志为假。六轮均关闭自有文档、确认空列表，停止请求成功，CAD、worker 和任务退出码均为 0，无强制退出或清理错误。重开核验使用新快照，没有验证跨进程复用编辑前的旧引用，也没有测量整个切除面的偏差上界。

### 范围修复实测边界

范围组的输入由制样脚本主动关闭 FeatureScope，写入前诊断健康、零问题、无需重建。原生回执按下表记录，计数为 GetFeatureScopeBodiesCount 的原始值。

| 阶段 | FeatureScope | AutoSelect | 被动计数 | AccessSelections 后计数 |
| --- | --- | --- | ---: | ---: |
| 提交前 | false | false | −1 | 0 |
| 提交并强制重建后重取定义 | true | false | −1 | 1 |
| 新进程只读重开 | true | false | −1 | 1 |

该次写入依次设置 FeatureScope、AutoSelect、FeatureScopeBodies，验证了从关闭范围到显式指定一个实体。原本健康的切除仍然健康，目标体积未变。**没有复现失效的显式空范围或错误 71**。[历史案例](parametric-diagnostics.md#特征错误采集顺序)在修改前已是 FeatureScope=true、AutoSelect=false，访问前后计数为 −1 和 0，在单原生实体上改为自动选择后重建恢复，未重读提交后的计数。此次结果无法推断历史案例的修复后计数、失效原因或复现条件。`empty` 起点仍待原生实测。另见[单实体自动选择对照](#单实体自动选择对照)中提交后的拒绝结果。前述两次失败的原始结论保持不变。

### 原始证据索引

六个原始 ZIP 均通过 CRC 检查。每对写入和重开归档中的保存件逐字节相同。下表只列出归档标识和 SHA-256，模型与原始回执另存。

| 组别 | 归档标识或保存件 | SHA-256 |
| --- | --- | --- |
| 截面 | eloftprofiles1702 | `d743cd642ff21fc83253531e7f3effd2c8f7701a6b30f15b7044667572bfc088` |
| 截面 | eloftprofiles1703 | `389b965b3a59760262714576f2c769b601ce004bf69776d0ddbde19f2bcdeb3e` |
| 截面 | 保存件 | `741b68cc4fb2c9567da3d686f2c8011bb0035bab212e2b50c15379e8f2125acc` |
| 引导线 | eloftguides1702 | `6604ccf2bb5cf45069786dc92d791657678db43c0f95ce71e6d08e0deeb70c0a` |
| 引导线 | eloftguides1703 | `3a6e94c7e4c0edcfc8f12aef752cf0b5e5b57527f7e76f35c45b641f6e8887c5` |
| 引导线 | 保存件 | `2d70ddcfd74e3d39763db44ac530cf07be18978d247a232eb2ed3ae2b37f4c52` |
| 范围 | eloftrepair1702 | `48a721213051353656222b87d23916f4ed0d7b74eb90e4767b3f0e6afcbbdfb5` |
| 范围 | eloftrepair1703 | `79058f318e450a40024bc429de0954b1c60f44e54872993faf4ef12aaaebf865` |
| 范围 | 保存件 | `04c7a8e63349ad8682644d52070cb8b468dfa5be2820a5f7292471935408825b` |

## 提交时机与拒绝路径复核

在 33.5.0 上，单实体双截面单引导线的私有对照在设置后读取到自动选择开启、计数 0。`ModifyDefinition` 返回 true 后立即重取定义，尚未调用强制重建，自动选择已经关闭，计数 −1，戳 254。重建后仍为关闭、−1，戳 278。访问选择后才读到 1。没有保存，也未推断原生内部原因。归档 `autotiming2131` SHA-256 为 `c2d1578c41968822e02afbf8eed2b1352a3d78f107d8a6cc0c0f3bcb66c3701f`。

`d86d8045` 的 SDK 在三截面双引导线合成件副本上准确拒绝自动修复。设置、提交和可能改动均为 false，前后文档清单与文件摘要不变，工作进程及 CAD 正常退出。归档 `autoguard21402` SHA-256 为 `44d7b5a9a55b0e5c904a58b6f0543af9a10eeb185d639c33ac3f9f5d83d45fc0`。仓库的拒绝验收入口已用该轮 SDK 回执离线重放。

## 带下游圆周阵列的专项入口

以下为独立验证流程。前后两步是私有原生观察，只有中间一步使用公开 SDK。每步另起空宿主，交接文件时核对来源摘要，使用独立目录中的同字节副本 `cut.SLDPRT`。

1. `scripts/ci/probe_loft_pattern_234.py` 的 `run("seed", app, folder, record)` 校验[四引导双实体切除](guided-loft.md#四引导指定实体切除)保存件的 SHA-256。围绕目标外圆柱面建立 4 实例、360° 等间距几何体阵列，只选原放样切除作为种子。核对定义和几何后显式保存。
2. 在新副本上调用 `document.edit-loft`，将四条引导线减至第 1、3 条。按前文要求核对有序引用和显式作用范围、重建与对照体，再单独保存。
3. `run("read", app, folder, record)` 只读打开上一步保存件，检查阵列定义、唯一种子、外圆柱面轴、无跳过实例、健康状态和双实体几何，关闭后文件摘要须不变。两次私有调用成功时返回关闭后的文件摘要。调用方负责监督、来源绑定与异常清理。

中截面 Y = 15 mm，种子中心 X = 2.2 mm，矩形宽 1.4 mm、高 0.9 mm。每个实例四个壁面中点到实际面的距离均须小于 0.01 mm，全部 16 个命中面各不相同，槽中心距最近面大于 0.3 mm。另验目标体积、对照体积、表面积及质心。上述阈值仅用于本样件。这些离散读数无法证明整面等价，且此处的引导线增减可能保持原几何，不能由几何不变推断引用已经更新。私有只读阶段不重新访问切除放样定义。

在 Windows SOLIDWORKS 2025 SP5 上完成上述三阶段（`e7a054f6`）。公开 SDK 修改前后核对四个实例共 48 条槽边的端点和未选实体。切除放样保留第 1、3 条引导线，目标体积约 2204.99449 mm³。独立私有只读重开实测四实例、16 个槽壁、槽中心及对照体通过。保存件 SHA-256 为 `4cceec043f6a73e187ddc99716b3ef4a5cfa07e8e28062626a2d4d35989c2224`。

| 阶段 | 归档 SHA-256 |
|---|---|
| 私有制样 vdafter23400 | `5e76a1bef91a4970069838842b593e3aa642b90589e2a52c727556d13ed24e22` |
| SDK 编辑 vdafter23402 | `c397593c11b5d0fb942a2fc6b8577903c40227e9701d46b2f5b5fd09737d9319` |
| 私有重开 vdafter23412 | `958fd7d6f1b33cd65226bd39962714ab8abb42fad0f256e3f331d83cfdda20a5` |
| SDK 独立核验 vdconfirm23422 | `ce8e19653ebad3ab7c54f75ed01807e0d2be92fe9e438744166d3221bfa1473c` |

编辑归档的辅助摘要 `edit_proof.guides` 沿用了输入四条名称。另起独立进程，按原始 SDK 回执 `loft_edit.after.guides` 和保存件摘要，用 `intent=check` 只读确认有序引用确为第 1、3 条及六处交点，释放选择访问，未提交或保存，文件摘要不变。四阶段均正常退出。本次限单配置，未验证跨配置编辑。

## 双配置影响范围试验

`scripts/ci/probe_loft_config_235.py` 仅用于受监督的私有原生试验。未改变 `document.edit-loft` 的单配置保护。每阶段新建空隐藏宿主，只操作已核对摘要的独立副本 `cut.SLDPRT`。使用 `run(mode, app, folder, record)`，成功返回关闭后零件的 SHA-256。

1. `seed` 限定四引导双实体原始保存件，新增独立配置 `Loft235Peer`，核对两配置的四条引导线和唯一显式目标，恢复原配置、保存，输出 `config.json`。
2. `write` 接收上一步清单及零件副本。在第二配置和原配置复核四条引导线后，仅在原配置提交一次 `GuideCurves` 修改，保留第 1、3 条并强制重建。复查原配置，再切至第二配置强制重建并核对实际保留的引用，回到原配置复核。第二配置只接受原有四条或同序的第 1、3 条，记录实际范围后才保存，输出 `edited.json`。
3. `read` 按 `edited.json` 只读重开保存件，切换两配置，逐项比对有序引用及目标范围，回到原配置检查修改标志和文件摘要。临时选择访问和切换配置可能推进更新戳。

`retained` 为按原顺序从 0 开始的下标。两配置都记录访问前后范围、原生有序引用、保留及解除引用的四根草图曲线与三个截面的交点、切除面及对照体核验。上述流程不证明任意多配置零件的影响范围，也未验证配置专属尺寸、设计表或派生配置。

在 SOLIDWORKS 2025 SP5 上，`220b504c` 制作的双配置件两边各有四条引导线。首次只在原配置提交后，另一配置的计数为 2，但访问选择时两个实体均无法与回退前匹配，返回 `[-1, -1]`。已释放选择访问、切回原配置，不保存。CAD 正常退出，验证任务退出 1。

`ea3f1308` 在同一制样文件的新副本上，切换到第二配置后先执行 `ForceRebuild3(False)`。原配置仅提交一次，第二配置重建成功后实体顺序映射为 `[1, 0]`。两配置均指向第 1、3 条引导线，作用范围仍指向指定实体，恢复原配置后保存。这次对照不能证明第一次失败的唯一原因。只修改活动配置也可能影响其他配置，当时的公开写入仍限制为单配置。

| 阶段 | 归档 SHA-256 |
|---|---|
| 制样 vdconfig23502 | `7ffe7cf315f7ae671b3aaa0d84dba32860373b5f0a413954affe2f967801f278` |
| 首次拒绝 vdconfig23503 | `98548341d562f9c3a7174df602baca684884c9ace9bcd502376e83cc9b2d5b71` |
| 重建对照 vdconfig23505 | `0cd8ee781896d062604b65268e299e9cf0ccc1d8918d5857d69a335c31210945` |
| 独立重开 vdconfig23515 | `44ccec37fd95896825c991c9948c888b2b014bfba67dc188236a9d343fcea4dd` |

独立只读重开后两配置均保留第 1、3 条，显式目标核对及选择访问释放通过。文件 SHA-256 保持 `d943ce17276a791dd052c8494884da5f201e6a1b5ba21b3c2c6e4d7b215e66b3`，重建对照和独立重开均正常退出。

## 显式编辑两个配置

开发候选允许从已有放样切除中保持已有相对顺序增补或移除引导线，也可单独等量替换截面。以实际名称替换示例字段，CLI 的 `--plan`、SDK 及 MCP 的 `parameters` 接受相同计划。省略 `all_configurations` 仍要求单配置。

```python
plan = dict(configuration="默认", all_configurations=["默认", "对照"],
            feature_name="切除-放样1", feature_index=23,
            intent="replace-guides", expected_scope="explicit",
            profiles=["截面A", "截面B", "截面C"],
            guides=["导线A", "导线B", "导线C", "导线D"],
            replacement=["导线A", "导线C"])
```

必须列全两个独立配置，活动配置在前。仅限守护进程自有隐藏实例内唯一、已保存且干净的可写零件，无设计表、方程、活动选择和命令界面。每个配置各有两个原生实体，既有切除面须唯一归属，且定义须显式指定该实体。两个配置分别捕获完整拓扑，验证原生引用、交点、控制实体和作用范围。省略 `target_reference` 和 `target_body_index`，响应索引 0 指从既有切除面确定的目标，与实体枚举顺序无关。

先核对另一配置，回到原配置只提交一次，原配置及另一配置各强制重建一次，最后回到原配置复核。`loft_edit.configuration_checks` 的三项依次为 `peer-before`、`peer-after`、`primary-restored`，`rebuilt` 仅在第二项为真。更新戳只在同一配置内比较。切换配置前即标记可能变更，失败后先检查 `configuration_restored`、`committed`、`cleanup_errors` 并重新读取状态。无法确认上下文时不强制切回，不重试提交。操作不会保存。

### 双配置公开 SDK 编辑与独立重开

首次 SDK 试验 `ae5e40d4` 已提交一次修改，第二配置强制重建返回成功，但切除索引及身份联合检查拒绝。原回执不能区分是哪一项。已恢复原配置，未保存，监督器强制回收自有进程，任务退出 1。

修正后 `f8b48d3a` 在每个配置内分别采集切除、截面和引导线持久引用，重建后要求原生解析状态正常，并与当前特征双向核对身份。合成件新副本通过 SDK 单次编辑，两个配置均从四条引导线保留第 1、3 条。对照配置核验后戳 275，恢复原配置后戳 251，显式保存并关闭。独立私有原生脚本只读重开，核对两配置、作用范围及交点，保存件 SHA-256 保持 `9e365d9f9f6886e2f86fc2d53d8191a7a546680662bdc9a7bc0dd689b6b668c5`。两次任务均退出 0。CLI、MCP 仅离线验证。

| 归档 | SHA-256 |
|---|---|
| 首次失败 vdconfig23601 | `42ce1d27511e6f07e1abd99f7f5ad32739b0c2fc7a8d00f43bf0f7c5069472d6` |
| 编辑 vdconfig23602 | `eefc42dc38c3080ea6ec155a8ab016a4fc8af6987a82e6dce7692babc211f6ff` |
| 重开 vdconfig23612 | `47a2f26a6cad6164b8c78bce157996d4b9790a108846dfdd6c8b628c4e077ae8` |

### 双配置按序增补

例如在上一轮保存件的独立副本上，先重新读取活动配置、切除索引、有序来源和更新戳。将示例中的 `guides` 改为 `["导线A", "导线C"]`，将 `replacement` 改为 `["导线A", "导线B", "导线C", "导线D"]`。两个配置均要求新增的草图未被消费、先于切除，且与各截面存在按序的唯一交点。不能同时删除或交换原有来源。提交前分别绑定两侧完整引导线集合，重建后逐条解析持久引用并复查交点。第二配置若仍保留旧定义，则报告提交后的失败，不重复写入。CLI 和 MCP 已做离线契约测试。

开发版 `0b0ce2d8` 用上轮 23602 保存件的新副本实测。公开 SDK 在原配置提交一次，对照配置由两条恢复到四条，切回原配置也核实四条。显式保存后，另一进程的私有原生脚本只读重开，在两个配置中分别核验引导线、三个截面及其交点和目标作用范围。两轮退出 0，保存件摘要保持 `20bc8904493bc1e30bbf0b4490355115f244b8330174a0c0daa0c5fe3afdba18`。

- 编辑 vdconfig23701 SHA-256 `a28fcd9631894543be6d22eaa0bf163e68ed628b0bef3f24237a2a1dcde973bf`
- 重开 vdconfig23711 SHA-256 `9fef2052873727549e6fbdd291d783e7fa817ab07b25363077298426161736bf`

### 双配置等量替换截面

在双配置计划中指定 `intent="replace-profiles"`、`profiles=["截面A", "截面B", "截面C"]` 和 `replacement=["截面A", "备用截面", "截面C"]`。`guides` 填写原生顺序的完整引导线名称。只允许替换，保留的截面必须位于原位置，不能同时增减截面或修改引导线。

新增截面草图必须在两配置中都早于切除且未被消费。新旧截面可共面，因此每个配置分别校验两套截面和同一组引导线的有序交点。提交后重新解析两套草图的持久引用，核对保留截面的交点、两侧实际定义顺序和指定作用范围。原配置只提交一次，另一配置未同步时报告失败，不重试也不保存。CLI、SDK 和 MCP 已有离线回归，旧单配置实测仅作制样参考。

### 双配置等量替换截面

Windows SOLIDWORKS 2025 SP5，开发版 `d978c980`。对已打开的末端切除放样执行公开 SDK
`document.edit_loft`，选 `replace-profiles` 和显式作用实体。按活动配置、另一配置的次序
传入 `all_configurations`。完整截面序列从草图 3、4、5 换到 3、6、5，两条 3D 引导线保持原序。
替换保持截面数量，保留项不能换位。拒绝漏报配置、混入原截面重排或同时改作用范围。

写入及显式保存归档 `ec3340e1`。独立进程以私有原生脚本只读重开，逐配置复核截面、
引导线及实体几何，归档 `afa11548`。保存件 SHA-256 为
`1a6eff538af072dd1fea73c55c2854f24b1841a0a47850025860371ccebc81e2`。
