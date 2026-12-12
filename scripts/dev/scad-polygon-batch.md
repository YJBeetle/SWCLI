# OpenSCAD 简单多边形拉伸离线实验

输入是一条使用毫米的拉伸语句。以下 L 形由六个顶点组成，闭合边从最后一点回到第一点。不要再次列出起点。

~~~scad
linear_extrude(height=10) polygon(points=[
  [-10,-5], [10,-5], [10,0], [-5,0], [-5,10], [-10,10]
]);
~~~

把示例存为 `ell.scad`，在安装了当前开发版和依赖的仓库根目录运行以下命令。

~~~sh
set -e
out=$(mktemp -d)
python -I scripts/dev/scad-polygon-batch.py --unit mm < ell.scad > "$out/plan.json"
python -m swcli batch-check "$out/plan.json" --json
python -I scripts/dev/estimate-batch.py "$out/plan.json"
python -I scripts/dev/preview-batch-sketch.py "$out/plan.json" > "$out/ell.svg"
~~~

转换器只生成两步。第一步 `sketch.polygon` 在前视面按输入顺序构建轮廓，第二步 `feature.extrude` 引用第一步返回的 `sketch.sketch_id`，沿默认方向单向拉伸。计划不含保存操作。示例与 [多边形批处理验收入口](../ci/verify-batch-polygon-reference.py) 的 L 形前两步相同。验收入口另有保存步骤，并使用自己的固定输入。既有原生回执可对照几何，无法证明该次建模调用了本转换器。

本例由 20 × 5 mm 的底边和 5 × 10 mm 的竖边组成。离线估算得到截面积 150 mm²、体积 1500 mm³、表面积 1000 mm²、质心 (−2.5, 0, 5) mm。命令不启动 OpenSCAD 或 SOLIDWORKS，也不发送建模请求。未经原生执行的计划不能证明 CAD 建模成功。

## 输入边界

- 必须声明 `--unit mm`。输入最多 4096 字节，允许标记间的 ASCII 空白。仅支持示例中的命名参数、顺序和末尾分号。
- 坐标为十进制字面量，允许负值。小数点两侧均需数字，不接受指数、单位后缀或损失十进制精度的值。深度须大于 0.000002 mm 且不超过 1000000 mm。
- 只接受一圈 3–64 个二维顶点，可以顺时针或逆时针，也可以是凹多边形。复用 SWCLI 的多边形检查，拒绝重复点、冗余共线点、自交、接触和容差内难以区分的几何。不重排或修复顶点。
- 不支持 `paths`、孔、额外参数、多个轮廓、变换、注释、常量、表达式、引用文件或多条语句。错误返回 2，诊断写入标准错误，不输出部分计划。

在开发环境中运行以下回归测试。

~~~sh
python -m unittest discover -s tests -p test_scad_polygon_batch.py
~~~
