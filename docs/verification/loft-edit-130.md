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
