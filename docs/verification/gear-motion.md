# 相交轴齿轮的局部坐标扫描

基线 `b4878977` 已有[双轴扫描](assembly-motion.md)，要求调用者传装配坐标。首步增加内部宿主入口 `swcli.hosts.windows_assembly_motion.scan_gear_pair`，按同一次观察得到的两个组件姿态换算局部坐标。下文分开记录内部宿主和公开入口。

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
- 沿用普通实体扫描的限制，每件 1 个实体、源体和组件体各最多 2048 面，基础角度 1 至 361 个，最多追加 128 个转变区间采样点。只报告离散交叠，无法推断连续无碰撞、间隙或齿面接触。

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

## 公开接口的局部轴模式

开发版 `assembly.scan-solids` 增加一对可选的局部轴参数。以下沿用上面的 Windows 长方体样件，环境变量取同一会话实际打开的文档 ID、更新戳和组件名。

```sh
swcli assembly scan-solids --document "$ASM" --if-update-stamp "$ASM_STAMP" \
  --part-document "$FIXED" --part-update-stamp "$FIXED_STAMP" \
  --moving-part-document "$MOVING" --moving-part-update-stamp "$MOVING_STAMP" \
  --fixed-component "$FIXED_NAME" --moving-component "$MOVING_NAME" \
  --driver-gear '{"teeth":20,"axis":[0,0,1],"pivot_mm":[-3,0,3],"phase_deg":0}' \
  --follower-gear '{"teeth":30,"axis":[1,0,0],"pivot_mm":[0,0,4],"phase_deg":120}' \
  --angles-deg '[0,180,360]' --json
```

SDK 调用 `client.assembly.scan_solids`，MCP 用 `execute` 指定 `assembly.scan-solids`。两者都传 `driver_gear` 和 `follower_gear` 对象。每组必须完整指定 1 至 1000 的整数齿数、局部单位轴、局部轴上点和 −360° 至 360° 的初相位。局部和装配轴上点每个坐标均限 ±1000 mm，传动比绝对值限 0.001 至 100。两组参数须一起提供，禁止混传任何装配轴、轴点、初相位或从动比参数。省略这两组时仍要求原来的 `rotation_axis` 与 `pivot_mm`。

公开回执保留两组局部参数，将换算后的两组装配轴、轴上点、相位和速比放在原有顶层字段中。两条角度数组按含补点的样本顺序排列。客户端由组件姿态复算装配轴和角度，并核对会话、请求 ID、三份文档 ID 和戳、组件名、采样设置和原始参数。相同速比的 40/60 齿回执不能代替 20/30 齿请求。

在上面离线命令末尾追加 `test_scan_solids_api`，共 57 项通过。SDK 生成检查、严格类型检查和 66 项类型拒绝通过。CLI 和 MCP DaemonBridge 已验证模拟传输。公开 SDK 实测见下文。

## 20 齿与 30 齿合成件

在独立的 SOLIDWORKS 2025 SP5 进程中建立两个厚 2 mm 的直边星形棱柱。齿数 n 分别为 20、30，外半径为 n/2 + 1 mm，根半径为 n/2 − 1.25 mm，每隔 π/n 交替取点并闭合。20 齿轮廓位于 XY 平面，轴向区间 z ∈ [14.2,16.2] mm。30 齿轮廓位于 ZY 平面，轴向区间 x ∈ [9.2,11.2] mm。两者均有一个齿尖位于正径向起点。原生分别读到 42、62 个面。此夹具用于区分齿数、初相位和旋转方向，不能据此判断真实锥齿轮的啮合质量。

独立只读宿主按 +Z 和 +X 两轴扫描临时实体。主动角 θ 从 0° 至 18°，步长 1°，从动角 3° − 2θ/3。另反扫 18°、9°、0°，再改从动初相位为 6° 复测 0°、9°、18°。在 θ=0° 时交叠体积由约 1.9844 mm³ 变为 0.3317 mm³。

独立算法在每个 y 截面上，分别将两组多边形内部区间裁剪到另一实体的轴向范围。两组区间长度之积即截面积。按顶点和裁剪交点分段，每段用两点高斯积分求体积。25 次体积比较均在 0.00001 mm³ 内，三个文件摘要保持不变，两个宿主及任务正常退出。结果仅适用于离散位置。回放命令为 `PYTHONPATH=src python scripts/ci/check_toothed_pair.py <证据目录>`，使用 teeth0511、teethscan0511 及下述公开 SDK 归档。

公开 SDK 在第三个独立宿主中调用一次 `assembly.scan_solids`。两轴上点均设为各自零件的局部原点，主动轴 [0,0,1]，从动轴 [1,0,0]，初相位分别为 0° 和 3°。主动角 0°、4.5°、9°、13.5°、18° 对应从动角 3°、0°、−3°、−6°、−9°。五次测量均通过独立积分核对，文件摘要不变，工作进程、CAD 和任务自然退出。归档为 toothsdk0511。未实跑 CLI 或 MCP stdio。
