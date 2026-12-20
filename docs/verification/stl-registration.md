# STL 刚体配准

已知 STL 和模型的相对姿态时，先用 [STL 读取入口](stl-samples.md)声明源文件单位，再传入刚体变换。

```python
from swcli.stl_registration import StlRegistration
from swcli.stl_samples import read_stl

mesh = read_stl("reference.stl", unit="in")
registration = StlRegistration(
    rotation=((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    translation_mm=(10, 20, 30),
)
model_mesh = registration.transform_mesh(mesh)
model_point = registration.to_model_mm((25.4, 0, 0))
stl_point_mm = registration.to_stl_mm(model_point)
hit = model_mesh.closest_triangle(model_point)
```

矩阵按行传入，作用于 STL 坐标的列向量，随后加平移。上例绕 Z 轴正向旋转 90°，点 (25.4, 0, 0) mm 映射到 (10, 45.4, 30) mm。反向映射先减平移，再乘旋转转置。反向结果采用毫米表示，若要获得源文件单位需另行换算。源网格保留，配准副本保留面顺序、三角形 ID 和输入单位记录，并在首次查询时单独建索引。

旋转矩阵各行的点积与单位矩阵逐项比较，行列式须为 +1，两项绝对容差均为 10⁻¹⁰。拒绝镜像、缩放、剪切、无穷值、布尔值及字符数值。输入点、平移和输出点各坐标须在 ±10⁹ mm 内。若浮点平移使面塌缩，整个网格配准失败并报告原三角形编号。

此入口执行已知变换，配准参数和方向由调用方提供。离线对照包含旋转和平移、反向往返、英寸源单位、最近面编号保持，以及非法矩阵、越界和转换后退化的拒绝。未提供自动拟合。

## 圆盘侧壁实测

在 winWorkspace 上给 [run_stage](../../scripts/ci/verify_stl_wall_sdk.py) 传入
`registration=StlRegistration(rotation=((1,0,0),(0,0,-1),(0,1,0)), translation_mm=(-4,3,2))`。
用独立坐标公式构造局部 STL，沿用[原圆盘](stl-samples.md)的只读 SDK 和文件摘要检查。
正向在高度 6 mm 的网格三角形取样。反向在高度 4.1 mm 的相邻扇区从半径 11 mm 发起独立查询，
先核对圆柱面返回的点，再在已变换的网格中定位原三角形。每方向每组 12 点，全部匹配。

| 圆周分段 | 半径偏移 mm | 网格到面 RMS mm | 面到网格 RMS mm |
| --- | ---: | ---: | ---: |
| 24 | 0 | 0.077821 | 0.081405 |
| 96 | 0 | 0.004872 | 0.005095 |
| 96 | +0.1 | 0.095079 | 0.094851 |

该测试使用给定姿态，仅测一个圆柱侧面。离线负控另将平移错置 0.1 mm，解析投影对照拒绝。
