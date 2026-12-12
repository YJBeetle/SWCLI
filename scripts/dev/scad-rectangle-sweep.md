# 比较具名参数矩形的多套尺寸

`scad-rectangle-sweep.py` 是离线开发脚本。它把同一份[受限矩形输入](scad-rectangle-batch.md)的默认尺寸作为基准，分别应用显式列出的参数覆盖，输出各自的两步计划和理论几何量。脚本不启动 OpenSCAD、SOLIDWORKS 或守护进程，不执行计划，也不写模型文件。

## 直接试用

在仓库根目录、已安装项目依赖的 Python 环境中运行以下命令。示例使用[默认 40 × 30 × 10 mm 的矩形](scad-rectangle-40x30x10.scad)。

```sh
python -IB scripts/dev/scad-rectangle-sweep.py --unit mm scripts/dev/scad-rectangle-40x30x10.scad <<'JSON'
[
  {"name":"减薄","parameters":{"depth_mm":5}},
  {"name":"加宽","parameters":{"width_mm":50}},
  {"name":"小样","parameters":{"width_mm":12.25,"height_mm":7,"depth_mm":2.5}}
]
JSON
```

也可以把数组存成 `variants.json`，再执行以下命令。

```sh
python -IB scripts/dev/scad-rectangle-sweep.py --unit mm scripts/dev/scad-rectangle-40x30x10.scad variants.json
```

第一个文件是源模型，第二个是方案数组。省略第二个路径时从标准输入读取方案。两个输入最多一个可用 `-` 表示标准输入。

## 如何读结果

| 方案 | 体积 mm³ | 体积差 mm³ | 表面积 mm² | 表面积差 mm² | 质心 Z mm | Z 差 mm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 基准 | 12000 | 0 | 3800 | 0 | 5 | 0 |
| 减薄 | 6000 | -6000 | 3100 | -700 | 2.5 | -2.5 |
| 加宽 | 15000 | 3000 | 4600 | 800 | 5 | 0 |
| 小样 | 214.375 | -11785.625 | 267.75 | -3532.25 | 1.25 | -3.75 |

输出为一个 JSON 对象。`baseline` 保存源文件默认方案，`variants` 按输入顺序保留所有方案。每项都有生效的具名常量 `parameters`，只含 `sketch.rectangle` 和 `feature.extrude` 的 `plan`，离线检查 `batch_check` 和理论值 `estimate`。每个方案的 `delta` 为该方案减去基准，保留正负号，单位与理论值相同。方案之间不累积覆盖。

理论值沿用 [estimate-batch](../../docs/design/estimate-batch.md) 的矩形计算，包含截面积 `section_area_mm2`、体积 `volume_mm3`、表面积 `surface_area_mm2` 及三轴质心 `centroid_mm`。矩形在前视基准面以原点为中心，沿正 Z 盲拉伸，质心 X、Y 均为 0。只考虑独立实体，未测量原生模型，也不推断与其他实体合并后的结果。

## 输入限制和定位失败

- 显式指定 `--unit mm`。源文件不超过 4096 字节，必须声明并使用 1 至 3 个具名常量。只接受已有转换器的语法，可在多个尺寸处引用同一个名称。
- 方案文件为 UTF-8 JSON，允许 UTF-8 BOM，总长不超过 65536 字节。数组长度 1 至 64。每项恰有 `name` 和 `parameters`，名称可用中文，须唯一且可打印，长度 1 至 64 个字符，无首尾空白。
- 每项覆盖 1 至 3 个已声明常量，区分大小写。拒绝重复键、未知名称和额外字段。值必须是能经现有转换器无损往返的正十进制 JSON 数字。不能用字符串、科学计数法、公式、区间或自动组合。基准与各方案的尺寸都必须在 (0.000002, 1000000] mm 内，并通过几何容差检查。
- 全部有效才输出 JSON，退出码 0。任何失败都以退出码 2 停止，标准输出为空。标准错误给出基准错误、JSON 语法位置，或从 1 开始的方案序号及可用的名称。例如第二项覆盖未知常量 `width` 时，错误包含 `variant 2` 和 `unknown parameter 'width'`。修正输入后重新运行即可。
