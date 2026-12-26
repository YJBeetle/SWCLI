# 现有放样切除原位编辑

开发候选已接入 `document edit-loft --plan`、SDK `client.document.edit_loft` 和 MCP `execute` 的 `document.edit-loft`。离线测试覆盖协议和模拟原生对象。Windows 实测待办。没有从错误码 71 推断失效原因，也没有修改原来的 `document.verify-loft-scope`。

## 计划

先通过 `document.diagnose(parametric=True)` 确认当前配置、树末端、唯一切除特征名称和索引。指定当前有序截面和引导线，原生定义与预计顺序不一致时拒绝。多实体必须在当前戳获取 `entity.reference-snapshot`，通过返回的面或边识别目标，提交完整令牌和这份快照内的下标。单实体省略这两项。使用显式文档 ID、租约和同一更新戳。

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
| `replace-guides` | 同一条件下替换引导线列表。 |
| `repair-explicit` | 从关闭范围 `disabled`、显式空范围 `empty` 或单实体自动范围 `automatic` 设为调用者指定的唯一目标。 |
| `repair-auto` | 只允许原生实体恰好一个，且当前范围非自动。 |

单配置、无活动草图或选区，树末端只接受一条由名称和索引指定的 `BlendCut`。支持 2–8 个单闭合直线多边形或完整圆截面、1–8 条独立单段三维方程引导线。替代草图须位于切除之前且未被消费。每条引导线须在各截面平面有唯一的原生交点，与曲线求值、截面边界和顺序一致，允许端点超出截面。多实体沿用完整引用快照的数量和拓扑限制。暂不支持重排同一组来源、开放轮廓、混合弧段、一次修改多种属性、多个目标、从另一非空显式目标改绑或自动扩大范围。

## 回执和失败处理

`loft_edit.before` 与 `after` 区分被动读值和选择访问期间读值。被动计数 −1 不等于空范围。提交后强制重建，再取全新的定义，逐项核对有序身份和作用范围。记录交点矩阵（外层按引导线，内层按截面，模型毫米）、体积、切除面数、未选实体拓扑与质量属性核对结果以及前后诊断。交点不保证切除面与引导线在全域重合，质量属性也不能证明所有局部曲面未漂移。

查看 `attempted`、`may_have_changed`、`completed`、`cleanup_errors` 及 `loft_edit` 的 `setter_attempted`、`commit_attempted`、`committed`。修改提交后读回失败仍保留已提交事实。已经调用 ModifyDefinition 后不假设仍持有选择访问；单独读取及提交前失败才释放已取得的访问。最终 `released` 指最近一次访问的显式释放。结果不明时保留当前文档并检查实际状态。没有自动保存、撤销或重试。

## 原生复核入口

每个模式独立新根、独立宿主，保留各轮原始事件。选用 SOLIDWORKS 2025 SP5 x64。三个阶段均要求空宿主。

1. `scripts/ci/direct_loftedit_130.py` 的 `run(mode, app, base, record)` 自建双实体、三个矩形截面和双引导线的放样切除。分别以 `profiles`、`guides`、`repair` 制备带备用截面、备用引导线和显式关闭作用范围的三个样件。最后一种只对照已关闭的范围，不声称复现空范围或错误 71。
2. 将该件 `seed.SLDPRT`、`seed.json` 复制到独立目录。调用 `scripts/ci/verify_loftedit_130.py` 的 `run("write", endpoint, base, record)`。公开 SDK 对新副本单次编辑，检查实际定义与目标、未选实体和体积，显式保存并核对关闭后摘要。
3. 将对应的 `edited.SLDPRT`、`edited.json` 复制到新目录，另开宿主运行 `run("read", endpoint, base, record)`。SDK 只读重开，取得新快照，重新核对定义、范围、体积与文件摘要。任何阶段首错停止，记录退出和清场情况。

接口参考 [Profiles](https://help.solidworks.com/2019/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ILoftFeatureData~Profiles.html)、[GuideCurves](https://help.solidworks.com/2019/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ILoftFeatureData~GuideCurves.html) 和 [FeatureScopeBodies](https://help.solidworks.com/2024/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.ILoftFeatureData~FeatureScopeBodies.html)。

## 原位替换后出现选择或活动草图

首轮矩形截面替换在 SDK 返回失败。原始回执显示进入选择访问前更新戳为 207，访问期间为 208，作用实体计数由被动 −1 读到 1。ModifyDefinition 已返回真，文档的修改标志为真，戳为 211。下一次空闲检查在强制重建之前拒绝，未保存。原件没有记录活动草图与选择数量的独立读值，也没有逐次 COM 轨迹。仅凭这份回执无法断定哪个对象被选中。进程强制退出 1，保留首错。

后续候选在写入路径通过 `loft_edit.selection_history` 记录选择访问前、访问后、属性设置后、提交后及重建后的选择数量和活动草图状态。初始必须为空。只在守护进程自有、隐藏且只有这一个文档的实例里处理一种提交残留。它必须是唯一未标记的实体特征（类型 22、标记 0），按全部选择和未标记选择分别读取时都与刚提交的切除特征双向同一。复核文档、路径、租约、更新戳、配置、活动草图、宿主和特征身份后，再读一遍选择，才调用一次 [ISelectionMgr.DeSelect2](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISelectionMgr~DeSelect2.html) 取消该项。保留原生返回值并验证空闲。共享或可见实例、其他对象、非零标记、多选及身份未知均不清理。不会自动退出草图、清空整个选择集或重复提交。该分支尚待新副本实测。

## 重建后重新确认实体

第二份独立副本在真实 SDK 写入中通过选区检查。提交前选择为空，提交后唯一项类型 22、标记 0，双向身份与切除特征一致。DeSelect2 返回 1，选择计数归零，强制重建成功。第二次访问前更新戳 237，访问时为 238，显式范围计数 1。随后旧代码在将编辑前的实体直接映射到本次回退实体时拒绝。选择访问已释放，戳为 239，未保存，进程受监督强制退出 1。该次回执没有逐实体的直接身份矩阵，无法判断具体哪条对应关系失效。

后续候选与[引导放样创建](guided-loft.md)共用树末端实体核验。多实体在重建后、第二次选择访问释放后分别解析初始快照的每条实体持久引用。解析必须成功，并与当前完整实体集合形成双向一一映射。旧句柄若与所有当前对象明确双向不等，可按上述解析结果重新定位。有直接匹配时必须与解析一致。任何非对称、未知、重复、错误归属或未解析的引用都停止。未选实体逐面逐边重新解析，所有切除面均须归属指定目标。单实体无快照时仍须直接匹配。

`loft_edit.target_identity` 记录 `rebuilt`、`released` 两次结果。每行的 `direct` 和 `order` 均按初始快照顺序列出当次原生枚举索引，`direct` 中 −1 仅表示旧句柄无直接命中。选择访问期间只与本次访问前刚确认的树末端句柄进行双向直接比较，写入 `before.rollback_order` 或 `after.rollback_order`，不按几何或枚举顺序推断身份。两阶段重绑仍待新的独立原生验证。
