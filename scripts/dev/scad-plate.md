# 从 OpenSCAD 双孔板生成参数

在仓库根目录运行以下命令。第一条命令单独使用时，标准输出只含 `feature.two-hole-plate` 的参数对象。接上离线计划脚本即可查看 CLI 参数和几何估算。

```sh
python -I scripts/dev/scad-plate.py --unit mm < scripts/dev/scad-plate.scad |
  python -I scripts/dev/plan-plate.py -
```

[样例](scad-plate.scad)的板宽 40 mm、高 20 mm、厚 1 mm。前视面上的板底以原点为中心，范围为 X ±20 mm、Y ±10 mm，沿 +Z 拉伸至 1 mm。两个半径 3 mm 的通孔中心分别为 (12, 0) 和 (-12, 0) mm，中心距 24 mm。每个切削圆柱从 Z = -1 mm 延伸至 Z = 2 mm。

## 可接受的语法

只接受样例中的一个 `difference()` 块，严格按下列顺序给出三个子项，标记间可以有 ASCII 空白。

1. `translate([0,0,Z]) cube([W,H,D],center=true);`。须显式给出等于 D/2 的 Z 数值，使底面位于 Z = 0。裸居中立方体跨越前视面，脚本会拒绝，避免平移源模型。
2. 两条 `translate([X,Y,Z]) cylinder(h=L,r=R,center=false);`。轴向固定为 +Z。若写 `center=true`，圆柱底面改为 Z − L/2。两种情况下底面都须不高于 0，顶面都须不低于 D。允许圆柱超出板厚。输出按孔中心 X 降序排列，同 X 时按 Y 降序。

长度单位必须用 `--unit mm` 显式声明。输入最多 4096 字节，只允许十进制数值字面量，可带负号，小数点两侧须有数字。拒绝指数、表达式、变量、注释、外部文件、额外变换和细分参数。沿用公开板件的限制，宽高各为 10–200 mm，板厚为 1–50 mm，半径为 1–25 mm，孔壁间距及孔壁到每条板边的距离均至少 1 mm。无效输入退出 2，错误写入标准错误，标准输出为空。

## 几何与验证边界

脚本按公称半径生成解析圆孔。OpenSCAD 渲染时将圆柱离散为多边形，因此孔壁、体积和表面积可能与渲染网格存在差异。计划中的数值是解析估算。此流程只解析输入字节，不执行 OpenSCAD、不连接 CAD、不创建或保存零件。可用 `python -m unittest discover -s tests -p test_scad_plate.py` 检查示例及拒绝条件。
