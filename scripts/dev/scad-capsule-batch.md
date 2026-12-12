# OpenSCAD 水平胶囊拉伸离线实验

将下列示例存为 `capsule.scad`。两个圆心相距 20 mm，半径均为 5 mm，拉伸深度为 10 mm。

~~~scad
linear_extrude(height=10) hull() {
    translate([-10, 0]) circle(r=5);
    translate([10, 0]) circle(r=5);
}
~~~

在已安装当前开发版和依赖的仓库根目录运行以下命令。转换、批处理校验和几何估算均在本地完成，不运行 OpenSCAD 或 SOLIDWORKS。

~~~sh
set -e
out=$(mktemp -d)
python -I scripts/dev/scad-capsule-batch.py --unit mm < capsule.scad > "$out/plan.json"
python -m swcli batch-check "$out/plan.json" --json
python -I scripts/dev/estimate-batch.py "$out/plan.json"
~~~

## 几何含义

OpenSCAD 的 `circle` 使用离散多边形，`hull` 取其凸包，结果受圆周分段影响。转换器按标称圆心和半径构造理想圆弧。它不复刻离散边界，不能保证与 OpenSCAD 网格的顶点、面积、体积或三角面逐项一致。若设计依赖离散边数或多边形棱角，此转换不适用。

第一步 `sketch.contour` 在前视面从左下切点出发，依次生成底边、右逆时针半圆、顶边和左逆时针半圆。交换两个圆的顺序不会改变计划。第二步 `feature.extrude` 引用第一步返回的 `sketch.sketch_id`，按默认方向单向拉伸。转换器不追加保存，也不建立驱动尺寸。

示例的理想截面积为 200 + 25π mm²，体积为 2000 + 250π mm³，表面积为 800 + 150π mm²，质心为 (0, 0, 5) mm。它与[已有胶囊批处理验收](../ci/verify-batch-contour-reference.py)的前两步几何和引用一致。该验收使用独立的固定计划并追加保存。既有重开结果只能用于核对目标几何，无法证明当时使用过本转换器。

## 输入边界

- 必须指定 `--unit mm`。最多 4096 字节，仅允许标记间的 ASCII 空白。按示例使用命名参数 `height`、`r` 以及二维 `translate([x,y])`，每个圆语句以分号结尾。
- 只接受十进制字面量，坐标可为负数，小数点两侧均需数字。两圆的 Y 坐标必须相等，X 坐标必须不同，半径必须相等且为正。按十进制值精确比较，不吸附或调整坐标。
- 圆心、半径和生成的切点坐标绝对值至多 1000000 mm。深度大于 0.000002 mm 且不超过 1000000 mm。还须通过 SWCLI 轮廓容差、计划和估算检查。
- 不接受分段参数、直径写法、额外轮廓、任意表达式、注释、文件引用、其他变换或多条拉伸语句。错误退出码为 2，错误信息写入标准错误，标准输出不含部分计划。

可运行以下回归测试。

~~~sh
python -m unittest discover -s tests -p test_scad_capsule_batch.py
~~~
