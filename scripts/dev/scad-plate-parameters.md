# 用具名尺寸生成双孔板计划

在仓库根目录使用已安装项目依赖的 Python 环境。[参数化样例](scad-plate-parameters.scad)给出一块 40 × 20 × 1 mm 的板，底面中心在原点，两孔半径均为 3 mm，孔心位于 (12, 0) 和 (−12, 0) mm。

```sh
python -IB scripts/dev/scad-plate-parameters.py --unit mm < scripts/dev/scad-plate-parameters.scad |
  python -IB scripts/dev/plan-plate.py -
```

第一步只输出 `feature.two-hole-plate` 参数 JSON。第二步生成离线计划，包含 CLI 参数和理论几何量。默认参数和计划与[原固定样件](scad-plate.scad)经[原转换器](scad-plate.md)生成的输出逐字节相同。可核对孔心距 24 mm、孔壁净距 18 mm、质心 (0, 0, 0.5) mm。

## 修改尺寸

以下示例把板宽改为 50 mm、板厚改为 10 mm、孔心距改为 30 mm、半径改为 2.5 mm。预计孔壁净距 25 mm，质心 Z 为 5 mm。

```sh
python -IB scripts/dev/scad-plate-parameters.py --unit mm \
  -D width_mm=50 -D offset_mm=15 -D radius_mm=2.5 \
  --define depth_mm=10 -D mid_z_mm=5 -D cut_mm=12 \
  < scripts/dev/scad-plate-parameters.scad |
  python -IB scripts/dev/plan-plate.py -
```

`offset_mm` 是半个孔心距，两孔分别使用 `offset_mm` 和 `-offset_mm`。修改厚度时还需显式设置板中心高度 `mid_z_mm` 为厚度的一半，并保证两个圆柱贯穿板材。样例中圆柱从 Z = −1 mm 开始，长度 `cut_mm` 至少应为板厚加 1 mm。脚本不会推算或改写这些关联尺寸。

## 输入边界

- 源文件和展开后的单个 `difference()` 块各不得超过 4096 字节。块前必须声明 1 至 16 个具名常量，每项以分号结束，所有声明都须被使用。没有具名常量时请直接使用原转换器。
- 沿用[矩形转换器](scad-rectangle-batch.md)的常量规则。名称以 ASCII 字母开头，只含字母、数字或下划线，最多 32 个字符，区分大小写。保留字及板件模块名称不可使用。每个常量只可声明一次并最多覆盖一次，拒绝未声明的名称。
- 声明和覆盖值须为正十进制毫米数，转成 JSON 数字后须保持原值。仅在数字位置允许引用名称或紧贴负号的名称。零坐标直接写 `0`。不接受表达式、指数、注释、外部文件、额外操作或细分参数。
- 默认值与覆盖值展开后均由原转换器检查几何，不能用覆盖值掩盖无效默认模型。宽高各 10 至 200 mm，厚度 1 至 50 mm，半径 1 至 25 mm。两孔间及孔到板边的净距均至少 1 mm。失败时转换器退出 2，标准输出为空，错误写入标准错误。

这两步均不运行 OpenSCAD 或 SOLIDWORKS，不发送请求，不生成或保存零件。计划按解析圆孔估算，不考虑网格离散误差。默认计划复用[已有 Windows 验收样件](../ci/verify-scad-plate.md)的尺寸，其他覆盖值仅经过离线检查。

```sh
python -m unittest discover -s tests -p test_scad_plate_parameters.py
```
