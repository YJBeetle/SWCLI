# 相交轴齿轮的局部坐标扫描

基线 `b4878977` 已有[双轴扫描](assembly-motion.md)，要求调用者传装配坐标。本次增加内部宿主入口 `swcli.hosts.windows_assembly_motion.scan_gear_pair`，按同一次观察得到的两个组件姿态换算局部坐标。未新增公开 CLI、SDK 或 MCP 参数。

## 调用和解释

下例的 `part` 和 `moving_part` 分别绑定固定组件和浮动组件的只读源零件。调用者提供活动装配、两个源文档、各自当前更新戳和顶层组件名。示例轴点对应测试中的 LEGACY 和 ECCENTRIC 两个姿态。

```python
from swcli.gear_motion import LocalGear
from swcli.hosts.windows_assembly_motion import scan_gear_pair

report = scan_gear_pair(
    app, assembly, part, [0, 9, 18], stamp=assembly_stamp, part_stamp=part_stamp,
    moving_part=moving_part, moving_stamp=moving_stamp,
    fixed_component="large", moving_component="small",
    driver=LocalGear(teeth=20, axis=(0, 0, 1), pivot_mm=(3, 3, 4), phase_deg=11),
    follower=LocalGear(teeth=30, axis=(0, -1, 0), pivot_mm=(9, 5, 0), phase_deg=-7),
    transition_divisions=3,
)
```

- 两条有向单位轴及轴上点分别位于对应零件的局部坐标系。只有点叠加组件平移量，米换算为毫米。示例换算后主动轴沿 −Y 过 (4,13,26)，从动轴沿 +X 过 (0,7,26)，交于 (4,7,26) mm。轴夹角正弦不超过 1e−8 或直线最小距离超过 1e−6 mm 时拒绝采样。
- 调用方指定齿数和轴正向，按外啮合计算。输入角 θ 对应主动角 θ + 11° 和从动角 −2θ/3 − 7°。各初相位独立。装配中的固定件只旋转临时副本。结果 `gear_motion` 含齿数、装配轴点、轴向、相位及速比，`driver_angles_deg` 和 `follower_angles_deg` 与含补点的 `samples` 对齐，不取模。
- 沿用普通实体扫描的限制，每件 1 个实体、最多 128 面，基础角度 1 至 361 个，最多追加 128 个转变区间采样点。只报告离散交叠，无法推断连续无碰撞、间隙或齿面接触。

## 离线验证

```sh
PYTHONPATH=src:tests python -m unittest test_gear_motion test_windows_assembly_motion test_assembly_motion test_assembly_motion_api
```

47 项通过。新增 6 项覆盖各自局部轴、不同轴上点、非刚性矩阵、非法齿数和相位、平行与异面轴拒绝、反向补点及 1080° 对 −720° 增量。模拟原生观察、旋转和求交，保留宿主采样与汇总路径。仅 9° 模拟有交叠时，采 0° 和 18° 均漏检，增加转变区间细分也无法发现。

## Windows 宿主实测

在 SOLIDWORKS 2025 SP5 中只读打开两个偏心长方体零件及装配，使用 `scan_gear_pair` 直接扫描临时实体。主动件局部轴为 +Z，轴上点 (−3,0,3) mm，装配中为 (6.5,0,0) mm。从动件局部轴为 +X，轴上点 (0,0,4) mm，装配中为原点。两轴在 (6.5,0,0) mm 相交。给定齿数 20 和 30，初相位 0° 和 120°。

| 输入角 | 从动角 | 交叠体积 mm³ |
|---|---|---|
| 0° | 120° | 0 |
| 180° | 0° | 108 |
| 360° | −120° | 0 |

正扫和反扫的同角度读数一致。在 180° 时从动件处于原姿态，两长方体重合的长宽高为 4.5 × 4 × 6 mm，与原生求交值一致。三个文件摘要未变，CAD 与任务自然退出 0。归档 gearaxis0501 的 SHA-256 为 `cf3014a67f2a0662cd645e13b1805a2bc3922efc7c0d62cd7a5d082b4434a807`。仅验证内部宿主和给定速比，未自动识别齿数或配合，未证明真实齿面与最小间隙。
