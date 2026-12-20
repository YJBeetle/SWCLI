# 非凸临时实体的间距观测

在[齿形件扫描](gear-motion.md)基础上，给内部宿主 `windows_assembly_motion.scan_gear_pair` 增加可选观测。公开 `assembly.scan-solids` 参数和回执不变。原圆柱最小间隙的凸体支撑平面检查不适用于非凸齿面。

## 独立宿主验证步骤

复用 `teeth0511` 两件和装配，按原要求只读打开，绑定组件、文档和戳。先用 2 mm 偏置，再分别用 0 和 1.8 mm。这里将两个初相位都设为零。

```python
from swcli.gear_motion import LocalGear
from swcli.hosts.windows_assembly_motion import scan_gear_pair

report = scan_gear_pair(
    app, assembly, fixed_part, [0, 9, 18], stamp=assembly_stamp, part_stamp=fixed_stamp,
    moving_part=moving_part, moving_stamp=moving_stamp, fixed_component=fixed_name,
    moving_component=moving_name, driver=LocalGear(20, (0, 0, 1), (0, 0, 0), 0),
    follower=LocalGear(30, (1, 0, 0), (0, 0, 0), 0),
    observe_gap=True, follower_offset_mm=2.0,
)
```

偏置仅沿从动轴正向平移从动件临时副本，允许 ±1000 mm。零输入角下，主动件最右侧齿尖位于 x=11 mm，从动件左端面位于 x=9.2 mm 加偏置。两件在 y=0、z=15 mm 都达到上述 x 极值。因此，2 mm 偏置的解析间距为 0.2 mm，1.8 mm 对应接触，0 mm 产生体积交叠。18° 对应主动轮一齿、从动轮反向一齿，形状应复现。9° 作为额外观测，不沿用零角度的解析距离。

## 回执和限制

`gap_observations` 与 `samples` 同序，包含转变区间补点。检查装配及零件未修改，另由验证程序比对文件摘要和进程退出状态。

| state | 含义 |
| --- | --- |
| overlap | 已返回正体积交集，跳过最近点，距离为空 |
| zero_witness | 原生距离恰为零，点对及源面复核通过 |
| positive_witness | 原生距离大于零，点对及源面复核通过 |
| unknown | 无有效点对或复核失败，距离为空，保留阶段与错误 |

`points_mm` 为装配坐标，固定件在前。将两点分别撤销临时平移、旋转和组件放置后查询各自零件的所有已核验面。`checks` 的 `own` 核对本侧点落在面上，`opposite` 核对另一点到本侧各面的最短返回距离与 `ClosestDistance` 一致。容差 0.000001 mm。各检查内的点为对应零件局部坐标，面序号仅在本次枚举中有效。原生恰为零但没有有效点对仍记为未知。

两侧固定一个端点的检查无法排除另一对更近的面。正距离不保证全局间隙，更不能证明连续无碰撞。未知状态仅适用于可选测距，实体变换、求交或源状态核对失败仍中止扫描。

## 离线验证

```sh
PYTHONPATH=src:tests python -m unittest test_gear_gap test_scan_solids_api test_gear_motion test_windows_assembly_motion test_assembly_motion test_assembly_motion_api
```

64 项通过，覆盖轴向偏移、逆变换、交叠跳过测距、缺失或矛盾的点对、更近的对侧面、反向补点与默认关闭观测。仅模拟宿主和传输。以上三档解析对照尚待 SOLIDWORKS 实测。
