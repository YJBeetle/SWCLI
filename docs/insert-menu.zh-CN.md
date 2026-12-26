# 零件「插入」菜单与 SWCLI 对照

[建模路线](modeling-roadmap.zh-CN.md) · [进度与交接](status.md) · [操作定义](../src/swcli/operation_schemas.py)

按 SOLIDWORKS 2025 中文界面展开的 14 个子菜单统计。**160 个可见入口中，18 个能通过 17 个公开操作创建对应原生特征**，其中焊件与结构构件由同一次操作完成。仅计已支持的参数范围。这个比例不衡量整个软件或各项参数的完成度。 本次在原 17 项基础上补计简单直孔。要求有已发布且经过原生实测的创建路径，绑定指定源文件的操作单列。


灰色项计入，自定义菜单排除。跨菜单同名项按所在菜单分别算。折弯系数表按可见入口计一项，未展开下级。没有展开的其他菜单不在范围内。只读查询、特征编辑、导出、私有试验和相同外形的替代做法不计入创建。

| 子菜单 | 覆盖 / 可见 | 已有原生创建 | 未计入创建覆盖 |
| --- | ---: | --- | --- |
| 凸台/基体 | 4 / 6 | 拉伸、旋转、扫描、放样 | 边界、加厚 |
| 切除 | 3 / 7 | 拉伸、旋转、扫描 | 放样、边界、加厚、使用曲面 |
| 特征 | 4 / 31 | [圆角](design/fillet-edges.md)、[倒角](verification/flange-chamfer-public.md)、抽壳、简单直孔 | 异型孔向导、高级孔、螺纹线、螺柱向导、拔模、筋、缩放比例、圆顶、自由形、变形、压凹、弯曲、包覆、型腔、连接重组、组合、相交、分割、移动/复制、删除/保留实体、转换为网格实体、导入网格实体的线段、将网格转换为标准、3D 纹理、输入的、保存实体、生成装配体 |
| 阵列/镜向 | 3 / 8 | 线性阵列、圆周阵列、镜向 | 表格驱动的阵列、草图驱动的阵列、曲线驱动的阵列、填充阵列、变量阵列 |
| 扣合特征 | 0 / 5 | — | 装配凸台、弹簧扣、弹簧扣凹槽、通风口、唇缘/凹槽 |
| 曲面 | 0 / 24 | — | 拉伸曲面、旋转曲面、扫描曲面、放样曲面、边界曲面、平面区域、展平、圆角、倒角、等距曲面、延展曲面、直纹曲面、填充、自由形、中面、分型面、从网格创建曲面、延伸曲面、剪裁曲面、解除剪裁曲面、删除孔、缝合曲面、移动/复制、转换为网格实体 |
| 面 | 0 / 5 | — | 删除、替换、移动、愈合边线、输入诊断 |
| 曲线 | 0 / 6 | — | 分割线、投影曲线、组合曲线、通过 XYZ 点的曲线、通过参考点的曲线、螺旋线/涡状线 |
| 参考几何体 | 1 / 9 | [基准面](verification/datum-planes.md) | 活动剖切面、基准轴、坐标系、点、质心、配合参考、网格系统、边界框 |
| 钣金 | 1 / 26 | 基体法兰 | 转换到钣金、边线法兰、斜接法兰、扫描法兰、褶边、转折、绘制的折弯、交叉折断、闭合角、焊接的边角、断裂边角、角释放、边角剪裁、折弯凹口、钣金角撑板、展开、折叠、放样的折弯、折弯、切口、薄片和槽口、正交切除、戳记、折弯系数表、成型工具 |
| 结构系统 | 0 / 8 | — | 创建结构系统、编辑结构系统、主构件、次要构件、定义连接、插入连接、穿透点、阵列连接 |
| 焊件 | 2 / 8 | 焊件、结构构件 | 剪裁/延伸、角撑板、顶端盖、角焊缝、焊缝、凹槽焊缝 |
| 模具 | 0 / 11 | — | 插入模具文件夹、分型线、关闭曲面、分型面、切削分割、型心、缩放比例、延展曲面、直纹曲面、分割、型腔 |
| 网格 | 0 / 6 | — | 转换为网格实体、导入网格实体的线段、将网格转换为标准、从网格创建曲面、3D 纹理、取网格实体的十分之一 |

[K20 三孔板](design/three-hole-plate-k20.md) 使用带内环的拉伸，沿用现有菜单计数。

[按材料区拉伸](verification/profile-extrusion.md)用 `feature.extrude-profile` 选取外环和所属内圆。与整张草图拉伸共用凸台菜单项，覆盖数不变。

## H8 简单直孔

[简单直孔](design/simple-hole-candidate.md)已实现 `feature.simple-hole` → `SimpleHole2` → `SketchHole`，三路创建、SDK 保存与重开及显式作用域核验已分别实测，公开增厚未验证。拉伸切除形成的孔不计入此项。

## 操作与限制

开发中的[单平面移动](verification/move-face-130.md)和[带引导线的放样切除](verification/guided-loft.md)已经过原生验证。表内仅统计已发布项。

- [B10 布尔差](design/boolean-subtract-candidate.md)仅允许已验证源件在独占原生 x64 宿主中创建，普通安装已用 SDK 在固定样件上实测，**组合仍不计入覆盖**。

[V21 增量投影视图](design/projected-view-v21.md)属于工程图操作，SDK 创建与重开已观察，动态关联待验证；不在本零件菜单统计范围，且不得以便携测试通过增加以上计数。

- [`plane.offset`](design/reference-planes-p7.md) 仅创建 Top 沿 +Y 偏置 30 mm 的基准面。开发版另有[有符号偏置与中面](verification/datum-planes.md)，仍计同一菜单入口。

- 实体凸台按表中顺序对应 `feature.extrude`、`feature.revolve`、`feature.sweep`、`feature.loft`。参见[扫描与放样输入](design/native-sweep-loft.md)。切除对应 `feature.cut-extrude`、`feature.revolve-cut`、`feature.sweep-cut`。同名曲面操作另计。
- [S14 扫描切除](design/tangent-sweep-cut.md)仅计固定母体、R3 圆和直线接相切四分之一圆弧。SDK 创建保存、独立只读重开已验证。

- [R13 `feature.revolve-cut`](design/revcut-candidate.md)已在原生 x64 上用公开 SDK 创建并保存。仅计固定单圆柱和 90° 旋转切除，未覆盖其他轴、方向、角度和多实体。
- `feature.fillet`、`feature.chamfer`、`feature.shell` 的边、尺寸和开口限制见[特征明细](modeling-roadmap.zh-CN.md)。圆草图拉伸切除没有创建简单直孔特征。
- `feature.linear-pattern`、`feature.circular-pattern`、`feature.mirror` 只覆盖指定种子与定位方式。见[线性阵列](design/fixed-linear-pattern.md)。[C16 圆周 25°／3](design/circular-pattern-c16.md)和[多种子整周阵列](verification/radial-pattern.md)已用 SDK 验证保存和重开几何，仍计同一个圆周阵列入口。
- `feature.sheet-metal-base-flange` 创建基体法兰。[`feature.weldment`](../src/swcli/hosts/windows_weldments.py) 插入焊件并沿 200 mm 路径创建一根[指定型材](../src/swcli/weldment_contract.py)的结构构件。没有两个独立命令，也没有创建结构系统。
