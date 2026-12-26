# 已有草图上的单项关系和驱动尺寸

开发接口 `sketch.constrain` 使用已经注册的平面草图。Windows SOLIDWORKS 2025 SP5 原生验收尚未执行。CLI、SDK 和 MCP 共用操作及回执校验。调用前用 `sketch.inspect` 的 `references=true` 重新取得同一会话、文档、草图、更新戳的短期元素引用。开放线和辅助线使用 `sketch.inspect` 的 `segment_references=true`，并在本操作传入相同选项。两套引用不能混用。

| relation | element_ids 顺序 | 限制 |
|---|---|---|
| coincident | 点、直线 | 点落在线段上，不能是这条线自己的端点 |
| tangent | 直线、整圆 | 垂足在线段上 |
| symmetric | 两个点、对称轴直线 | 两点不同，轴垂直平分两点连线 |
| pierce | 点、另一草图中的直线 | 另传 guide_sketch_id。直线两个端点严格分处目标平面两侧，交点与目标点重合 |
| horizontal-distance | 两个点 | 另传 distance_mm，等于当前横向距离 |
| vertical-distance | 两个点 | 同上，按纵向距离 |

点可以取 `start`、`end` 或 `center`，直线和整圆用 `segment`。计算使用草图局部毫米，检查穿透时用两张草图的变换转入模型坐标。距离为正值，范围 0.01 至 10000 mm。现有几何须在 1e-6 mm 内满足关系，完成后再严格比较各段、圆心、端点、点与段的对应及非目标关系。关系按所属草图、实体种类、本地键与几何匹配，不以数组下标或同坐标代替实体身份。当前不支持三维曲线穿透、吸收后的轮廓和任意已有关系图。

## 调用

隐藏、由 daemon 独占的宿主内只允许一个活动的单配置零件，无回退、无选择、无草图编辑。三种模式都要求 document_id、expected_update_stamp 和 lease_id。`add` 添加单项，`remove` 只移除唯一匹配的几何关系，`verify` 可在只读副本上验证已有关系，不进入编辑或重建。驱动尺寸支持添加和核验，临时关闭并恢复输入提示，核对所指两点、方向、配置、驱动状态、原生名称和值。此入口不改尺寸值、不删尺寸。

```python
# ctx 包含 document_id、expected_update_stamp，两个 center 引用来自同一次 inspect。
result = client.sketch.constrain(
    sketch_id=sid, mode="add", relation="horizontal-distance",
    element_ids=[left_center, right_center], distance_mm=7,
    lease_id=lease, **ctx,
).require_result()
ctx["expected_update_stamp"] = result["document"]["update_stamp"]
```

CLI 使用 `sketch constrain SKETCH_ID --mode add --relation horizontal-distance --element-ids '["se-…","se-…"]' --distance-mm 7 --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE_ID --json`，实际调用替换为真实 ID。MCP 用 `execute` 的 `operation="sketch.constrain"`，将同名字段放入 parameters，文档、更新戳和租约置于请求上下文。

每次写后重新 inspect。拒绝重复关系、已完全定义草图上的新增关系、悬空或过定义草图、不支持的关系成员及不明外部引用。无法提前证明所有组合的约束独立性，重建后发现冲突会报告失败。进入编辑后即按可能发生变化处理。`attempted` 标记已准备调用关系或尺寸写入 API，`may_have_changed` 包括已经进入编辑但尚未调用写入的情况。失败后保留首错和 cleanup_errors，不自动重试、保存或承诺回滚。

## 选区与更新戳

添加尺寸后，宿主检查全部选择和标记 0 的选择。对于 SOLIDWORKS 自动选中的[显示尺寸](https://help.solidworks.com/2025/English/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swSelectType_e.html)，只接受单个未标记的类型 14 对象，按所属草图、方向、驱动状态、原生名称及底层尺寸双向身份与本次返回对象核对。若留下的是输入点或关系元素，只允许本次操作的实体。确认全组选区后，逐个复核并用 DeSelect2 定向取消。无法核验的选区保留，报告首错及清理错误。可用 selection_counts（全部、标记 0）、selection_types、selection_marks 和 deselect_status 排查，不从早期未记录这些值的失败回执反推原对象。

关系写入与孔距改值均先普通重建并核对几何、实体身份和约束。若普通重建成功、上述核对通过而戳未推进，限独占、无设计表、未链接外部方程且无外部依赖的已修改零件，调用一次 ForceRebuild3(False)。随后重新完整核对，仍要求戳推进。不会再次执行初始修改。ordinary_update_stamp、force_rebuild_attempted 和 force_rebuilt 位于关系结果或改距的 point_distance 对象。只读核验不会触发重建。

## 显式调整横纵孔距

仅限未被下游特征使用的可写独立草图。草图含四条平行于局部坐标轴的矩形边及内部 2 至 16 个互不接触的整圆，无构造线。除指定的两圆心横向或纵向驱动距离外不得有其他关系。添加时要求原关系图为空，或用 verify 登记已有的唯一距离。使用闭环引用。

```python
bound = client.sketch.constrain(
    sketch_id=sid, mode="add", relation="horizontal-distance",
    element_ids=[left_center, right_center], distance_mm=7,
    bind_driver=True, lease_id=lease, **ctx,
).require_result()
ctx["expected_update_stamp"] = bound["document"]["update_stamp"]
changed = client.dimension.set(
    dimension_id=bound["dimension_id"], from_distance_mm=7, value_mm=8,
    lease_id=lease, **ctx,
).require_result()
ctx["expected_update_stamp"] = changed["document"]["update_stamp"]
proof = changed["point_distance"]
```

CLI 给上面的 constrain 命令加 `--bind-driver`，使用返回的尺寸 ID 和新更新戳调用 `dimension set DIMENSION_ID --from-distance-mm 7 --value-mm 8 --document DOCUMENT_ID --if-update-stamp STAMP --lease LEASE_ID --json`。MCP 依次执行 `sketch.constrain` 与 `dimension.set`，参数与 SDK 相同。

绑定依赖同一会话、租约、文档和更新戳。旧距离必须匹配登记值，新旧差须大于 0.000002 mm。写入前按两孔各自可能的最大行程检查边界与所有孔的间隙，可能保守拒绝。求解器可分配两孔位移，不保证固定其中一孔。只调用一次 SetSystemValue3，重建后按原持久引用核对每段、圆心对应、驱动尺寸、目标方向和间距，检查横向改值时纵坐标不变、纵向改值时横坐标不变，半径和其他段均须保持。回执 point_distance 包含毫米坐标、轴向、非目标数量和写入状态。试写即消耗绑定，后续需重新检查与登记。不自动保存。

横纵改距使用草图局部毫米坐标。孔距与孔心位移包络的绝对公差为 1e-6 mm。固定几何按更严格的 1e-9 mm 绝对公差核对，包括两目标半径、其余圆的半径及圆心、外框各端点及长度。外框端点须唯一对应四角且四条边互不重复。不会按几何相似度重新匹配对象，持久引用、拓扑、草图坐标系、登记时快照和请求旧值仍严格核对。

写后读到目标几何时，point_distance.after_mm 与 after_radii_mm 按原请求的两个圆心顺序保留实值。失败时可通过前后读数和错误中的变化量区分半径漂移与孔心移动。未取得写后读数时，不能从失败文本或写前半径推断实际变化。

## 两阶段验收

用独立的空宿主分别调用 [SDK 入口](../../scripts/ci/verify_constraints_130.py) 的 `run(mode, endpoint, base, record)`，每阶段使用新目录。监督方把写入阶段保存件的同字节副本交给读取阶段，核对两阶段 SHA256 和不同宿主 PID。各阶段逐项记录 SDK 输入和原始回执。首错即停，失败清场由监督方复核。

- `write`、`read` 验证水平驱动尺寸。用公开 SDK 新建含三个圆的轮廓，在左、中圆心之间建立 7 mm 的驱动尺寸。第三个圆和外框作为非目标对照。另可用 `write-vertical-distance`、`read-vertical-distance` 验证 3 mm 纵向距离。
- `write-set-x`、`read-set-x` 将横距 7 改为 8 mm。另用 `write-set-y`、`read-set-y` 将纵距 3 改为 4 mm。各自先拒绝错误旧值和越界目标，再改值、检查非目标并保存到 `constraint-set-x.SLDPRT` 或 `constraint-set-y.SLDPRT`。读取阶段检查独立重开后的实际间距、半径、第三孔和外框。见[孔距定向测试](../../tests/test_point_distance.py)。
- `write-pierce`、`read-pierce` 在上视草图先建引导直线，再用前视草图圆心验证交点。几何关系按添加、拒绝旧引用和重复添加、移除、重新添加、单独核验、保存和独立重开执行。
- 重合、相切、对称依赖开放线引用。使用公开 SDK 的 `sketch.circle` 和 `sketch.edit-segment` 创建两圆与三条构造线。每组从新件开始，分别用 `write-coincident`、`write-tangent`、`write-symmetric` 和对应的 `read-*`。每组制样、编辑关系和核验均由 SDK 调用。

保存件命名为 `constraint-<relation>.SLDPRT`，默认水平组使用 `constraint-horizontal-distance.SLDPRT`。便携测试 [test_sketch_constraints.py](../../tests/test_sketch_constraints.py) 覆盖转发、请求和回复关联、几何条件、过约束、原生接口替身及清理错误，不能代替 Windows 实测。

原生接口参考 [AddRelation](https://help.solidworks.com/2025/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.ISketchRelationManager~AddRelation.html)、[约束类型](https://help.solidworks.com/2024/English/api/swconst/SOLIDWORKS.Interop.swconst~SOLIDWORKS.Interop.swconst.swConstraintType_e.html) 和 [DeleteRelation](https://help.solidworks.com/2026/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchRelationManager~DeleteRelation.html)。
