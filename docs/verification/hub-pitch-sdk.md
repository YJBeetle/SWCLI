# 带四孔安装耳的合成轮毂

当前只完成离线请求校验和夹具测试。待验证的是从空白零件到独立只读重开的公开 SDK 路径。未实跑 SOLIDWORKS、CLI 或 MCP。

[驱动](../../scripts/ci/verify_hub_pitch_sdk.py)复用[原轮毂](../../scripts/ci/verify_hub_sdk.py)的交叉孔、两端沉孔、倒角及几何检查。随后用前视混合轮廓和合并拉伸增加厚 2 mm 的安装耳。轮毂轴为 (2, 1) mm，安装耳孔组中心为 (15, 3) mm。安装耳从 x = 8 mm 起，轮毂外缘最远到 x = 10 mm，孔组各次预定位置的孔壁均在该范围外。

1. 四个初始孔为 Ø1.2 mm，横纵间距 6 × 4 mm。按实际圆心定位草图段，每次写后使用新戳重新读取短期引用。
2. 用 `sketch.link_diameter` 建三项等径和一个直径驱动，改至 Ø1.6 mm。用 `sketch.dimension_pitch` 添加四项行列关系、两项原点定位和横纵两项孔距尺寸。
3. 用 `sketch.set_grid` 改为 4 × 3 mm、Ø2 mm。检查五步进度以及原有两个孔距驱动和直径驱动的名称。横纵轴分步恢复孔组中心，中间状态允许偏移。未建立持续对称约束，也未覆盖绕轮毂轴的同心分布。
4. 合并后、改距前、改距后和独立重开都核对单实体、体积、孔轴、孔壁面积、各孔三处轴上净距、沉孔台阶、交叉孔和倒角采样、特征健康。体积取原合成轮毂参考值加安装耳净体积，扣除与半径 8 mm 轮毂重叠的圆弓形和四个通孔。面面积是近似值，有限采样不能证明全部表面无偏差。重开核实几何，未重新读取五个驱动的原生关系图。

## 原生入口

由监督程序分别提供两个独占、空闲、隐藏的 daemon 自有 SOLIDWORKS 2025 SP5 实例。使用本机绝对路径、新文件和独立进程。写入成功关闭后把打印的 SHA-256 传给只读阶段。

```powershell
python scripts/ci/verify_hub_pitch_sdk.py --endpoint $writer --create $newPart
python scripts/ci/verify_hub_pitch_sdk.py --endpoint $reader --read-sha256 $sha256 $newPart
```

监督程序也可从 scripts/ci 导入 `run_stage(client, path, expected_digest=None, record=None)`，将回执交给 `record(sdk=...)` 留存。首错停止，失败不重放、不自动放弃脏文档。另行记录两轮进程身份、原始回执、退出码和清场。若某一步被拒绝，保留最后已完成操作和首个拒绝，勿以直接 COM 代做。
