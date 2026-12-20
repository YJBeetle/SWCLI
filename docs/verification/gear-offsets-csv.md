# 多偏置固定采样的逐姿态 CSV

Python SDK 在扫描时通过 `on_reply` 保存每个偏置的完整响应。下例的 `binding` 包含装配与两源件的文档 ID 和更新戳、组件名、两组局部齿轮参数。

```python
from swcli.sdk.gear_offsets import scan_gear_offsets
from swcli.sdk.gear_offsets_csv import export_gear_offsets_csv

replies = []
report = scan_gear_offsets(client, **binding, angles_deg=list(range(-9, 10)),
                           offsets_mm=[1.79, 1.81, 1.77], on_reply=replies.append)
rows = export_gear_offsets_csv(report, "offsets.csv", replies=replies)
```

导出只接受固定偏置报告。按调用顺序提供原始响应，保留外层请求 ID。离线重放通过 SDK 请求和结果校验，逐份核对请求 ID、会话、源件、齿轮、偏置和角度网格，重算整份比较报告。拒绝缺项、错序、重放标志、姿态漂移及含 `transition_bracket` 的细化报告。校验通过后独占新建 UTF-8 文件，已有文件触发 `FileExistsError`。输入一致性检查无法鉴别整套伪造的记录，请保留原始归档与摘要。

- 按输入偏置顺序，再按角度顺序输出。偏置与角度索引从零开始。每行保留本次和基准请求 ID、轴向偏置、行程角、两轮实际采样角、交叠体积、交叠分块数和基准体积。差值为当前减去第一组同角度的交叠体积。`new_hit` 与 `cleared_hit` 分别标记相对第一组新增和消失的正体积交叠。
- `inputs_json` 保留会话与文档标识、更新戳、组件、局部齿轮、装配轴与枢点、相位、传动比和源体积。`placements_json` 按固定件、运动件顺序保留配置、引用摘要和源装配变换，变换中的平移以米计。两列均可用 `json.loads` 读取。共享 CSV 前注意其中的组件名、配置和会话信息。
- `continuous_clearance_verified` 恒为 false。零交叠读数不能区分分离与接触，采样也可能漏掉点间干涉。未新增 CLI 或 MCP 命令。

## 离线复核

运行 `PYTHONPATH=src:tests python -m unittest test_gear_offsets_csv test_gear_cycle test_gear_cycle_csv`。另对原生归档 `toothsdk0591`（SHA-256 `6e1e0b01542a6ded77f5744a84ffad207c6f00e819070aa860a251d41671e293`）检查 ZIP CRC 与任务退出码 0。读取 `status.jsonl` 中唯一的 `comparison` 及三条 `sdk.result.action` 为 `assembly.scan-solids` 的完整 `sdk` 响应。按上例导出后用 `csv.DictReader` 核对 57 行请求 ID、源姿态、交叠量和分块数。三个偏置分别有 5、0、9 个交叠点，第二组消失 5 个，第三组新增 4 个。本次未连接 Windows 或重跑 CAD。
