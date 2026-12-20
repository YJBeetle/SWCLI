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

首次查询构建并缓存三角形包围盒树。之后按到包围盒的距离下界剪枝，逐一检查可能命中的三角形内部、边和顶点。浮点投影或插值若越出三角形包围盒，会被约束在该盒内，索引和穷举对照使用同一计算。严格超出当前最短距离的分支才可跳过。包围盒高度重叠时，查询仍可能遍历全部面。

返回最近位置、欧氏距离和同距离的面数。采用浮点实际距离比较，接近等距的结果按各自距离处理。精确并列时，查询保留最早面，统计行标为 `ambiguous`，包括落在共享边的情形。查询坐标只接受数值型三元组或列表，拒绝布尔值和数字字符串。

此入口验证 B-rep 点到三角网格方向。网格到 B-rep 方向可用同一批 STL 三角形 ID 与经外部裁剪面查询生成的对应点，按[分区偏差统计](mesh-sample-errors.md)组合。尚未运行 CAD，也未验证原生面采样、网格修复或连续曲面误差。

## 离线索引对照

固定种子 552 随机对照、端点与边界、接近 ±10⁹ mm 的三角形和查询点、跨树分支并列以及重复面，均逐项比对索引与穷举的面号、点、距离和并列数。索引和穷举共享三角形投影算法，以单独检验剪枝和顺序。解析面内、边上和顶点的已知位置另有独立预期值。

基准使用 Python 3.14.11 和 macOS arm64。10,000 个平面三角形按网格分离摆放，80 个查询点。以相同包围盒和投影计算对照索引与穷举。本轮构建 0.0554 秒、索引查询 0.0124 秒、穷举查询 11.8769 秒，80 项结果完全相同。计时不含 STL I/O，结果对应此布局，不能推及高重叠或真实零件网格。

```bash
PYTHONPATH=src:tests python - <<'PY'
from random import Random
from time import perf_counter
from swcli.stl_samples import StlMesh
from test_stl_samples import exhaustive_hit

rng = Random(552)
mesh = StlMesh(tuple(
    ((3*x, 3*y, 0), (3*x+1, 3*y, 0), (3*x, 3*y+1, 0))
    for x in range(100) for y in range(100)
), "mm")
points = [(rng.uniform(0, 298), rng.uniform(0, 298), rng.uniform(-5, 5))
          for _ in range(80)]
start = perf_counter()
boxes, _ = mesh._index
built = perf_counter()
indexed = [mesh.closest_triangle(point) for point in points]
queried = perf_counter()
reference = [exhaustive_hit(mesh, point, boxes) for point in points]
checked = perf_counter()
assert indexed == reference
print(f"build {built-start:.4f}s, indexed {queried-built:.4f}s, exhaustive {checked-queried:.4f}s")
PY
```

## 圆盘侧壁双向实测

在 winWorkspace 复用已倒角圆盘，文件 SHA-256 为 `4c8d339774431578ee17479131e4ac4ebdd3f7cb9b13834c35597a222684bd99`。
调用 [run_stage](../../scripts/ci/verify_stl_wall_sdk.py)，传入独占的 SDK 客户端、圆盘 Path、上述摘要和接收关键字参数的记录函数。
只读打开零件后，按模型坐标生成半径 10 mm、高度区间 2 至 10 mm 的二进制 STL 侧壁。
每组从 12 个三角形内部取点，用公开 SDK 查询唯一圆柱面，再将返回的面上点通过本地索引反查 STL。
逐点核对圆柱投影、弦面投影、三角形编号和并列数。关闭后文件摘要不变，进程正常退出。

| 圆周分段 | 网格半径偏移 mm | 网格到面 RMS mm | 面到网格 RMS mm |
| --- | ---: | ---: | ---: |
| 24 | 0 | 0.077822 | 0.077761 |
| 96 | 0 | 0.004872 | 0.004872 |
| 96 | +0.1 | 0.095079 | 0.095075 |

两向使用对应的有限样本，未覆盖整件、独立反向采样或未知姿态配准。表中数值只用于此合成侧壁。
