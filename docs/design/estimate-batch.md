# 从批处理计划预估矩形、多边形和水平长圆凸台

在安装了 SWCLI 开发依赖的仓库根目录，直接把 [OpenSCAD 矩形转换器](../../scripts/dev/scad-rectangle-batch.md) 的 JSON 输出交给预估脚本。

```sh
printf '%s\n' 'linear_extrude(height=10) square([40,30],center=true);' |
  python -I scripts/dev/scad-rectangle-batch.py --unit mm |
  python -I scripts/dev/estimate-batch.py -
```

也可用 `python -I scripts/dev/estimate-batch.py box.json` 读取 [batch-check 示例](batch-check.md)中的计划。省略文件名或使用 `-` 都从标准输入读取。请传原始 JSON 步骤数组，检查摘要不含尺寸，无法用于计算。

脚本只读一次计划，使用 `batch-check` 的输入解析和 SDK 校验逻辑。草图可选前视面居中矩形、简单闭合多边形或[水平长圆](batch-contour.md)。第二步须引用该草图 ID 做默认凸台拉伸，最后可保存。矩形还可在拉伸后、保存前附加 `feature.inspect`。多边形按原坐标计算质心，顺时针和逆时针输入给出相同结果。水平长圆按名义对称截面计算质心。这些步骤只参与校验，脚本不连接守护进程、不保存文件，也不检查实际文档。属性批次即使能通过检查也无法预估几何。非法输入、引用错误和超出[几何预估范围](model-metrics.md)的尺寸会使脚本退出 2，向标准错误写入诊断，标准输出不含部分结果。

成功时退出 0，标准输出为一份 JSON。上例的 `batch_check` 存放完整检查摘要，`estimate` 存放以下计算值。

```json
{
  "section_area_mm2": 1200.0,
  "volume_mm3": 12000.0,
  "surface_area_mm2": 3800.0,
  "centroid_mm": {"x": 0.0, "y": 0.0, "z": 5.0}
}
```

顶层 `offline=true`、`executed=false`、`measured=false` 标识离线预估。计算假设空白零件、正 Z 方向单向拉伸和均匀密度。现有实体合并会影响结果。需要实测时应另行在 SOLIDWORKS 中执行并读取实体质量属性，保留独立回执。
