# 公开双实体扫描的自适应采样与轴向偏置

`assembly.scan-solids` 的[成对局部齿轮模式](gear-motion.md)增加两个独立的可选参数。省略两项时保留原有采样和结果格式。直接指定装配坐标轴时也可以[补测中点](assembly-motion.md#普通旋转件中点补测)，指定完整从动轴参数后还可以[沿从动轴偏移](assembly-motion.md#沿从动轴偏移)。

| 参数 | 范围 | 作用 |
| --- | --- | --- |
| `adaptive_depth` | 整数 1 至 12 | 对两端均无交叠的原始区间各测一次中点，再对相邻交叠状态不同的区间逐轮二分。要求 `transition_divisions` 为 1 或省略 |
| `follower_offset_mm` | −1000 至 1000 mm | 将固定组件的临时副本沿换算到装配坐标的从动轴平移。省略时保持原轴向位置 |

## 调用

沿用[内部宿主实测](adaptive-gear-motion.md)中的两份只读单实体零件与活动装配。组件名、文档 ID 和当前更新戳来自同一会话。下面的局部轴和相位只适用于该合成件。

```python
result = client.assembly.scan_solids(
    document_id=assembly_id, expected_update_stamp=assembly_stamp,
    part_document_id=fixed_id, part_update_stamp=fixed_stamp, fixed_component=fixed_name,
    moving_part_document_id=moving_id, moving_part_update_stamp=moving_stamp,
    moving_component=moving_name, angles_deg=[-9., 9.],
    driver_gear={"teeth": 20, "axis": [0., 0., 1.], "pivot_mm": [0., 0., 0.], "phase_deg": 0.},
    follower_gear={"teeth": 30, "axis": [1., 0., 0.], "pivot_mm": [0., 0., 0.], "phase_deg": 0.},
    adaptive_depth=4, follower_offset_mm=1.79,
).require_result()
```

CLI 在 `assembly scan-solids` 的双齿轮参数后加入 `--angles-deg '[-9,9]' --adaptive-depth 4 --follower-offset-mm 1.79`。MCP 使用 `execute`，在 `parameters` 中传同名下划线字段。正向预期有 11 点，`midpoint_probe_count=1`，`added_sample_count=9`。进入区间 [−2.8125°, −2.25°]，退出区间 [2.25°, 2.8125°]。反向结果按输入方向排序。

## 验证和边界

基础角度最多 361 个，中点与二分合计最多新增 128 点。超预算、无法表示新中点或原生求交失败时停止，不报告部分成功。结果校验按原始角度和返回的交叠状态重放采样计划，核对完整有序样本、两轴角度、探测数、转变区间和峰值。三个客户端另核对请求的深度及偏置。回执无法单独证明原生体积是否准确，仍应与独立积分对照。

自适应回执固定 `continuous_clearance_verified=false`。偏离中点的短暂交叠仍可能漏检。公开操作未开启非凸点对测距，也不更改原组件姿态。

```sh
PYTHONPATH=src:tests python -m unittest test_adaptive_motion test_toothed_pair test_gear_gap test_scan_solids_api test_gear_motion test_windows_assembly_motion test_assembly_motion test_assembly_motion_api
python scripts/ci/verify-sdk-types.py
```

80 项离线测试、SDK 生成检查、严格类型和 66 项类型拒绝检查通过。CLI、SDK、MCP DaemonBridge 使用模拟传输。

## 公开 SDK 实测

在 winWorkspace 对同一 20/30 齿合成装配执行上面的请求。两个端点之间新增 9 个采样角度，返回 11 点。
0° 峰值为 0.000104319 mm³，进入区间 [−2.8125°, −2.25°]，退出区间 [2.25°, 2.8125°]。
逐点与截面积分 `overlap(a, -a*2/3, (10.99, 12.99))` 对照，最大体积差约 2.14 × 10⁻¹⁶ mm³。
三个源文件的摘要不变，进程正常退出。反向原生实测仍限内部宿主，公开 CLI 和 MCP 未在此装配上实跑。

## 接近接触位置的原生返回

同一装配用深度 6 取 15 点，进入区间 [−2.53125°, −2.390625°]，退出区间 [2.390625°, 2.53125°]，区间宽度降至 0.140625°。与截面积分最大差 2.14 × 10⁻¹⁶ mm³ 以内。

深度 10 首轮遇到干涉标志为真但无面、无实体的矛盾响应。驱动未关闭只读文档，监督强制清理自有进程。增加角度诊断并确保失败也关闭自有只读文档，独立诊断定位到行程及主动轮 −2.443359375°，从动轮 1.62890625°。仍拒绝整组扫描，源文件摘要不变，CAD 正常退出。不可将其视为零交叠或精确接触点，未确定所有样件通用的最大深度。
