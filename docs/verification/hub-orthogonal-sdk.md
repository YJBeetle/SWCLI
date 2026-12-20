# 三个标准平面上的交叉孔轮毂

[独立驱动](../../scripts/ci/verify_hub_orthogonal_sdk.py)只依赖同目录的 [verify_hub_sdk.py](../../scripts/ci/verify_hub_sdk.py) 和已安装的公开 SDK。原有[完整轮毂](mixed-contours.md#公开-sdk-完整轮毂流程)已包含轴孔、两个深度的沉孔、沿 Y 的横孔和上端外圆倒角。本次新增第二条正交横孔及同轴分布的四个安装孔，尚待原生实测。

## 建模与核验

1. 从空白零件按原 SDK 场景生成单一轮毂，半径 8 mm、高 10 mm，轴线通过 (2, 1) mm。轴孔 Ø3 mm，两端沉孔 Ø6 mm，下端深 3 mm，上端深 2 mm。Top 双向切除产生沿 Y 的 Ø1.5 mm 贯穿孔，z = 5.5 mm。上端外圆倒角 2 mm。先按原样件门槛核验，保留倒角的原有拓扑前置条件。
2. 两次在 Right 平面新建独立 Ø1.5 mm 圆草图，局部圆心 (−5.5, 1) mm。分别检查完整圆和实际模型到草图变换，确认模型点 (0, 1, 5.5) mm、平面正法向 +X 后才向相反方向各切一次。x = 0 落在实体内，允许该处保留同轴分面。检查双向横孔的轴线、孔壁和净距，同时复核原孔肩、轴向圆柱和倒角。
3. 在 Front 平面以 (2 ± 3, 1 ± 3) mm 的四种组合分别建 Ø1.2 mm 圆并贯穿。四孔沿轮毂轴线方向，分布圆直径 6√2 mm，等角间隔 90°。每孔独立切除量应为 3.6π mm³，允许绝对差 0.0001 mm³。检查每个孔轴、完整孔壁面积及三个深度的净距。
4. 显式保存，独立进程以相同文件摘要只读重开，重复最终几何与健康检查。两组横孔各采四个轴心及四个孔壁点，锥面采十二点。仅覆盖这些位置，尚未验证持续对称约束、四孔联动、CLI 或 MCP 整件建模。

两个横孔交叠部分最远离轴线 0.75√2 mm，完全落在已移除的半径 1.5 mm 轴孔内。每条横孔去料量按半径 0.75 mm 圆截面的各条带乘以外圆与轴孔之间的两段材料长度积分。用 512 个中点估算，双横孔轮毂约 1695.525124 mm³，四个安装孔完成后约 1650.286190 mm³。原单横孔轮毂读数 1718.641606 mm³ 与同一几何估算 1718.638225 mm³ 已相差约 0.00338 mm³。本例为相交圆柱的整体体积预设绝对容差 0.02 mm³，逐孔切除量、孔位和采样保持独立检查。此容差未在新增几何上实测。

## 两阶段操作

用两个独占空闲的 SOLIDWORKS 宿主分别提供 SDK Client。path 为尚不存在的本机绝对 SLDPRT 路径，record 接收 `sdk=reply.raw`。

```python
from verify_hub_orthogonal_sdk import run_stage

saved = run_stage(writer, path, record=record)
# 由监督程序先核实第一轮退出和清场，再启动独立只读宿主。
verified = run_stage(reader, path, expected_digest=saved, record=record)
```

脚本命令行参数分别为 `--endpoint $writer --create $path` 和 `--endpoint $reader --read-sha256 $saved $path`。执行时用监督程序留存原始回执、摘要和各进程实际退出情况。遇到首错停止，不自动重试或放弃文档。

离线运行 `PYTHONPATH=src:tests python -m unittest test_hub_orthogonal_sdk test_hub_sdk`。测试使用真实 SDK 请求预检及模拟返回，包含坐标不符时切除前拒绝、缺面、孔道堵塞、体积异常和只读变脏。
