# 建模计划的离线几何预估

内部模块 `swcli._model_metrics` 仅计算理想几何，不连接 SOLIDWORKS，不创建文档，也不检查当前零件是否为空。调用方必须明确这是在空零件上沿前视基准面正 Z 方向创建的单个直拉伸实体。重心假设材料密度均匀。已有实体的合并、反向、拔模、圆角等情况不在范围内。

在仓库根目录可用 Python 复算两组预估。

```sh
PYTHONPATH=src python - <<'PY'
from swcli._model_metrics import rectangle_boss, two_hole_plate
from swcli.two_hole_plate import parameters

print(rectangle_boss(plane="front", width_mm=100, height_mm=60, depth_mm=8))
print(two_hole_plate(**parameters()))
PY
```

矩形居中于原点。预估器的宽、高、深范围为 (0.000002, 1000000] mm，还须通过现有多边形容差检查。此界限仅约束预估。示例体积 48000 mm³，总表面积 14560 mm²，重心 (0, 0, 4) mm。

双孔板直接使用 `feature.two-hole-plate` 的参数及 `swcli.two_hole_plate.validate`，沿用深度、外框、孔径、顺序及最小净距限制。预估器不重新排序、取整或修正输入，越界和非有限数字抛出 `ValueError`。

| 返回字段 | 含义 |
| --- | --- |
| `section_area_mm2` | 单面净截面积 A，扣除两个圆孔 |
| `volume_mm3` | A × 深度 |
| `surface_area_mm2` | 2A + 截面周长 × 深度，周长含两个内孔边界 |
| `centroid_mm` | 前视局部坐标 x、y 取净截面形心，z 为深度的一半 |
| `hole_center_distance_mm` | 仅双孔板返回两圆心的欧氏距离 |
| `hole_wall_gap_mm` | 圆心距减两半径之和 |
| `hole_edge_clearances_mm` | 按输入孔序逐孔返回孔壁到 left、right、bottom、top 四边的净距 |

建议在计划层校验完整步骤、引用关系和参数后，向预览区单独填入这些预估值。对 `sketch.rectangle` 紧接 `feature.extrude` 的受限批次，取前者的 plane、width_mm、height_mm 及后者的 depth_mm。对双孔板直接展开已验证参数。保存步骤不影响预估。不得把预估作为原生测量回执，或向现有请求、响应及公开 schema 注入新字段。

## 前视简单多边形

`polygon_boss(plane="front", vertices_mm=points, depth_mm=10)` 接收与 `sketch.polygon` 一样的有序顶点，每点为 `{"x": ..., "y": ...}`，末点隐式连接首点。复用 `validate_polygon` 校验 3–64 个顶点的单个简单闭环，允许凹角及两种绕序，拒绝自交、相切、重复闭合点、共线冗余角和容差内无法分辨的轮廓。深度预估范围与矩形相同。此函数不处理内孔、切除或反向拉伸。

顺时针轮廓的有符号面积为负。体积和表面积使用面积绝对值，平面形心沿用有符号矩计算结果，正 Z 拉伸方向不随绕序改变。历史 L 形轮廓依次经过 (−10, −5)、(10, −5)、(10, 0)、(−5, 0)、(−5, 10)、(−10, 10) mm，可分成 20 × 5 和 5 × 10 两个矩形。净面积为 150 mm²，周长 70 mm，拉伸 10 mm 后体积 1500 mm³、表面积 1000 mm²、重心 (−2.5, 0, 5) mm。
