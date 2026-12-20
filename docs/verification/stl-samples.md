# STL 完整读取与最近三角形

```python
from swcli.mesh_sample_errors import summarize_mesh_sample_errors
from swcli.stl_samples import read_stl

mesh = read_stl("reference.stl", unit="mm")
hit = mesh.closest_triangle((10.0, 5.0, 2.0))
row = mesh.brep_sample("e-abc123", (10.0, 5.0, 2.0),
                       tolerance_mm=0.005, match_limit_mm=0.1)
report = summarize_mesh_sample_errors(
    mesh_to_brep=[],  # 用裁剪面查询生成该方向的样本
    brep_to_mesh=[row],
    triangle_regions={i: "part" for i in range(len(mesh.triangles_mm))},
    face_regions={"e-abc123": "part"},
    coordinate_system="part-model",
)
```

显式提供 STL 单位 `mm`、`cm`、`m` 或 `in`。STL 顶点在载入时转换为毫米。查询点必须已处于与 STL 相同的模型坐标系。调用方负责配准，并应保留坐标系、变换及采样信息。输入坐标限制为有限值且绝对值不超过 10⁹ mm。

支持二进制 STL 和包含一个 `solid` 的 ASCII STL。二进制面数必须和字节长度一致。ASCII 必须完整结束。空文件、非有限坐标及退化三角形会导致整个输入失败。三角形 ID 按原文件面顺序从 0 开始。所有面均参与搜索，包含重合面。面法向和二进制属性用于载入时读取，最近点按实际顶点计算。

查询逐面检查三角形内部、边和顶点，返回最近位置、欧氏距离和同距离的面数。采用浮点实际距离比较，不为接近等距指定额外容差。精确并列时查询返回最早面用于定位，统计行标为 `ambiguous`，包括落在共享边的情形。每点查询成本随三角形数量线性增长。尚未做大型 STL 性能专项。

此入口验证 B-rep 点到三角网格方向。网格到 B-rep 方向可用同一批 STL 三角形 ID 与经外部裁剪面查询生成的对应点，按[分区偏差统计](mesh-sample-errors.md)组合。尚未运行 CAD，也未验证原生面采样、网格修复或连续曲面误差。
