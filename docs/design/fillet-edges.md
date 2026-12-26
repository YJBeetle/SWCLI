# 多边等半径圆角

开发中的公开操作为 `feature.fillet-edges`，CLI 使用 `feature fillet-edges`，SDK 使用 `client.feature.fillet_edges`，MCP 使用 `execute`。三种模式都必须显式指定当前活动零件的文档 ID、更新戳和租约。原 `feature.fillet` 和 `feature.set-fillet-radius` 的合同保持不变。

| 模式 | 必要参数 | 可选参数 |
| --- | --- | --- |
| create | `add_entity_ids`、`radius_mm`、`tangent_propagation` | 无 |
| inspect | `feature_id` | `expected` 可核验已有定义和全部持久引用 |
| edit | `feature_id`、`expected` | 至少一项改变，可增边、删边、改半径或切换传播 |

在已有模型中先用 `feature list --fillets` 定位特征，调用 inspect 取回 `after`。这会临时进入选择访问并改变更新戳。以返回的文档戳重新列边，生成需要增加的边 ID。移除边时使用定义里原边的持久引用，不能用已经被圆角消耗的旧短 ID。首次创建或编辑后的 `after` 也可作为下次的 `expected`。以下示例中的 ctx 已包含文档 ID、租约和预期更新戳。

```python
snapshot = client.feature.fillet_edges(mode="inspect", feature_id=fillet_id, **ctx).require_result()
ctx["expected_update_stamp"] = snapshot["document"]["update_stamp"]
edges = client.entity.list(kind="edge", document_id=ctx["document_id"],
                           expected_update_stamp=ctx["expected_update_stamp"]).require_result()
# 由调用方从新枚举中明确选择 add_id，并从原定义中指定 remove_ref。
changed = client.feature.fillet_edges(
    mode="edit", feature_id=fillet_id, expected=snapshot["after"],
    add_entity_ids=[add_id], remove_references=[remove_ref],
    tangent_propagation=True, radius_mm=0.65, **ctx,
).require_result()
```

CLI 的 `--add-edge` 和 `--remove-reference` 可重复，`--expected` 接收完整的 after JSON。创建时须明确选择 `--tangent-propagation` 或 `--no-tangent-propagation`。运行后用新戳重新枚举，确认结果后另行保存。

## 准入与证据

- 面向 Windows SOLIDWORKS 33.5.0 单配置、单实体零件，初始选择为空。写操作要求可写。拒绝多半径、非圆截面、非对称、部分边、面、环或特征选择等定义。半径须为大于 0.000002 mm、数值可分辨的有限值。最终必须有 1 至 64 条不同的显式边。创建和加边仍受完整实体边枚举上限 64 约束。无固定长方体尺寸或竖边要求。
- 用当前登记边核对原生身份、所属实体、相邻面及持久引用。回退时新增边须能在该阶段唯一解析。对原特征和所有原边逐个解析并双向比较，拒绝漏项、歧义和重复。原生定义的边数组可重排。返回顺序为保留原边再按请求追加新边。传播参数表示 SOLIDWORKS 的切线传播开关，显式输入边列表不枚举隐式传播链。
- 对已核对的定义只提交一次，提交后重建、检查特征、重新访问定义，核对全部输入边、半径、传播值及单实体体积。保留选择访问、设置、提交、释放结果和失败信息。若提交状态未知，不重复提交或猜测释放归属，调用方应先检查现场。未自动保存或回滚。
- 早期单边及双边证据见[限定圆角编辑](fillet-radius-edit.md)。本次操作尚待 Windows 实测。`scripts/ci/verify_fillet_130.py` 的 `run("write", endpoint, base, record)` 在隔离空宿主上创建 36×26×12 mm 零件，在三条水平边创建 R1.15，移除一条、加入另一条，开启传播并改 R0.65。保存后把 `fillet-130.SLDPRT` 与 `fillet-130.json` 一并复制到新目录，换独立空宿主执行 `run("read", endpoint, base, record)`。校验摘要、定义、三个圆柱的位置及体积。该样件检查传播开关，实际沿相切链扩展及其他拓扑仍需另测。

### 独立传播链对照

同一脚本的 `tangent-write` 在另一新件的四条平行边上创建等半径圆角，接着仅选择正 X 端面的一条直边创建 R0.65 圆角并开启传播。要求一个显式种子、沿相切链四处目标圆柱的位置及方向均正确，并按圆角矩形内缩截面积分核对体积。将 `fillet-tangent-130.SLDPRT` 与 `fillet-tangent-130.json` 复制到新目录，换独立宿主运行 `tangent-read`。名称仅用于筛选待验特征，仍须核验原持久引用和全部原生身份。该对照尚未实跑，若原生返回展开后的边数组，将保留定义不符的首错。

### 提交后选区

首次 Windows SDK 试跑在三条水平边上成功创建 R1.15 并核对几何。增删边与改径请求的 `ModifyDefinition` 返回成功，更新戳 148 → 153，但重建前的空选区检查拒绝，未保存。旧回执没有选区类型和对象，不能据此推断提交后定义或传播是否正确。

新候选在确认初始选区为空且提交明确成功后，仅允许额外出现一个无标记的实体特征。两轮都须按全选区和标记 0 取回同一圆角并双向核实身份，期间重查持久引用、租约和文档状态。仅对该项调用一次 `DeSelect2`，复核空选区后再重建。未知项和额外选择保留，失败不重试。可在验收宿主启用 `SWCLI_TRACE_NATIVE_CALLS=1`，保存工作进程标准错误中的 `fillet-commit-selection` 原生数值。新路径尚待原生复核。
