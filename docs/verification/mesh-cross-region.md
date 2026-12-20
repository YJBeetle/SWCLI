# STL 与 B-rep 跨区误配识别

在调用 [双向误差统计](mesh-sample-errors.md)时设置 `require_same_region=True`，并为两侧各自的面或三角形分配同名区域。例如网格三角形 0、1 分别归入 `cylinder` 和 `chamfer`，B-rep 圆柱面与倒角面使用相同的两种区域名。省略这个选项时，既有只按源区域统计的行为继续可用。

```python
report = summarize_mesh_sample_errors(
    mesh_to_brep=triangle_rows,
    brep_to_mesh=face_rows,
    triangle_regions={0: "cylinder", 1: "chamfer"},
    face_regions={"e-000001": "cylinder", "e-000002": "chamfer"},
    coordinate_system="part-model",
    require_same_region=True,
)
```

每个方向继续按源区域计数，先保留采样器报告的未匹配状态。对于原本为 `within` 或 `exceeded` 的点对，任一侧报告多个等距候选则计为 `ambiguous`。若两侧计数均未附带，沿用点对原状态。有效目标 ID 缺少区域映射时计为 `target-region-unmapped`，找到不同区域时计为 `cross-region`。这两类同时在 `region_mismatches` 记录原方向样本下标、源和目标 ID、目标区域及原因。缺失或非法的源 ID 仍拒绝整份输入，因为无法定位源区域。非法目标 ID、距离或附带的并列计数也会报错。

严格模式只把同区、可配对的样本纳入 RMS、P95 和峰值。查询范围仍由采样器决定。建议让最近点查询搜索全部参与区，这样跨区最近点才可见。报告仅评价传入的对应结果，不搜索同区的次近点。

离线对照覆盖圆柱区向倒角区及倒角区向圆柱区误配、目标缺映射、并列优先、默认行为和无效输入。

## 圆柱面和倒角面联合查询

[两区脚本](../../scripts/ci/verify_mesh_regions_sdk.py)在 winWorkspace 只读打开[圆盘](stl-samples.md)，
以公开 SDK 将圆柱面与上倒角面同时列为候选。按回执中的 face_index 与 face_id 映射识别实际命中面。
合成网格由 256 个三角形组成。正向用三角形重心，反向采用不同扇区和高度的原生面点，每区每向 8 个样本。

| 分区 | 网格到面 RMS mm | 面到网格 RMS mm |
| --- | ---: | ---: |
| 圆柱面 | 0.010706 | 0.010306 |
| 上倒角 | 0.007300 | 0.006563 |

32 个样本均匹配。离线交换两个面的区域标签后，原来的 32 对全部计为跨区，均排除在误差统计外。
此对照核验区域标签处理，不代表自动识别了分区或实测到几何漂移。文件摘要保持不变，进程自然退出。
