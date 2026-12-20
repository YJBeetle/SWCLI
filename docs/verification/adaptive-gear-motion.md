# 相交轴扫描的中点探测与边界细分

[非凸齿形件的三点实测](gear-gap.md)在 −9° 和 9° 均未发现交叠，0° 有正体积交集。原来的固定细分仅处理两端状态不同的区间，输入两个端点会漏掉中途交叠。

## 内部调用

沿用原来的 20/30 齿样件、两个局部原点及零初相位，调用宿主方法。

```python
from swcli.gear_motion import LocalGear
from swcli.hosts.windows_assembly_motion import scan_gear_pair

report = scan_gear_pair(
    app, assembly, fixed_part, [-9, 9], stamp=assembly_stamp, part_stamp=fixed_stamp,
    moving_part=moving_part, moving_stamp=moving_stamp,
    fixed_component=fixed_name, moving_component=moving_name,
    driver=LocalGear(20, (0, 0, 1), (0, 0, 0), 0),
    follower=LocalGear(30, (1, 0, 0), (0, 0, 0), 0),
    observe_gap=True, follower_offset_mm=1.79, adaptive_depth=4,
)
```

`adaptive_depth` 默认为 0，保留原路径。设为 1 至 12 时，`transition_divisions` 必须为 1。公开操作参数及结果不变。

1. 先测全部原始角度。只要原始区间两端均未检出交集实体，就测一次中点。初始探测数记录在 `midpoint_probe_count`。
2. 每轮只对相邻样本中一端有交集、另一端无交集的区间测中点，最多执行指定轮次。每个角度只测一次。初始探测和后续二分累计不得超过 128 个新增角度。超预算、浮点无法区分中点或求交失败时中止。
3. 所有样本和两轴角度、可选点对观测均按输入方向排序，重新计算首次交叠、峰值和相邻样本夹出的进入及退出区间。可选点对未能核验时仍以求交结果决定细分。

`continuous_clearance_verified=false` 表示只验证了离散角度。若交叠集中于 0.2° 到 0.3°，输入 0° 与 1°，即使深度设为 12，初次探测的 0.5° 也会错过。两端都交叠时同样可能漏掉短暂分离。边界区间只说明两次观测状态不同，不能断言其中只有一次转变，也不证明精确接触。

## 离线对照

```sh
PYTHONPATH=src:tests python -m unittest test_adaptive_motion test_toothed_pair test_gear_gap test_scan_solids_api test_gear_motion test_windows_assembly_motion test_assembly_motion test_assembly_motion_api
```

76 项通过。独立截面积分 `overlap(a, -a*2/3, (10.99, 12.99))` 预测共 11 点，新增 9 点，其中原始中点 1 个。进入区间 [−2.8125°, −2.25°]，退出区间 [2.25°, 2.8125°]。0° 的峰值约 0.000104319 mm³，±2.25° 均约 0.00000238018 mm³。模拟宿主另核对逆向排序、点对和两条角度数组对齐。

## winWorkspace 实测

沿用 1.79 mm 轴向偏置，正向输入 [−9°, 9°]，反向输入 [9°, −9°]。深度 4，均返回 11 点，新增 1 个中点和 8 个二分点。正向进入区间 [−2.8125°, −2.25°]，退出区间 [2.25°, 2.8125°]，反向按行进方向交换。峰值在 0°，约 0.000104319 mm³。逐点体积与独立积分相差小于 1e−8 mm³，正反向最大体积差小于 1e−18 mm³。

正向监督任务退出 1。采集完成后，外层脚本沿用三点下标，将第 3 点当作末点。原始回执离线复核首尾距离均为 0.125428253 mm。反向改用末项，任务退出 0。两个 CAD 均自然退出，源文件摘要均未改变。此路径限内部宿主。
