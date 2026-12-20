# STL 按区域面积取样

先用 [STL 读取](stl-samples.md)载入并声明源单位。如果要与 CAD 模型比较，可先应用[显式刚体配准](stl-registration.md)。按 STL 原始三角形编号标注区域，并为每个区域指定正整数预算。

```python
from swcli.stl_region_samples import sample_stl_regions

report = sample_stl_regions(
    mesh,
    triangle_regions=triangle_regions,
    samples_per_region={"cylinder": 24, "chamfer": 12},
    seed=552,
)
cylinder_points = [r["source_mm"] for r in report["cylinder"]["samples"]]
```

每个区域按面面积排序，同面积按原始面号排序。将累计面积均分为预算数个区间，在每段内随机取一个位置，确定对应三角形；再在该三角形内均匀采样。大的三角形可贡献多个样本。种子和区域名一起初始化各区的随机流，使输入映射的迭代顺序及其他区域的预算变化不改变该区样本。维持相同网格、编号、区域、预算、种子和 Python 数值环境可重复。

输出每区的样本数、三角形总数、已采样和未采样的三角形数、总面积、已采样三角形面积及面积占比。面积以 mm² 表示，点以 mm 表示。已采样面积按三角形去重，表示被样本触及的三角形总面积。有限采样不能证明该面积中的所有位置均已核验。若要生成[双向偏差报告](mesh-sample-errors.md)，将样本的 `source_triangle_id` 和 `source_mm` 与外部裁剪面查询结果组成网格到 B-rep 的配对行。

所有 STL 三角形都必须映射到有预算的区域。缺失、越界或无效的编号、空区域、非正整数预算以及退化或非法面会使调用失败。区域由调用方指定，取样器不从网格几何推断所属区域。

离线验证覆盖面积比 1∶9 的分配、各区预算、点落在原三角形内、可复现性、覆盖率和缺失或退化拒绝。未运行 SOLIDWORKS。
