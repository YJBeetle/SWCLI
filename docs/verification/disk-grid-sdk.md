# 围绕圆盘轴线的四个可编辑通孔

[独立场景](../../scripts/ci/verify_disk_grid_sdk.py)已在 winWorkspace 通过原生合并、尺寸求解、保存和新进程只读重开。保存件 SHA-256 为 `7f72b0cc7b889b450d25dc847dab83643cf08085587fedb4d2332ea060c9362a`。两个阶段均自然退出，重开核对后摘要不变。调用端只使用公开 Python SDK。

## 几何与驱动

`sketch.contour` 的 mixed 外环要求同时有直线和圆弧，单个完整外圆不能直接作为四孔外环。本例用两个弓形分别拉伸并合并。共弦端点为 (11, 8) 和 (29, 8) mm，两个圆弧同心、互补，合并目标为半径 15 mm、厚度 6 mm、轴线经过 (20, 20) mm 且平行 Z 的单个完整圆盘。四个圆孔都在优弧弓形内。

| 阶段 | 横纵孔距 mm | 孔径 mm | 分布圆直径 mm | 理论体积 mm³ |
| --- | --- | --- | --- | --- |
| 合并后 | 10 × 10 | 2 | 10√2 | 1326π |
| 建立等径与定位尺寸后 | 10 × 10 | 3 | 10√2 | 1296π |
| 改距改径后、只读重开 | 12 × 12 | 4 | 12√2 | 1254π |

四孔相位为 45°、135°、225°、315°。先用 `sketch.link_diameter` 建立等径关系和直径驱动，再用 `sketch.dimension_pitch` 建立行列与定位尺寸，最后一次 `sketch.set_grid` 依次修改横距、横向定位、纵距、纵向定位、直径。每次使用当前戳下重新读取的草图元素引用。仅检查各阶段结束时的同心分布，中间步骤允许偏心，未建立永久的孔组对轴约束或原生圆周阵列。

四次几何检查均核对单实体、体积、表面积、质心、两个端面、外圆轴线与面积、四个孔的轴线与孔壁面积、各孔轴上三个深度的净距和模型健康状态。允许共弦处分面，分别按同一解析支撑面累加面积。面积读数是近似值，有限净距采样不能保证整个孔内无局部异常。重开只验证保存几何，未重新读取全部约束或继续修改。

## 两阶段调用

使用同目录的 verify_hub_sdk.py、verify_grid_sdk.py、verify_hub_pitch_sdk.py 和 verify_disk_grid_sdk.py。监督程序分别提供两个专用、空闲、隐藏的 SOLIDWORKS 2025 SP5 宿主，path 是尚不存在的本机绝对 SLDPRT 路径。

```python
from verify_disk_grid_sdk import run_stage

saved = run_stage(writer, path, record=record)
# 监督程序先核对 writer 退出与清场，才启动新的 reader。
verified = run_stage(reader, path, expected_digest=saved, record=record)
```

writer 和 reader 是各自的 SDK Client。record 接收 `sdk=reply.raw`，另行保存返回摘要和进程证据。命令行入口分别用 `--endpoint $writer --create $path` 与 `--endpoint $reader --read-sha256 $saved $path`。首错停止，不自动重试或放弃脏文档。两个弓形若未合并成单实体，在建立孔距驱动前即停止。此例未验证 CLI 或 MCP。

离线运行 `PYTHONPATH=src:tests python -m unittest test_disk_grid_sdk test_hub_pitch_sdk test_grid_sdk test_hub_sdk test_hole_pitch test_dimension_pitch test_linked_diameter test_set_grid test_set_pitch`。测试采用真实 SDK 请求准备、模拟回执、解析几何和路径净距检查。
