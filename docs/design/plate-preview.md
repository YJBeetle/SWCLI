# 双孔板尺寸与净距预览

在安装了开发依赖的仓库根目录运行。脚本接受 [scad-plate.py](../../scripts/dev/scad-plate.md) 输出的公共参数，或 [plan-plate.py](plan-plate.md) 输出的完整离线计划。输入为 UTF-8 JSON，最大 1 MiB。标准输出为独立 SVG。请选择新的输出文件名，shell 重定向会在校验前打开文件。

直接预览 OpenSCAD 示例转换出的参数。

```sh
python -I scripts/dev/scad-plate.py --unit mm < scripts/dev/scad-plate.scad |
  python -I scripts/dev/preview-plate.py > plate.svg
```

也可以先保存完整计划，再用文件路径预览。

```sh
python -I scripts/dev/scad-plate.py --unit mm < scripts/dev/scad-plate.scad |
  python -I scripts/dev/plan-plate.py > plate-plan.json
python -I scripts/dev/preview-plate.py plate-plan.json > plate-plan.svg
```

两条路径应得到相同的 SVG。示例板宽 40 mm、高 20 mm、厚 1 mm。两孔直径均为 6 mm，孔心距 24 mm，孔壁净距 18 mm。

## 读图

- 正视图等比显示，X 向右，Y 向上。菱形标记板中心原点。H1、H2 按参数中的顺序编号，先按 X 降序，X 相同再按 Y 降序。右表给出两孔中心坐标、直径和孔壁到左、右、下、上四边的净距。
- 橙线表示两孔中心连线上相邻孔壁之间的净距，等于孔心距减去两个半径。部分细长板有单独标出相对倍率的孔区放大图。描边线宽和定位引线没有实体尺寸含义。
- 标注最多显示 10 位有效数字。SVG 的 `metadata` 保存未经显示舍入的计划参数和重算估值。以校验后的数值判断是否达到 1 mm 最小边距和孔壁净距。厚度沿 +Z，范围为 1–50 mm。

## 校验边界

脚本保留原始浮点数字面量校验，复用计划器的几何、精度及范围限制。输入完整计划时，脚本从参数重新生成整份计划，核对操作名、离线状态、CLI 参数数组与全部估值。请直接使用原计划器输出，手工更改数值类型或命令参数字符串也可能导致拒绝。该检查只能发现计划内部不一致，无法证明文件来源或阻止他人替换整份有效计划。

成功退出 0。输入不合法时退出 2，错误写入标准错误，不输出部分 SVG。预览不会执行命令、连接守护进程、加载外部图像或测量 CAD 实体。
