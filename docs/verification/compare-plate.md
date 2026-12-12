# 离线对照双孔板计划与建模结果

[compare-plate.py](../../scripts/dev/compare-plate.py) 读取已经保存的原始 ZIP，对照固定的两组双孔板试验。它只读归档，既不解包到工作区，也不执行包内代码。运行时使用本检出的 [计划工具](../design/plan-plate.md)、估算器、[圆孔复核逻辑](plate-circle-spacing.md) 和原生验收使用的参数。无需连接 SOLIDWORKS。

## 使用

在已安装开发依赖的仓库根目录运行。以下示例使用 [Windows 运行 49022047789](https://github.com/YJBeetle/SWCLI/actions/runs/49022047789) 的原始归档，工作流提交为 `89c632e42317c467360fd02475162da92b26eac0`，artifact ID 为 `16638930006`。摘要来自留存的 GitHub artifact 记录。若使用其他同结构归档，应从相应的可信交接记录取得摘要。

```sh
archive=swcli-dec13-next-49022047789.zip
digest=d74e81b6c3468e317da54fe0f7551f1ec28de5de41d229f7f3ec3cebaff99f75
python -IB scripts/dev/compare-plate.py "$archive" --sha256 "$digest" --root public-plate-depths
python -IB scripts/dev/compare-plate.py "$archive" --sha256 "$digest" --root scad-plate
```

默认按 CLI、SDK、MCP 三条路径分别输出。要对照手中的一份参数 JSON 或完整计划，可加 `--route cli --plan plate.json`，也可选择 `sdk` 或 `mcp`。完整计划须经本地重新生成比对，包含命令参数、估算值和离线状态。外部计划只用于核对参数，不能改变原件中的试验尺寸。成功时标准输出是一份 JSON。摘要不符、必要字段缺失、文档不匹配或超差时退出 2，诊断写入标准错误，不输出部分结果。

## 解读报告

- `plan_source=archived-scad` 仅出现在 `scad-plate` 的 CLI 路径。工具核对原 SCAD、转换参数、原计划、实际 CLI 参数、创建回执和零件摘要。其余五例由固定试验尺寸重建计划，标为 `reconstructed`，无法证明当时执行过计划脚本。
- `created` 是创建回执的体积、表面积和三轴重心。`writer` 与 `reader` 对应保存前和实际只读重开后重新发现的对象。各自核对草图与孔壁、拉伸定义和 `document.measure`，要求单实体、原生质量属性方法及零件坐标系。还要核对第一个实体、汇总值与试验报告一致。
- `circles`、`spacing_mm` 来自实测草图。根据四条边的端点和两圆计算 `derived_from_sketch` 中的孔壁净距和各孔到左、右、下、上边的净距。顺序按计划中的孔心匹配。`volume_over_depth_mm2` 是由实测体积和拉伸深度推得的截面积。新对照的数值按各字段单位取绝对容差 1e-6，既有草图及面检查沿用原验收容差。
- `native-body-mass-properties` 是读数来源。这批回执没有质量和密度，报告始终保留 `mass_kg=null` 及 `mass_status=not-observed`。不能从体积直接给出千克数。
- 工具核对原报告的 CAD 和 daemon 退出码、强制清理标记及残留情况。它仅比较这些既有样件，不能替代完整的宿主、传输和原生调用轨迹审计。

## 两组原件的重开对照

两组各三例，共六例通过对照，表内数字仅作显示舍入。长度单位为 mm，体积为 mm³，面积为 mm²。

| 每组路径 | 深度 | 两孔直径 | 孔壁净距 | 体积 | 表面积 | 重心 (X, Y, Z) |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| CLI | 1 | 6、6 | 18 | 743.451332 | 1644.601776 | (0, 0, 0.5) |
| SDK | 50 | 9、5 | 19.400758 | 87837.389734 | 14662.610447 | (−0.442604, −0.161394, 25) |
| MCP | 1 | 10、8 | 15 | 1371.194701 | 2958.938070 | (0, −0.435316, 0.5) |
