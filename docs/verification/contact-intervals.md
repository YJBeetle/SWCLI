# SDK 离散接触区间

`swcli.sdk.contact` 离线分析 `assembly.scan-solids` 的成功回执。输入为原始 SDK 参数和响应，保留请求顺序、组件绑定、会话和更新戳。分析不会发送命令，也不会改动装配。无需新增宿主、CLI 或 MCP 操作。

```python
from uuid import uuid4
from swcli.sdk.contact import contact_intervals, gear_contact_intervals
from swcli.sdk.gear_cycle import scan_gear_cycle

# params 是调用方准备的 scan_solids 参数，包含 document_id 和 expected_update_stamp
rid = str(uuid4())
reply = client.assembly.scan_solids(request_id=rid, **params)
report = contact_intervals(reply.raw, session_id=client.session_id,
                           request_id=rid, parameters=params)
for run in report["observed_contact_runs"]:
    i = run["before_gap_index"]
    print(run["travel_deg"], None if i is None else report["gaps"][i])

# 整周期走独立入口，gear_params 是 scan_gear_cycle 的完整参数
receipts = []
cycle = scan_gear_cycle(client, on_reply=receipts.append, **gear_params)
full = gear_contact_intervals(cycle, replies=receipts)
```

单次请求使用原 SDK 参数字典，`request_id` 单独提供。支持单点、严格递增或严格递减的行程角。重复角及折返序列不能确定唯一行程方向，须分开扫描。整周期复用导出前的逐段回放验证，校验每个分段、独立重复端点及汇总，去重段间接缝，保留整圈首尾两个样本。失败、重放标记、序列或请求不匹配均拒绝。归档须由调用方校验来源与摘要。

| 输出 | 解释 |
| --- | --- |
| `travel_deg`、`direction` | 原样本行程角及顺序。角度不取模，不用从动轮角度或相位角替代。 |
| `states` | `overlap` 表示有正体积交叠，`zero_witness` 表示测得零距离点对。两者计入观测接触。正距离点对 `positive_witness` 无法排除其他位置接触。 |
| `unknown_distance_indices`、`distance_observations` | 测距失败记 `unknown` 并保留阶段和错误，距离为 null。未请求测距时整列为 null，未交叠样本记 `not_requested`。 |
| `observed_contact_runs` | 按连续的观测接触样本分组。前后相邻空档用 `before_gap_index`、`after_gap_index` 指向 `gaps`，缺少外侧样本时为 null。未知值中断分组，不能证明分离。 |
| `overlap_runs`、`peak_overlap_index` | 只计正体积交叠，保留原扫描的相邻角、峰值索引。所有索引从 0 开始。 |
| `gaps`、`max_unsampled_span_deg` | 列出每对相邻样本间的未采样角段、绝对角宽和端点状态。最大角宽在单点时为 null。宽度只表示采样分辨率。 |

即使两个端点都有接触，中间也可能分离。即使两端都没有观察到接触，中间仍可能短暂交叠。连续间隙和连续接触验证标志始终为 false。此报告不能推算精确首次接触角、全局最小间隙或侧隙。

## 离线回放

`PYTHONPATH=src python scripts/ci/verify_contact_130.py <目录>` 读取该目录下 UTF-8 的 `status.jsonl`，向标准输出写 JSON 行。单次扫描存一行 `{"request":{"session_id":…,"request_id":…,"parameters":…}}` 和一行 `{"sdk":…}`。整周期每段存一行 `{"sdk":…}`，末尾存 `{"cycle":…}`，多侧时每行另加一致的 `side` 分组键。SDK 行保存完整原始响应。回放不复核进程归属或文件终态。

在基线 dfbd11ea 上离线复用已有 SOLIDWORKS 归档，核过四个归档摘要、CRC 和退出记录。单次扫描按归档响应 ID 关联，正反向参数由原验收脚本和打开文档回执复原。没有重新启动 CAD。

| 归档场景 | 实际回放 |
| --- | --- |
| 双实体 5 点正反向 | 交叠样本段 90°→180°，反向 180°→90°。加平移后 90°→270°，反向 270°→90°。相邻角宽 90°。 |
| 20/30 齿单段 | 11 点，6 点交叠，5 个正距离见证。 |
| 20/30 齿整周期 | 跨两段去重后 121 点，61 点交叠，最大采样间隔 9°。 |
| 三组件分别扫描两侧 | 每侧 241 点，分别 181、61 点交叠，最大采样间隔 4.5°。 |

单测另用合成回执覆盖两端 17° 和 19° 均为正距离点对、细分后 18° 出现交叠，以及测距失败、零距离、单点、串请求和篡改。此反例只验证报告逻辑。
