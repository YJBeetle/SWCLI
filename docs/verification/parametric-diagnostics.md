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

仅处理处于特征树末尾、没有活动编辑或选择的单实体零件，目标为未压缩的 BlendCut，具有两个平行圆截面和一条连接两截面的三维方程引导线。允许只读打开。成功时，loft_scope 中 explicit 为 true、auto_select 为 false、body_count 为 1。原生作用实体与访问前和回退时的实体均须双向匹配。profiles 按原生定义顺序返回，guide 标识引导线。释放选择访问后再次核对特征、实体、配置、修改标志与参数快照。

普通诊断不进入选择访问。此命令会临时回退，attempted 和 may_have_changed 均为 true。检查 released、identity_verified 及 stamp_before / stamp_after，后续使用 document.update_stamp 并重新获取实体引用。发生清理错误时先重新读取文档状态。命令不改定义、不重建、不保存，也不自动扩大作用范围。单独检查 diagnostics 判断模型健康，不能仅看操作是否成功或 needs_rebuild 是否为零。

SOLIDWORKS 2025 SP5 原生验证复用同一组带 20 个切除面的合成件。

- publicscope01 通过 SDK 和 daemon 打开只读副本。索引 27 与名称不符，在访问前拒绝，更新戳保持 249。索引 26 核验成功，截面为草图4、草图5，引导线为 3D草图1，更新戳 249 → 251。
- brokenscope01 由独立程序将母体半径从 5 mm 缩至 1.5 mm，通过宿主操作入口核验。作用实体仍正确，更新戳 285 → 288。放样与阵列各报错误 1，健康状态为 false，needs_rebuild 为 0。独立程序恢复半径并复核 20 个切除面，未保存。

两轮文件摘要不变，CAD 与任务均自然退出 0。CLI、MCP 仅验证本地路由，未复现错误 71 或持久空作用范围。未验证自动修复。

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
