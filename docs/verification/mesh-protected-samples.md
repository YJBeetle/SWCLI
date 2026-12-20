# 保护区固定样本对照

用同一 STL 样本和模型坐标系对两个 CAD 状态分别执行匹配，再传入两轮网格到 B-rep 的测量行。

```python
from swcli.mesh_sample_change import compare_mesh_sample_rounds

report = compare_mesh_sample_rounds(
    baseline=baseline_rows,
    current=current_rows,
    triangle_regions=triangle_regions,
    protected_tolerances_mm={"flank": 0.005},
    deterioration_mm=0.001,
)
```

每行至少有原始 `source_triangle_id`、毫米坐标 `source_mm` 和 `status`。匹配行还需有限非负的 `distance_mm`。按原三角形编号和三个坐标精确配对。相同三角形编号下坐标改变会独立列入消失和新增，重复键拒绝。调用方须保证两轮使用同一 STL 版本、坐标系和配准，以及一致的匹配设置。此函数仅对比测量值，不核验文件同一性或重做几何查询。

报告对每个指定保护区返回：

- `newly_exceeded` 包含原距离处于公差内、本轮超过该区公差的配对样本。
- `deteriorated` 包含距离增量严格超过 `deterioration_mm` 的配对样本，包括两轮都在公差内的变化。
- `disappeared` 和 `added` 保留只有一轮存在的点。
- `unmatched` 记录至少一轮存在但未匹配的配对位置及两轮状态，包括跨区误配和目标区未知。当前新增却未匹配的点也报告。
- `current_peak` 和 `delta_peak` 分别取配对样本中当前距离最大和距离增量最大的位置。没有可比较样本时省略。并列使用原始编号和坐标顺序。

新增超差、超出退化阈值、原样本消失或当前样本未匹配时返回 `failed`。其余情况下，有新增位置、只有基线未匹配或没有可比较样本时返回 `incomplete`，完整对照无上述变化时返回 `passed`。原已超差且未继续退化的配对样本可计入峰值，该区仍可能通过变化检查。结果只代表这些离散样本的变化。

离线用例覆盖新增超差、阈值以内退化、不同峰值位置、坐标变动、两轮未匹配和重复键。未运行 SOLIDWORKS。
