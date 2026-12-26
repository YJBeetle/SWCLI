# 双配置零件的方程、3D 曲线与回退范围

基于 e560f4a5 的开发分支增加可选的只读诊断。已安装的 v0.3.2 不包含该参数。使用前确认 daemon 公布的 document.diagnose 请求支持 parametric。

- CLI 运行 `swcli document diagnose --parametric --json`。
- SDK 调用 `client.document.diagnose(parametric=True)`。
- MCP 通过 execute 调用 `document.diagnose`，参数为 `{"parametric":true}`。处理敏感表达式时只将结果提供给获准读取模型内容的客户端。

默认诊断不额外枚举方程或曲线。开启后仅检查零件当前配置，沿用 max_features 的顶层特征扫描上限。scope 为 truncated 时后续特征未知，rolled_back 表示观察到回退，tree_end 表示顶层枚举到末尾且未观察到回退。first_rolled_back_index 从 0 开始。healthy 仅反映已扫描特征的错误与警告，不能证明所有配置或下游几何均已刷新。

方程保留原文、求值、全局变量标志和原生配置选项数值。未解析注释、单位和完整配置名单。未压缩且未回退的顶层 3D 草图报告可读的方程样条，记录 XYZ、参数区间、角度模式、旋转和偏移、端点锁定、曲线实际端点和长度。长度与坐标以米表示。开发版另返回 domain_quartiles_m，按原生曲线参数域的四分点采样，不能假定等弧长或与表达式参数 t 等价。端点通过底层曲线自身定义域求值。segment_id 仅在对应草图内解释，两条不同草图中的线段实测均为 [1, 2]。这些局部编号不可直接作为写入凭据。

## 2026-12-20 原生观察

在 Windows x64、SOLIDWORKS 2025 SP5 上复用已有尺寸编辑样件的副本，添加第二配置 P0B、全局变量 span 和两个独立的 3D 草图。测试直接调用候选 Windows 诊断函数。写入和移动回退条由私有 COM 脚本执行。只检查 P0B，未覆盖另一配置的几何、真实放样和阵列或三种客户端的原生传输。

| 阶段 | 更新戳 | 观察 |
|---|---|---|
| 初始 | 171 | 两条曲线的终点 X 均为 12 mm |
| 回退至第二草图前 | 172 | 位置 21 回退、未压缩，仅第一条曲线可见，重建标志为 0 |
| 恢复末尾 | 173 | 顶层特征和曲线与初始一致 |
| span 改为 16，普通重建 | 174 | 返回成功，重建标志为 0，两个终点 X 均仍为 12 mm |
| ForceRebuild3(False) | 191 | 两个终点 X 均为 16 mm |
| 原位修改第二条曲线并强制重建 | 210 | Z 表达式从 3*t 改为 5*t，终点 Z 分别为 3 和 5 mm |

首次制样脚本调用不存在的 GetReadOnlyState，在修改前失败。改用 IsOpenedReadOnly 后在新副本完成制样。正式观察的写入任务退出 0，保存错误和警告均为 0。新进程以只读方式打开相同字节副本。原表达式 `"span" = 16` 重开后为 `"span"= 16`，原脚本逐字比较失败，读取任务退出 1。两个 CAD 进程均自然退出 0，保存件和读取副本关闭后 SHA-256 同为 `68ebceb3682dc488ce2b99abd541be0e1cba2d782cc89390fea56deb040ab748`。

用 `PYTHONPATH=src python scripts/ci/check_parametric_diagnostics.py <证据目录>` 复核私有 edit01.zip.evidence 和 read01.zip.evidence。脚本固定两份原件摘要和本例的两种拼写，其余参数化快照逐项一致。产品不改写原文。后续批量写入需重新读取表达式、校验配置与预期旧值，处理失败和恢复，不依赖本例空白差异推断任意表达式等价。

## 放样失败与恢复对照

`document.diagnose` 的普通文本输出分别显示特征扫描状态、已扫描数量、问题数和 `needs_rebuild`。扫描截断时标记 incomplete。诊断调用成功只表示已取得结果，`needs_rebuild=0` 也不能代替检查 `diagnostics.healthy`、`truncated` 和 `issues`。

装配的文本摘要会提示未检查干涉。即使 `healthy=true`、`truncated=false` 且 `needs_rebuild=0`，组件仍可能相交。用 `assembly scan-preflight` 查询装配状态和源件面数，再按[扫描条件](assembly-motion.md)决定能否执行 `assembly scan-solids`。预检本身不计算交叠。

CLI JSON、SDK 和 MCP 的 `diagnostics.issues[]` 保留原始 code 和 severity。新增的可选 code_name 按 SOLIDWORKS 2025 SP5 装机 swFeatureError_e 标注 1（swFeatureErrorUnknown）和 71（swFeatureErrorCutNotIntersectModel）。其他代码保留数字，不猜测名称。旧结果可不含名称。错误码不能单独证明作用范围丢失。

复用单实体、两个圆截面、单引导线、20 实例阵列的合成件。三个独立副本均未保存。通过 `check_parametric_guides.py` 回放以下归档。

- emptyloft01 在选择访问期间把临时定义的作用实体数清为 0。ModifyDefinition 返回 false，强制重建成功，重新访问定义仍为 1，未能制造持久的空范围。
- missloft01 将母体两截面半径从 5 mm 缩至 1.5 mm，使母体与切除分离。强制重建返回 false，放样切除和圆周阵列均报 1，作用实体数仍为 1。
- restoreloft01 重现上述几何冲突。显式调用 IFeature.GetErrorCode2 核对两个原值均为 1，警告标志均为 false，needs_rebuild 为 0。FeatureScope=true、AutoSelect=false，作用范围内唯一实体与回退时实体双向 IsSame 均为 1。恢复两个原半径并强制重建后，特征快照与最初一致，诊断健康，20 个切除面重新通过位置及反例采样。

三次 CAD 与任务均自然退出 0，原件与副本 SHA 不变。尺寸修改及定义访问由独立验证程序经 COM 执行，产品只负责诊断。未复现原齿轮的错误 71，未验证或开启自动改变作用范围。

## 显式放样作用范围核验

先用 `document diagnose --parametric` 确认当前配置、顶层特征名和从零开始的索引。取得文档租约后，用同一文档的最新更新戳请求核验。以下名称与索引仅对应合成样件。

```sh
swcli document verify-loft-scope --document "$doc" --lease "$lease" --if-update-stamp "$stamp" --plan '{"configuration":"默认","feature_name":"切除-放样1","feature_index":26}' --json
```

SDK 使用 `client.document.verify_loft_scope`。MCP 通过 `execute` 请求 `document.verify-loft-scope`。两者均须传入上述三个计划字段，以及 document_id、lease_id 和 expected_update_stamp。

上述三个计划字段仅适用于单实体零件。多实体零件还需指定[拓扑快照中的单一目标体](#多实体零件中的单一目标体)。两种用法均要求处于特征树末尾，没有活动编辑或选择。目标为未压缩的 BlendCut，具有 2 至 8 个与上视基准面平行的单圆截面和一条三维方程引导线。允许只读打开。成功时，`loft_scope` 中 `explicit` 为 true、`auto_select` 为 false、`body_count` 为 1。原生作用实体与访问前和回退时的指定实体均须双向匹配。`profiles` 按原生定义顺序返回，`guide` 标识引导线。释放选择访问后再次核对特征、实体、配置、修改标志与参数快照。

两截面保持原有返回格式，核对引导线的两端分别落在两个截面圆上。三个及以上截面还要求单段、非闭合、非周期的引导线，截面沿模型 Y 轴依次排列。对包括首尾在内的每个截面，用 [CreatePlanarSurface2](https://help.solidworks.com/2026/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IModeler~CreatePlanarSurface2.html) 构造临时平面，调用 [IntersectCurve2](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISurface~IntersectCurve2.html) 求有界曲线的交点。首尾平面还要分别在曲线原生参数区间的两端相交，避免漏掉折回同一平面的情况。缺失、多解、曲线回算不符或交点偏离截面圆周时，在选择访问前拒绝。进入选择访问后再核对截面身份和顺序，允许整个顺序与引导线方向相反。

三截面及以上的成功回执另含 `loft_scope.guide_intersections`。每行用 `profile` 对应一个原生截面，给出模型坐标系下的 `point_mm`、`center_mm`、`radius_mm` 和曲线原生参数 `parameter`。调用方不能将该参数直接当作方程变量 t 或弧长比例。此核验不会修改放样定义、修复作用范围或保存文档。

普通诊断不进入选择访问。此命令会临时回退，attempted 和 may_have_changed 均为 true。检查 released、identity_verified 及 stamp_before / stamp_after，后续使用 document.update_stamp 并重新获取实体引用。发生清理错误时先重新读取文档状态。命令不改定义、不重建、不保存，也不自动扩大作用范围。单独检查 diagnostics 判断模型健康，不能仅看操作是否成功或 needs_rebuild 是否为零。

开发版在 `loft_scope.diagnostics_before` 和 `needs_rebuild_before` 中保留首次参数扫描的错误、警告及待重建状态。访问前读取 `passive_explicit`、`passive_auto_select` 和 `passive_body_count`。再获取定义并进入选择访问，读取 `explicit`、`auto_select`、`body_count` 和 `stamp_during`。计数 −1 表示此阶段无法确认数量，0 表示该次读到零。要结合显式范围和自动选择标志判断，不能据此认定引用丢失。字段缺失表示该次观察没有完成。选择访问成功后只释放一次，失败时保留原始错误和独立的 `cleanup_errors`。仅在恢复核对通过后提供顶层 `diagnostics` 和 `parametric`，它们与首次观察分开记录。历史回执可能缺少新增字段。

SOLIDWORKS 2025 SP5 原生验证复用同一组带 20 个切除面的合成件。

- publicscope01 通过 SDK 和 daemon 打开只读副本。索引 27 与名称不符，在访问前拒绝，更新戳保持 249。索引 26 核验成功，截面为草图4、草图5，引导线为 3D草图1，更新戳 249 → 251。
- brokenscope01 由独立程序将母体半径从 5 mm 缩至 1.5 mm，通过宿主操作入口核验。作用实体仍正确，更新戳 285 → 288。放样与阵列各报错误 1，健康状态为 false，needs_rebuild 为 0。独立程序恢复半径并复核 20 个切除面，未保存。

两轮文件摘要不变，CAD 与任务均自然退出 0。CLI、MCP 仅验证本地路由，未复现错误 71 或持久空作用范围。未验证自动修复。

### 多实体零件中的单一目标体

开发版沿用 `document.verify-loft-scope`。先在同一文档上请求 `entity.reference-snapshot`，检查返回的 `bodies`，按快照内面和边的观察值确定目标。将完整 `reference` 和该实体在这份快照中的从零开始的下标一起传入。下标只属于该快照，禁止套用其他枚举的顺序。SDK 调用示例如下。

```python
def verify_target(client, doc_id, stamp, lease_id, configuration, cut, snapshot, body_index):
    return client.document.verify_loft_scope(
        document_id=doc_id, expected_update_stamp=stamp, lease_id=lease_id,
        configuration=configuration, feature_name=cut["name"], feature_index=cut["index"],
        target_reference=snapshot["reference"], target_body_index=body_index,
    )

snapshot = client.entity.reference_snapshot(
    document_id=doc_id, expected_update_stamp=stamp,
).require_result()
```

CLI 将同名的 `target_reference` 和 `target_body_index` 加入 `--plan` 的 JSON 对象，MCP 放在 `execute.parameters` 中。快照包含文档路径及原生引用，避免写入公共日志。没有两项参数的旧调用仍在多实体选择访问前拒绝。

- 限已保存路径、单配置、2 至 4 个实体、无片体，总面数和总边数分别不超过 64。沿用上面的截面和引导线限制。只能核验一个显式选定的目标，不支持扩大范围、自动选择或改写定义。
- 访问前核对快照路径、配置、捕获戳和当前请求。全部实体、面和边的引用须原生解析成功，双向身份与当前枚举逐项唯一对应。回退期间重新枚举实体，确认实体集合与访问前一一匹配，作用对象仅对应指定实体。若另一个实体在切除之后才生成，回退时数量不同也会拒绝。
- 释放后使用新戳重新核对原快照的完整对应关系、树末端实体顺序映射、特征、租约和文档状态。返回 `solid_count`、`target_body_index` 与 `target_reference_sha256`。摘要仅用于将回执绑定至请求中的原快照，身份依据为原生解析和双向 `IsSame`。旧单体成功回执不能用于多体请求。
- 即使因选错目标而拒绝，访问也可能推进更新戳。下一次核验需使用新戳和重新采集的快照。`entity.reference-compare` 仍可单独对照旧快照与新戳。核验不保证几何无漂移，也不推断故障原因。

专用[SDK 验证脚本](../../scripts/ci/verify_loft_target_sdk.py)需要独占、无文档的 daemon。自建两个沿 X 分离的实体，在切除前都已存在，仅一项健康的放样切除。用两体的近似包围盒和快照边数据交叉确定左右位置，圆边另核底层圆的 X 跨度。该方法只为合成件分配角色，不测精确极值。以下例子要求两体分别包含 X=0 mm 和 X=30 mm，且完全分居 X=15 mm 两侧。

```sh
python scripts/ci/verify_loft_target_sdk.py --endpoint "$endpoint" \
  --source "$source" --sha256 "$sha256" --target-x-mm 0 --other-x-mm 30 "$fresh_copy"
```

脚本使用新副本只读打开，先指定错误实体并核实拒绝、释放和状态，再确认旧快照配新戳在 SDK 本地拒绝。重新取快照核验正确实体，最后与原始快照比对、关闭并复查两文件摘要。意外失败时保留首错，交给独立监督程序收尾。

Windows x64 SOLIDWORKS 2025 SP5 实测 `0bcdb72b`。两个圆柱的 X 轴心坐标为 0 和 30 mm。私有制样在两体已存在时创建一项双截面、单引导线的放样切除。半径 5 mm 的目标实体由 3 面变为 4 面，半径 2 mm 的另一实体仍为 3 面，前后体积相同。首轮在制样前用近似质心判断轴心，偏差约 0.000004 mm 导致断言失败，CAD 正常退出，任务退出 1。改用圆柱解析参数后在新副本完成制样，保存件 SHA-256 为 `0c95942310873e7508c9d80576aeb15091d8510aa5100e3a523d64e3f3d3fa7b`。

独立公开 SDK 中，先指定另一实体，收到 `loft scope body differs`，戳从 181 经 182 到 183。旧快照与新戳组合在客户端被拒绝。重新采集快照，指定实际目标后通过，戳从 183 经 184 到 185。两次被动读数为 −1，访问后均为 1，作用范围为显式选择，自动选择关闭，选择访问均已释放。只有正确目标同时通过回退和树末端的双向原生身份核验。文件摘要未变，制样和独立读回的 CAD 与任务均退出 0。本例只验证现有定义，不修改作用范围。

### 三截面与双实体实测

在原生 Windows x64、SOLIDWORKS 2025 SP5 用[独立制样脚本](../../scripts/ci/make_loft_three_sections.py)建立两个分离的实体。只有一个实体参与圆截面放样切除。三个截面的 Y 分别为 0、15、30 mm，半径均为 0.7 mm。保存后用另一个进程只读打开副本，复核几何、作用实体和释放后的状态。

产品 `458117e7` 的三个公开入口均认回三个截面及唯一引导线，交点依次为 (2.7, 0, 0)、(2.9, 15, 0)、(2.7, 30, 0) mm。另用临时平面检验非中点情况，在 Y = 11 mm 处原生参数为 0.3666667，X = 2.885778 mm。这次额外观察未增加放样截面。四至八截面的原生流程尚未实测。

| 入口 | 错选对照实体时的更新戳 | 正确实体的更新戳 |
| --- | --- | --- |
| [SDK](../../scripts/ci/verify_loft_three_sections_sdk.py) | 178 → 179 → 180 | 180 → 181 → 182 |
| CLI 子进程 | 178 → 179 → 180 | 184 → 185 → 186 |
| MCP 标准流 | 182 → 183 → 184 | 180 → 181 → 182 |

各列分别列出访问前、访问中、释放后的更新戳。SDK 另核验旧快照在发送前被拒绝。CLI 和 MCP 共用第二份独立副本，交替使用同一个会话，每次重新从完整快照识别两个实体。访问前的作用范围计数为 −1，访问中为 1。两组均核对全部面、边的映射及几何，未重建或保存，源件及副本 SHA-256 保持为 `849c645d876ed1e74b5fc6a7d4910de2856d00796fa1717e94ed4e78bf61f259`。

SDK 原始记录 SHA-256 为 `aa227911230e796ffabe73d70a0ae1319e0d29dc5a6ac6547c51fe64d8202d5b`，跨客户端记录为 `76b2b8601e014b90d1a296036c3ba220620de6ae6aba4fc3983e4af86a4d7c6a`。两组 CAD、工作进程和任务均正常退出。CLI 对错误目标的退出码为 1。

后续 `b4d04712` 将唯一交点检查从中间平面扩展到首尾平面。在同一保存件的独立副本上，CLI 和 MCP 标准流均通过正确目标与错误目标对照，检查后源件与副本摘要不变，进程正常退出。首尾两个原生交点的参数实测为 0 和 1。首末平面多解或参数不在端点的拒绝由离线测试覆盖。

### 自动选择与几何冲突对照

在三个独立 SOLIDWORKS 2025 SP5 进程中，使用同一单实体零件的全新副本。以下定义修改由独立 COM 验证程序执行，公开命令只核验。每次修改前，作用实体与当前实体及原始实体双向匹配。三组均未保存，文件摘要不变，CAD 和任务均正常退出。

| 场景 | 临时定义中的实体数 | 提交和强制重建 | 重新读取定义 | 模型结果 |
|---|---|---|---|---|
| autoloft01 健康件开启自动选择 | 0 | 均成功 | 显式、非自动、1 个实体 | 20 个切除面正确 |
| brokenauto01 母体缩小后开启自动选择 | 0 | 均失败 | 显式、非自动、1 个实体 | 放样和阵列仍报 1，恢复母体半径后 20 个切除面正确 |
| unscoped01 健康件关闭 FeatureScope | 0 | 均成功 | 非显式、非自动、0 个实体 | 20 个切除面正确，显式身份核验拒绝 |

仅凭零计数无法判断作用实体丢失。第三组的核验返回 ok=false、identity_verified=false、released=true，更新戳 280 → 282，恢复后的 diagnostics.healthy=true。定义核验失败时仍保留原始错误。只有释放成功、租约有效、文档与实体身份及参数快照复核一致时，才附上恢复后的诊断。恢复未确认时不得把缺少诊断解释为健康。

以上均未得到 FeatureScope=true、AutoSelect=false 且已提交的作用实体数为 0 的样件。不能据此开启自动修复，也不能推断错误 71 的根因。使用 scripts/ci/check_parametric_guides.py 可对归档复核上述差异。

### 上游实体替换对照

在 SOLIDWORKS 2025 SP5 的合成件副本中回退到切除截面之前。独立 COM 程序复制母体，插入 DeleteBody 并确认实体数降至 0，再用复制体插入 BaseBody。替换前后的面数、体积和近似包围盒读数相同。恢复到特征树末尾后强制重建，调用宿主的 document.verify-loft-scope。

- swapbody01 在选择母体时因空 COM 参数转换失败，未进入删除，回退条已恢复。任务退出 1，CAD 正常退出 0。
- swapselect01 使用选择数据对象并双向确认选中实体。替换后重建成功，20 个切除面抽样通过，作用实体数为 1，严格身份核验拒绝。
- swapcompare01 复现上述结果。独立再次访问定义，作用实体与回退时实体、导入时实体双向 IsSame 均为 1，与树末端实体双向均为 0。回退时实体与树末端实体双向也为 0。两轮替换任务和 CAD 均正常退出 0，三轮均未保存且源与副本摘要不变。

loft_scope.matches_rollback_body 比较作用实体和访问定义期间的唯一实体。matches_tree_end_body 比较作用实体和访问前树末端的唯一实体。本例分别为 true 和 false，核验返回 ok=false、identity_verified=false、released=true，更新戳 283 → 285，恢复后 diagnostics.healthy=true。没有完成双向比较时相应字段可缺省，不能按 false 处理。早期回执也可能缺少这两个字段。

该结果只说明不同阶段的实体身份比较存在差异。未复现错误 71 或显式空范围，不能据此认定引用已丢失或需要改写定义。

另用 swapsave01 在新副本中完成同一替换，强制重建并核对 20 个切除面，保存错误和警告均为 0。swapread01 用独立 CAD 只读重开同字节副本，参数快照与保存前一致，20 面再次通过。作用实体数为 1，两项比较仍依次为 true、false，命令如期拒绝，更新戳 283 → 285，修改标志保持 false，文件摘要未变。两阶段 CAD 和任务均正常退出 0。这证明新会话能复现同一种差异，未验证跨会话持久引用解析。

### 持久引用与回退阶段

使用 swapsave01 保存件的同字节副本，分别在三个独立 SOLIDWORKS 2025 SP5 进程中只读打开。phasecapture01 在树末端采集最终实体和放样特征引用，在访问定义期间采集唯一母体和作用实体引用。phaseread01 直接重放原四条引用，共 12 次 GetObjectByPersistReference3，原生状态均为 0，返回对象均非空。

| 解析时机 | 三条实体引用的解析对象 | 放样特征引用 |
|---|---|---|
| 访问前 | 均与最终实体双向匹配 | 与原放样双向匹配 |
| 访问中 | 均与回退母体和作用实体双向匹配，与访问前最终实体双向不匹配 | 与原放样双向匹配 |
| 释放后 | 均与恢复后的最终实体双向匹配 | 与原放样双向匹配 |

上述四条引用由独立验证程序跨进程传递。字节比较只用于确认传输，身份由原生解析状态和双向 IsSame 验证。实测同一引用可随特征树位置解析到不同对象。不能据此判断任意替换、拆分或合并后仍可安全写入。

phaseproduct01 通过宿主操作入口验证新增诊断。仅当作用实体与回退母体匹配、与原树末端实体不匹配时，document.verify-loft-scope 才尝试采集作用实体引用，在访问期间立即解析核对，释放并复核文档、租约及直接身份后再解析。loft_scope.scope_reference_status 的值如下。

- matches_tree_end 表示释放后解析对象与恢复后的唯一实体双向匹配，本例实测此值。
- different_tree_end 表示释放后解析对象与恢复后的实体双向不匹配。
- capture_failed 表示采集或即时核对未通过，resolution_failed 表示释放后的解析或比较未通过。
- 字段缺省表示没有相应观察结论。直接身份匹配的正常路径不额外采集引用。

产品不输出原始引用。matches_tree_end 不覆盖直接比较的失败，仍返回 ok=false、identity_verified=false。三轮均核对了 20 个切除面，文件摘要未变，CAD 和任务正常退出 0。未复现错误 71，未执行自动修复。

### 特征错误采集顺序

参数化诊断在每个特征上先读取 GetErrorCode2 和警告标志，再读取该特征的可选详情。单测模拟两次读取结果不同，确认每次扫描只取一次错误码，保留当次结果。此顺序调整已做便携回归，未另做原生复测。

历史建模反馈中，同一更新戳下曾分别读到错误 71 和 1。未证明由特定属性读取引起。作用实体数在访问定义前为 −1，访问后为 0，开启自动选择提交后重建成功，但未重新访问定义核对计数。不能推断已恢复为 1。

另外两次独立 COM 合成件对照使用偏移 30 mm 的第二实体。wrongscope01 将作用对象暂设为不相交的第二实体，提交返回 false，重建后仍指向原实体且健康，无需重新指定。lostbody01 删除相交母体后只剩偏移实体，放样与阵列均报 1，作用实体数为 1。两次均未保存，源与副本摘要不变，CAD 和任务正常退出。两组对照均未复现 71，保留为已知边界，不开放自动修复。

## 三截面双引导线原生试验

在 `046c44bb` 的[制样脚本](../../scripts/ci/make_loft_three_sections.py)中显式传入 `dual_guides=True`。默认仍创建单引导线样件。Windows x64、SOLIDWORKS 33.5.0 独立实例各完成一次创建保存和只读重开。这里的切除和定义核验直接调用原生接口，当时的公开核验仅支持单引导线。

三个平行圆截面在 Y=0、15、30 mm，半径 0.7 mm。两条独立三维方程引导线在相对两侧穿过圆周。实测交点如下，Z 均为 0 mm。

| Y（mm） | 第一条 X（mm） | 第二条 X（mm） |
| ---: | ---: | ---: |
| 0 | 2.7 | 1.3 |
| 15 | 2.9 | 1.5 |
| 30 | 2.7 | 1.3 |

两条线各取三个域内采样点，包括两段截面之间的点。写入和重开时六点投影至切除面，原生最近点距离均返回 0。有限采样无法证明整张曲面与理论曲面完全一致。

- 目标体从 2356.194490 降至 2310.030938 mm³。另一实体保持 188.495559 mm³、3 面、2 边。重开后两体的质量属性和面边数符合写入记录。
- 定义返回三个截面、两条引导线，按原生数组逐项核验对象顺序及身份。显式作用范围只含一个实体。在选择访问的回退状态和树末状态，范围对象对目标体双向 IsSame 均为 1，对另一体均为 0。
- 重开时更新戳 181，释放选择访问后为 183，修改标志始终为假。对后续操作应刷新更新戳和几何引用。原件和副本的 SHA-256 均为 `14900c51e7d667be100b54298272aa7c4d5f96522db1ff0f9609f6b195d36a80`，两次执行均正常退出。

创建记录 SHA-256 为 `41a21ac431fed3568856f5c5376c80d31bf7d173f547bd684022d81bf2cd494f`，重开记录为 `05891c74119edb8d47aeae5a9fe6118f26b732109dea0048a3b92a18f45f2c9c`。

### 双引导线 SDK 核验（开发版）

`document.verify-loft-scope` 沿用原请求。单线沿用 `guide` 和可选的 `guide_intersections`，双线从 `loft_scope.guides` 按原生顺序读每条线的 `name` 和 `intersections`，每条线分别核对全部截面。

`8d836cd2` 在上述三截面双实体保存件的只读副本上经公开 SDK 验证。错误目标被拒绝，重新获取快照后正确目标通过，两条线各返回三个交点，最终更新戳 185，文件摘要未变。此操作会访问并释放选择，后续应刷新引用。未修改放样定义，未验证多线创建或范围修复。

### 四截面双引导线的范围与几何偏差

`f64a25e2` 在 SOLIDWORKS 2025 SP5 x64 上增加 Y=9 mm 截面，与 Y=0、15、30 mm 三个截面一起测试两条方程引导线。原生 `InsertCutBlend` 返回切除，强制重建成功。严格制样在比较切除面与引导线时失败，未保存。后续独立样件用最近点和沿 X 轴的射线复核，取样位置如下。

| Y (mm) | 正侧引导点到最近切除面 (µm) | 两侧孔壁沿 X 偏移 (µm) |
| --- | ---: | ---: |
| 7.5 | 1.7972 | +1.7974 |
| 9 | 2.2587 | +2.2588 |
| 15 | 3.0412 | +3.0412 |
| 22.5 | 1.4304 | +1.4306 |

四条射线各有四个交点，孔宽均为 1.4 mm。两种测量都能观察到偏移。上述离散值不代表整个曲面的偏差上界。原制样脚本保留 0.00001 mm 阈值，超差时附上距离列表。即使引导线与草图截面相交，也不能推断最终切除面精确经过交点。

独立的作用范围试验用私有制样程序另建副本，要求射线验证每处孔宽和两侧材料分布，两侧偏移及最近点距离均小于 4 µm。这个条件仅用于准备范围试验样件，不改变严格几何判定。首轮射线驱动两次读取结果后报错，单次读取并对同一数组记录和核验后，新件保存成功。文件 SHA-256 为 `043453f93860a9209bd886182ab57896060bcc859876cb3229b381708f9e9d1f`。

新进程用公开 SDK 只读重开同字节副本。分别绑定两个实体的新快照，错误目标被拒绝，正确目标在选择访问与树末端均唯一匹配。两条引导线、四个截面的顺序和八处交点与制样记录一致，访问已释放，文件摘要未变。该结果仅覆盖范围核验，未测试公开创建或修复。

`f3066f6b` 在该文件的新副本上复核。多实体时，作用实体必须在树末端与临时回退状态各唯一命中，且两者经原生身份映射相符。仅当它确实指向另一个实体时才报告 `loft scope body differs`。未命中、重复命中、跨阶段不一致分别拒绝，不能用来证明错误目标负控通过。公开 SDK 在错误目标和正确目标释放后各自立即复核原快照、面和边的几何。两次均通过，原文件与副本摘要保持不变。身份歧义与中间漂移的负控使用模拟对象。

## 显式零计数的诊断

`document.verify-loft-scope` 会分别保留访问选择前的 `passive_body_count` 和访问期间的 `body_count`。被动读数 −1 表示未知。两次均为显式范围、关闭自动选择，且前者为 −1 或 0、后者为 0 时，命令仍返回失败，`identity_verified=false`。

若回退态全部实体与树末端实体双向一一对应，截面和引导线可按原生定义排序，且释放选择访问后文档、拓扑和参数状态均通过复查，拒绝回执还会带上 `loft_scope.empty_scope_rollback_order` 以及 `profiles` 和引导线信息。SDK 和 MCP 查看原响应的 `result.loft_scope`，CLI 的 `--json` 查看顶层 `loft_scope`。

例如 `[1, 0]` 表示原快照第 0 号实体在临时回退期间排第 1 号，第 1 号排第 0 号。单实体时只可能为 `[0]`。回退索引只用于解释这次观察，不能复用作实体 ID，也不能证明请求的目标属于放样作用范围。字段缺失时不要推断实体顺序。访问会改变更新戳，后续请求应重新取得状态与引用。

`4c9fc4cd` 的零计数回执、错位或重复身份、释放失败和恢复失败使用模拟宿主验证。CLI、SDK、MCP 均有离线回执测试。尚未用原生空范围件验证，未开放修改作用范围、自动选择或保存，也不能据此确定错误 71 的成因。

同一提交在 SOLIDWORKS 2025 SP5 x64 上通过公开 SDK 只读重开原四截面、双引导线、双实体样件。原生作用实体计数为 1。先指定快照索引 0，得到 `loft scope body differs`，更新戳 185→187。重新取得快照并指定索引 1，核验通过，更新戳 187→189。两次均释放选择访问，原件和副本 SHA-256 保持 `043453f93860a9209bd886182ab57896060bcc859876cb3229b381708f9e9d1f`，进程与任务正常退出。此项只覆盖已有非空路径。
