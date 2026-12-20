# 整周期扫描的逐点 CSV

使用 [整周期 SDK](gear-cycle.md) 时同步保留每段原始响应，扫描完成后调用导出函数。下例中 `binding` 包含原扫描所需的装配和两份源件的标识、更新戳、组件名、局部轴、齿数及初相位。

```python
from swcli.sdk.gear_cycle import scan_gear_cycle
from swcli.sdk.gear_cycle_csv import export_gear_cycle_csv

replies = []
report = scan_gear_cycle(client, **binding, on_reply=replies.append)
count = export_gear_cycle_csv(report, "cycle.csv", replies=replies)
```

导出函数离线运行，返回不含表头的行数。目标使用 UTF-8 独占新建，文件已存在则抛出 `FileExistsError`。输入应为完整原始报告和按调用顺序保留的全部分段响应，可先用 JSON 无损保存。只有进度事件或摘要无法还原接缝重测值。导出前通过原 SDK 的请求校验和周期计算复核分段来源、状态、角度、体积、交集数量、重复端点、周期闭合及汇总结果。拒绝回放、漏段、顺序不符、冲突和虚假的连续性结论。复核只检查内部一致性，无法证明外部提供的数据真实或文件未变。

| 列 | 含义 |
| --- | --- |
| `sample_index` | 去重后的零起始采样序号 |
| `travel_deg` | 输入行程角，单位度 |
| `driver_deg`、`follower_deg` | 含各自初相位的实际旋转角，单位度，保留圈数 |
| `overlap_mm3`、`piece_count` | 离散位置的交叠体积及交集实体块数 |
| `segment_index`、`request_id` | 原始测量段的零起始序号及 SDK 请求 UUID |
| `repeat_request_id` | 接缝位置下一个分段的独立复测请求 UUID，其余为空 |
| `continuous_clearance_verified` | 恒为 `false`。相邻样本间仍可能有未测出的交叠 |

## 可选的整周期测距

在上例的 `scan_gear_cycle` 中传 `observe_distance=True`，每段调用都会请求[原生点对距离](assembly-motion.md#原生点对距离)。默认关闭，旧报告仍导出原有十列。

```python
replies = []
report = scan_gear_cycle(client, **binding, observe_distance=True, on_reply=replies.append)
print(report["minimum_positive_witness"])
export_gear_cycle_csv(report, "cycle-distance.csv", replies=replies)
```

报告的 `distance_observations` 和 `samples` 逐行对应，包括自适应补点。每段通过校验后，`on_progress` 的 `verified` 事件也带有该段去掉重复接缝后的测距记录。接缝及周期首尾须状态一致，两个正值相差不得超过 0.000001 mm。等距点对可以不同，接缝取前段读数，完整原始响应保留两次读数。

| 追加列 | 含义 |
| --- | --- |
| `distance_state` | `overlap` 为交叠，`unknown` 为未取得可信点对，`zero_witness` 和 `positive_witness` 分别为零距离和正距离点对 |
| `distance_mm` | 已验证的点对距离。交叠及未知均留空，原有体积、块数仍有效 |
| `fixed_x_mm`、`fixed_y_mm`、`fixed_z_mm` | 从动件点在当前装配姿态下的坐标，交叠及未知留空 |
| `moving_x_mm`、`moving_y_mm`、`moving_z_mm` | 主动件点的同系坐标，交叠及未知留空 |
| `distance_stage` | 仅未知时记录失败阶段，错误详情见报告该行的 `error` |
| `minimum_positive_witness` | 首个取得最小正值的样本为 `true`，其余为 `false` |

报告的 `minimum_positive_witness` 包含该行的 `sample_index`、`travel_deg`、`driver_deg`、`follower_deg`、`distance_mm` 和 `points_mm`（先从动件后主动件）。没有正值时为 `None`。最小值仅取自去重后实测的正距离点对，即使同一周期有交叠、零距离或未知也可能存在。它不能证明全局最小间隙或连续无碰撞。

## 三组件装配中选择一对

在同一装配中有一个固定件和来自同一源零件、同一配置的两个浮动实例时，按精确实例名指定 `peer_component`。本次只测量 `fixed_component` 和 `moving_component`。第三件只核验身份与姿态，不能从这一对的结果推断另一对或整个装配的干涉状态。

```python
replies = []
report = scan_gear_cycle(
    client, **binding, peer_component="driver-2", observe_distance=True, on_reply=replies.append,
)
export_gear_cycle_csv(report, "pair-1.csv", replies=replies)
```

以上假设 `binding` 的 `moving_component` 为 `driver-1`。测量另一侧时，交换两个浮动实例的角色，按该侧局部轴、安装距和初相位另行扫描，另存原始响应。三件的名称、配置、引用摘要和刚体姿态必须逐段一致。报告的 `placements` 只包含受测两件，`peer_placement` 单列第三件。离线导出会从全部原回执重建并核对这些字段。

三组件模式在每行末尾追加 `fixed_component`、`moving_component`、`peer_component`，共 13 列，开启测距时共 23 列。为避免表格软件把名称当作公式，若名称以 `=`、`+`、`-`、`@`、对应全角符号或英文单引号开头，CSV 单元格会多一个前导英文单引号。报告和原回执保留原名。省略 `peer_component` 时不追加角色列。

## 离线复核

```sh
PYTHONPATH=src:tests python -m unittest test_gear_cycle_csv test_gear_cycle
python scripts/ci/verify-sdk-types.py
```

沿用 `scripts/ci/check_gear_cycle.py` 核验过的原生 SDK 归档。取 `status.jsonl` 中唯一的 `cycle` 报告和按序所有 `sdk.result.action` 为 `assembly.scan-solids` 的 `sdk` 响应。导出后用 `csv.DictReader` 读回。

- `toothsdk0561`，SHA-256 `69a8980bf12d734dd19d1a272cda728c2186ecf4262f55cdbdea71de98cc56e1`。自适应三段合计 363 个原始读数，导出 361 行。序号 126 和 252 对应 378° 和 756°，均保留两份请求 ID。
- `toothsdk0551`，SHA-256 `2fea3bdc669e1c30f246c3f8420783a7a44b22e81b3c3b881d540cd621fc0feb`。固定步长两段合计 122 个读数，导出 121 行，540° 重测点位于序号 60。

上述两份原生回执未开启测距。已用新增测距版本离线重放并核对十列兼容性。接缝冲突和异常状态使用模拟传输测试。导出函数位于 Python SDK 独立模块，CLI 和 MCP 可以发起测量，未新增 CSV 命令。

## 开启测距的原生复核

在 Windows x64、SOLIDWORKS 2025 SP5 上用[公开 SDK](https://github.com/YJBeetle/SWCLI/tree/85b4e14de50c7977c1c4b2228c36bb4ae02ca35a)对两组件样件实测。偏置 1.79 mm，步长 9°，两个分段共 122 个读数。导出后读回 121 行，其中 61 行交叠、60 行具有正距离点对。最短正距离点对为 0.125428 mm，序号 83，主动角 747°、从动角 −498°。两个源零件和装配的文件摘要未变，归档 SHA-256 为 `8a7af446174f8927f9748bb9745e072cf810f353b7f3987fe405478ccf7942e0`。

加入第三组件后，[双侧整周期](assembly-pairs.md#双侧整周期)对每侧导出 241 行。逐行核对三个实例名、角度、体积和测距状态。正距离点对的坐标距离与回执数值相符。这些数值只描述已采到的点对。
