# 公开 SDK 分段扫描一整个传动周期

`swcli.sdk.gear_cycle.scan_gear_cycle` 只调用已有的 `client.assembly.scan_solids`。不创建或关闭文档，不改组件姿态，不新增 daemon 操作。调用方保持装配为活动文档，两个源零件和装配均须已解析、只读且未修改。

## 20/30 齿验证

沿用[轴向偏置 1.79 mm 的合成件](adaptive-gear-public.md)。下例的标识和更新戳取自三份文档的打开回执。回调收到每段完整 SDK 响应，用于独立复核。

```python
from swcli.sdk.gear_cycle import scan_gear_cycle

report = scan_gear_cycle(
    client, document_id=assembly_id, expected_update_stamp=assembly_stamp,
    part_document_id=fixed_id, part_update_stamp=fixed_stamp, fixed_component="anchor-1",
    moving_part_document_id=moving_id, moving_part_update_stamp=moving_stamp, moving_component="driver-1",
    driver_gear={"teeth": 20, "axis": [0., 0., 1.], "pivot_mm": [0., 0., 0.], "phase_deg": 0.},
    follower_gear={"teeth": 30, "axis": [1., 0., 0.], "pivot_mm": [0., 0., 0.], "phase_deg": 0.},
    follower_offset_mm=1.79, samples_per_pitch=2, on_reply=lambda raw: record(sdk=raw),
)
record(cycle=report)
```

主动轮整圈数等于从动齿数除以两者最大公约数。20/30 齿对应主动 1080°、从动 −720°。每齿距默认分两段，步长分别为 9° 和 −6°。先测 0° 至 540°，再测 540° 至 1080°。共 122 次测量，合并后 121 行。540° 的两份记录须匹配，首尾姿态重复也要核对，保留 0° 和 1080° 两行以体现完整行程。

- 每个请求最多 60 个间隔。可选每齿距 2 至 36 个间隔，整周期上限为主动 10 圈且不超过 7200 个间隔。遇错不重试。
- SDK 对每段核对请求、会话、文档、戳、局部参数及角度。辅助函数另拒绝回放、重复请求 ID、装配状态、组件姿态、配置、引用摘要或源体积漂移。重测要求交集数量相同，体积采用相对容差 1e−9、绝对容差 1e−8 mm³。
- 去重后按输入顺序重新计算交叠区间与峰值。每段的首末索引指向合并后的样本。此为线性行程，首尾不环接。样件预期检出 61 个独立交叠采样点，包含重复的首末姿态。跨段 540° 处进入区间 [531°, 540°]，退出区间 [540°, 549°]。
- `continuous_clearance_verified=false`。粗采样会漏掉采样角度之间的交叠，尤其当相位改变时。报告的峰值仅为已测点中的最大值。未测全局最小间隙，不解真实配合。可按下节直接启用整周期自适应扫描。

## 离线复核

```sh
PYTHONPATH=src:tests python -m unittest test_gear_cycle test_adaptive_motion test_toothed_pair test_gear_gap test_scan_solids_api test_gear_motion test_windows_assembly_motion test_assembly_motion test_assembly_motion_api
python scripts/ci/verify-sdk-types.py
PYTHONPATH=src python scripts/ci/check_gear_cycle.py "$EVIDENCE" "$STAGE" "$SHA256"
```

验收脚本读取同目录的原始 `teeth0511.zip.evidence` 和新归档，检查任务及 CAD 退出、三份文件摘要、打开状态、扫描后的文档清单和关闭状态，按两份原始回执逐点重算截面积分，独立核对跨段区间和峰值。85 项离线测试及 SDK 生成、严格类型和 66 项类型拒绝检查通过。

## 原生 SDK 实测

20/30 齿合成装配，偏置 1.79 mm。两段各 61 点，540° 重合点一致，合并后 121 点覆盖 0° 至 1080°，从动轮到 −720°。原始归档 `2fea3bdc669e1c30f246c3f8420783a7a44b22e81b3c3b881d540cd621fc0feb` 经独立脚本复核，交叠体积与截面积分最大绝对差 7.27×10⁻¹⁶ mm³ 以内，文档状态及文件摘要未变，正常退出。仅验证离散虚拟运动，9° 间隔不能排除瞬时干涉。

## 整周期自适应扫描

在上例中将主动、从动的 `phase_deg` 分别设为 4.5、−3，给 `scan_gear_cycle` 传入 `adaptive_depth=1`。默认 0 沿用固定步长。1 至 12 表示先检查无交叠端点之间的中点，再逐轮二分交叠状态不同的相邻区间。每个原始间隔最坏新增 1 + 2 × 深度个点，按此缩短分段，确保单次补点不超过 128，整周期最多 7200 个细分后间隔。返回的 `step_deg` 只表示初始步长，转变区间以行程角表示，实际两轮角度另含初相位。

合成装配原生 SDK 归档 `69a8980bf12d734dd19d1a272cda728c2186ecf4262f55cdbdea71de98cc56e1`。三段请求合并后 121 个原始点全部无交叠，120 个中点探测和 120 个边界补点找到 60 段交叠。第一段进入区间 [9°, 11.25°]，退出区间 [15.75°, 18°]。修正离线脚本中初相位方向后，原回执 361 点与截面积分的最大绝对差低于 7.27×10⁻¹⁶ mm³。三份文件摘要不变。偏离中点的交叠仍可能漏检。

## 局部失败后的进度

传入 `on_progress=events.append` 可按顺序收到每段的 `pending` 和 `verified` 事件。前者包含拟请求的原始行程角和已核对点数，后者包含去掉接缝重复点后的真实采样行和两轮角度。最后一段须通过首尾闭合检查才发出 `final=True`。所有事件只描述离散位置。若扫描失败，保留原异常；最后一条 pending 中尚未通过核验的区间不得当作零交叠。此前各段仅代表当时读数，重新测量前仍须检查源件、文档更新戳和姿态。回调应只记录事件，抛出异常将中断扫描。该接口已用模拟回执验证分段合并与闭合失败，未重跑整周期原生测试。
