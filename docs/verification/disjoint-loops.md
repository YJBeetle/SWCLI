# 一张草图中的多个分离外环

`sketch.loops` 在可写零件的标准面、实体平面或基准面新建一张二维草图。实体平面用 `--plane face --support-id e-…`，基准面用 `--plane reference --support-id f-…`。宿主在创建前后验证实际参考对象。核对坐标变换后再[增减材料](profile-extrusion.md#已有实体增料与切除)。所有坐标均为草图局部毫米。给出 1 至 16 个外环，每个外环可带 1 至 16 个内圆，无孔时省略 `holes`。外环可以是 3 至 64 条直线，或 2 至 64 段直线与圆弧的组合。整张草图连同内圆最多 256 段。

- 按绘制顺序给出起点和各段终点，末点须回到起点。圆心弧使用 `center_mm` 和 `direction`，三点弧使用 `through_mm`。不自动补线或吸附。
- 分离外环之间禁止相交、相切和嵌套。内圆必须严格位于指定外环内。几何预检也会拒绝间隙不足或圆弧支撑重合而无法唯一核对的情况。
- 须指定当前文档 ID、更新戳和同会话的写租约。若写入后未通过核验，先查看错误、文档及已有草图，避免在不确定状态下重发。

## 调用

下面的两个外环旋向不同。右侧矩形有一个孔，左侧三角形没有孔。

```sh
LOOPS='[
  {"start_mm":{"x":-20,"y":0},"segments":[
    {"kind":"line","end_mm":{"x":-10,"y":0}},
    {"kind":"line","end_mm":{"x":-15,"y":10}},
    {"kind":"line","end_mm":{"x":-20,"y":0}}]},
  {"start_mm":{"x":0,"y":0},"segments":[
    {"kind":"line","end_mm":{"x":0,"y":8}},
    {"kind":"line","end_mm":{"x":12,"y":8}},
    {"kind":"line","end_mm":{"x":12,"y":0}},
    {"kind":"line","end_mm":{"x":0,"y":0}}],
   "holes":[{"center_mm":{"x":4,"y":4},"radius_mm":2}]}
]'
swcli --session modeler sketch loops --plane top --loops "$LOOPS" \
  --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

在 SDK 中将相同的 JSON 数组解析为 `loops`，用持有租约的同一客户端执行。MCP 使用 `execute`，操作名为 `sketch.loops`，参数为 `plane` 和 `loops`。三种调用任选其一。

```python
created = client.sketch.loops(plane="top", loops=loops, document_id=doc,
                              expected_update_stamp=stamp, lease_id=lease).require_result()
observed = client.sketch.inspect(sketch_id=created["sketch"]["sketch_id"], references=True,
                                 document_id=doc, expected_update_stamp=created["document"]["update_stamp"]
                                 ).require_result()
```

`dimensions.area_mm2` 按每个外环面积减孔面积求和。`perimeter_mm` 包括内、外边界。这两项由输入几何计算。原生依据在 `geometry_verification` 中，宿主核对求解状态、闭合、全部几何和每条边的轮廓归属。原生枚举顺序可以变化。按输入顺序读取 `loops[i].segment_indices` 和 `hole_indices`，分别以零为起点索引同一份证明的 `segments` 和 `holes`。

索引只用于解释当次回执。可引用元素来自 [sketch.inspect](mixed-contours.md#只读元素引用)。重新打开文件要重新发现草图和元素。后续拉伸是否能只作用于一个材料区，需要独立的选择与作用范围核验。

## 逐个读取外环及其孔

在同一会话执行 `swcli --session modeler sketch inspect "$SKETCH" --material-profiles --document "$DOC" --if-update-stamp "$STAMP" --json`，或用 SDK 的 `client.sketch.inspect(sketch_id=..., material_profiles=True, ...)`。MCP 在 `sketch.inspect` 的参数中传 `"material_profiles": true`。读取不需要租约。

返回的 `segments` 带草图元素引用。线段及部分弧另有原生长度 `length_mm`，部分弧还保留 `rotation` 方向。按 `material_profiles` 中每项的 `outer_contour_id` 与 `hole_contour_ids` 反查段的 `references.contour`，即可获得该外环和每个孔的成员。`net_area_mm2` 扣除内圆面积，`perimeter_mm` 包括孔周长。两者由实测草图段计算，单位分别为 mm² 和 mm。

`profile_id` 绑定本会话、文档、更新戳和完整草图快照。不要依赖返回顺序，重新打开或编辑后重新查询。当前只识别无构造线、无交叉或嵌套外环的闭合草图，完整圆必须唯一属于某一外环。仅有圆的外环、开环、孤立圆和几何归属不唯一的情况会拒绝。该查询不会选择或写入模型。

要从中选择一个外环和所属孔创建首个凸台，见[按材料区拉伸](profile-extrusion.md)。

## Windows x64 原生记录

SOLIDWORKS 2025 SP5，全部使用自建零件。三个入口覆盖不同几何和基准面。

| 入口 | 基准面和输入 | 实际检查 |
| --- | --- | --- |
| SDK | 前视，三点弧 D 形含两个异径圆孔，另有分离矩形 | 10 段，4 个原生轮廓，33 个不同元素和轮廓 ID。输入净面积 932.238928 mm²，总周长 202.831853 mm |
| CLI | 上视，上述三角形与带孔矩形 | 8 段，3 个原生轮廓，输入净面积 133.433629 mm² |
| MCP 标准流 | 右视，圆心弧与直径闭合成半圆，另有分离三角形 | 5 段，2 个原生轮廓，输入净面积 68.548668 mm² |

[SDK 两阶段脚本](../../scripts/ci/verify_loops_sdk.py)在 `157eeeb9` 上用两个独立 CAD 进程。写端首次回读的 D 形外边索引为 `[1,0,2,3]`。另存后关闭，读端以完全解析、只读方式打开。文件 SHA-256 保持 `2b3bcfdc1441000ade3090e17328d4f1b3c4750e351b1d75d870325cdea21da7`。旧草图和五种旧元素查询被拒，新旧引用集合没有交集。重开核对端点、圆心、半径和轮廓归属。弧向及弧长仅在创建时核验。

[CLI 与 MCP 脚本](../../scripts/ci/verify_loops_transports.py)使用 `8534fe08` 的验证程序，产品源码与 `157eeeb9` 相同。两个独立客户端在同一新零件中顺序创建草图。两次回执更新戳均为 140。最后用 SDK 分别核对基准面、段数和轮廓组大小，两张草图的轮廓引用无交集。该件未保存。两次 SDK 进程和本次组合测试的 CAD、工作进程和任务均正常退出，CLI 与 MCP 客户端退出码均为 0。
