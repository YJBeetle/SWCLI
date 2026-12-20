# 同一装配的双侧干涉对照

同一固定件与两侧的两个浮动实例可以给出不同的干涉结论。在下方试件转过 4° 时，负 Z 一侧测到 0.174343 mm 的正距离点对，正 Z 一侧却有 0.005464 mm³ 的交叠。只量一侧会漏掉另一侧的干涉。

## 公开调用

`assembly.scan-solids` 默认要求无配合的两件装配。要检查同一装配中的第三件，两个浮动实例须使用同一个已解析零件和配置。三个实例名必须不同。两份源零件及装配在同一会话只读打开，装配保持活动。三个文档均须已保存、已解析、无修改，不能有选择或活动编辑。其他限制见[实体扫描](assembly-motion.md)。

- `fixed_component` 与 `moving_component` 参加这一次计算。`peer_component` 指定不参与计算的另一浮动实例。仅核查三件的身份、来源、状态、引用与原始姿态，临时实体计算只针对所选两件。不会检查两个浮动实例之间的干涉。
- 回执的 `placements` 仍为固定件和受测浮动件两行。另附 `peer_placement`，记录第三件的配置、组件引用摘要和原始姿态。交换两次请求的浮动角色后，应将两份回执按实例名比较，核对装配、来源和组件状态一致。
- CLI 的对应选项为 `--peer-component`，MCP 的 `execute` 使用相同点号操作。既可使用装配轴和通用角度、平移输入，也可选用成对局部轴和传动比。这里采用合成齿形件说明第二种输入。

```python
# assembly, fixed, moving 分别是打开回执中的 document。
binding = dict(
    document_id=assembly["document_id"],
    expected_update_stamp=assembly["update_stamp"],
    part_document_id=fixed["document_id"],
    part_update_stamp=fixed["update_stamp"],
    moving_part_document_id=moving["document_id"],
    moving_part_update_stamp=moving["update_stamp"],
    fixed_component="anchor-1",
    driver_gear=dict(teeth=20, axis=[0, 0, 1], pivot_mm=[0, 0, 0], phase_deg=0),
    follower_gear=dict(teeth=30, axis=[1, 0, 0], pivot_mm=[0, 0, 0], phase_deg=0),
    follower_offset_mm=1.7,
)
sides = []
for current, other in (("driver-1", "driver-2"), ("driver-2", "driver-1")):
    response = client.assembly.scan_solids(
        **binding, moving_component=current, peer_component=other,
        angles_deg=list(range(19)), observe_distance=True, interference_details=True,
    )
    sides.append(response.require_result())
```

## Windows 2025 SP5 公开 SDK 实测

复用[直边轮廓试件](../../scripts/ci/toothed_pair.py)。两零件的轮廓均由正半径齿尖和齿根交替形成，拉伸厚 2 mm。用公开 SDK 新建装配，按顺序插入以下三个组件，保存后在独立 SOLIDWORKS 实例中重新打开。实测原始旋转均为单位阵，配置均为默认。

| 实例 | 请求近似中心 mm | 读回局部原点在装配中的坐标 mm | 轴 |
| --- | --- | --- | --- |
| anchor-1 | 10.2, 0, 0 | 9.2, 0, 0 | +X |
| driver-1 | 0, 0, 15.2 | 0, 0, 14.2 | +Z |
| driver-2 | 0, 0, −15.2 | 0, 0, −16.2 | +Z |

两边使用同一角度基准，零相位，两局部轴相交。从动件临时副本沿轴偏移 1.7 mm，沿 X 范围变为 [10.9, 12.9] mm。两个主动件沿 Z 分别占 [14.2, 16.2] 和 [−16.2, −14.2] mm。输入 0° 至 18°，间隔 1°，从动旋转为输入角的 −2/3。每一侧均以独立的截面积积分复核 19 行。

| 受测实例 | 检出交叠的行数 | 正距离点对行数 | 体积最大绝对差 mm³ |
| --- | ---: | ---: | ---: |
| driver-1 | 16 | 3 | 3.21 × 10⁻¹⁵ |
| driver-2 | 12 | 7 | 2.71 × 10⁻¹⁵ |

4°、5°、13°、14° 处结论不同。两次固定件的姿态及引用相同，两件受测记录与对方的第三件记录逐项相等。遗漏第三实例或使用不存在的名字，实际均返回 `AssemblyTargetObservationError`，无采样结果。装配更新戳保持 146，文件摘要均未变。创建与扫描两阶段的 CAD、worker 和任务均自然退出 0。

原始归档 SHA-256 分别为 `f312847ec9bbd5d0ed99d01ed5d501453e626145f3c7348911d0821fc13d3511` 和 `efce71236d8ec4f9ab8bb15250e07b95a144741b8846f7ef8b06029dedad125a`。装配文件 SHA-256 为 `4f2fc4972b0feaa4ecb9c1a71351209226bed71e3b0b9a170a1591d2d6638663`。

每条正距离来自原生点对。交叠体积与距离单位不同，不能相互换算，也不能直接推断周向侧隙、法向穿透深度或连续无碰撞。真实配合需另行求解。
