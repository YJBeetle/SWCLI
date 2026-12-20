# 正交横孔与联动四孔共用一个轮毂

[脚本](../../scripts/ci/verify_flanged_hub_sdk.py)在一个空白零件上执行全部公开 SDK 请求。已在 winWorkspace 通过真实建模、改距、保存与独立只读重开。

## 结构选择

已有[正交横孔轮毂](hub-orthogonal-sdk.md)轴心 (2, 1) mm，四个独立安装孔的左下孔位于 (−1, −2) mm。`sketch.dimension_pitch` 与 `sketch.set_grid` 要求正象限定位，且 `sketch.link_diameter` 要求整组在同一草图。此处改从[联动圆盘](disk-grid-sdk.md)开始，轴心 (20, 20) mm，沿用该样件的混合草图和原有五个驱动。没有将旧轮毂的四个独立切除转换为同一组。

1. 合并出 R15、厚 6 mm 的法兰，首次调至 12 × 12 mm、Ø4 mm 并核对圆盘。在 Front 以同轴 R4 圆拉伸到 z = 16 mm，轴台露出 10 mm。
2. 沿 Z 切 Ø3 mm 贯穿孔。从 z = 0 用 Front 正向盲切 Ø6 mm、深 3 mm。底面还有安装孔，超出 `sketch.circle_on_face` 的圆环数量限制。上端只含轴孔，按已注册的 z = 16 mm 环形端面建圆并反向盲切 Ø6 mm、深 2 mm。
3. 在 Top 和 Right 各建一张 Ø1.5 mm 圆草图，局部圆心分别为 (20, −11) 和 (−11, 20) mm。先核对 (20, 20, 11) mm 经实际变换的坐标。两个标准平面均在实体外，各沿正法向贯穿一次，分别得到沿 Y 和 X 的横孔。
4. 重新取得原法兰草图的当前孔心引用，先缩径再调整横纵孔距，回到 10 × 10 mm、Ø3 mm。核对配置、原来五个驱动的名称及顺序、五步完成情况和孔组中心。中间步骤允许偏心，未建立持续对轴约束。
5. 保存并独立只读重开。编辑前后和重开均检查单体、五个轴向高度处的平面面积、轴孔、沉孔、轴台、外圆、正交横孔、安装孔及 20 个净距与孔壁采样点。最终安装孔与中央轴孔同径，按轴线位置分别核对。

横孔在中心的交叠落入已去除的轴孔，分别积分计算其贯穿 R4/R1.5 圆环的去料量。预计联动前后体积约为 4205.196665 与 4337.143557 mm³，整体容差沿用原正交横孔样件的 0.02 mm³。四孔联动增量单独要求与 42π mm³ 相差小于 0.0001 mm³。检查范围限于该几何和有限采样。现有轮毂倒角要求特定外圆和拓扑，本例未加倒角。未覆盖最终重开后再次编辑、CLI 或 MCP。

## 调用

监督程序准备两个空闲、独占、隐藏的原生 SOLIDWORKS 2025 SP5 宿主，分别建立 SDK Client。脚本放在同一目录，依赖 verify_disk_grid_sdk.py、verify_hub_pitch_sdk.py、verify_grid_sdk.py、verify_hub_sdk.py。

```python
from verify_flanged_hub_sdk import run_stage

saved = run_stage(writer, path, record=record)
# 保存回执并核实第一轮完整退出、清场，再启动独立 reader。
verified = run_stage(reader, path, expected_digest=saved, record=record)
```

path 为尚不存在的绝对 SLDPRT 路径。record 接收 `sdk=reply.raw`。单独调用脚本时参数分别为 `--endpoint $writer --create $path` 和 `--endpoint $reader --read-sha256 $saved $path`。遇到首错即停，不重试、不自动放弃文档，保留原始回执和进程退出情况。

离线测试使用 `PYTHONPATH=src:tests python -m unittest test_flanged_hub_sdk test_disk_grid_sdk test_hub_sdk test_grid_sdk test_hub_pitch_sdk test_hub_orthogonal_sdk`。包括各步净距、相同半径的不同孔、错误坐标变换、错驱动、缺面和堵孔。

## 实测结果

两个横孔完成后体积为 4205.198419 mm³。按原驱动先缩径，再缩小横纵孔距并分别恢复中心，最终体积为 4337.145311 mm³。体积增量与 42π mm³ 一致，误差小于 0.0001 mm³。

保存件 SHA-256 为 `40109621ce062f722e427cc04b6d79865b4fa7d615b6bffbf535614a9e95afcd`。独立宿主只读重开后再次核验几何和健康，文件摘要不变。两个阶段均正常退出。此件未添加倒角。孔组中心由驱动步骤恢复，未建立与轴心永久同心的约束。
