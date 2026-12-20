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

## 离线复核

```sh
PYTHONPATH=src:tests python -m unittest test_gear_cycle_csv test_gear_cycle
python scripts/ci/verify-sdk-types.py
```

沿用 `scripts/ci/check_gear_cycle.py` 核验过的原生 SDK 归档。取 `status.jsonl` 中唯一的 `cycle` 报告和按序所有 `sdk.result.action` 为 `assembly.scan-solids` 的 `sdk` 响应。导出后用 `csv.DictReader` 读回。

- `toothsdk0561`，SHA-256 `69a8980bf12d734dd19d1a272cda728c2186ecf4262f55cdbdea71de98cc56e1`。自适应三段合计 363 个原始读数，导出 361 行。序号 126 和 252 对应 378° 和 756°，均保留两份请求 ID。
- `toothsdk0551`，SHA-256 `2fea3bdc669e1c30f246c3f8420783a7a44b22e81b3c3b881d540cd621fc0feb`。固定步长两段合计 122 个读数，导出 121 行，540° 重测点位于序号 60。

本次仅重放既有回执，未连接 Windows 或重新运行 CAD。导出函数位于 Python SDK 独立模块，CLI 和 MCP 没有新增命令。
