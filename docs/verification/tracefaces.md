# 从装配干涉面查找源件特征

在现有 [实体扫描](assembly-motion.md) 请求中同时启用以下三项。省略追溯开关时，保留原有输出和开销。

| CLI | Python SDK 和 MCP 的参数 |
| --- | --- |
| `--interference-details` | `interference_details=True` |
| `--interference-faces` | `interference_faces=True` |
| `--trace-interference-faces` | `trace_interference_faces=True` |

CLI 用 `assembly scan-solids`，SDK 用 `client.assembly.scan_solids`，MCP 用 `execute` 指定 `assembly.scan-solids`，JSON 布尔值写作 `true`。仍需提供装配和两份源零件的文档 ID、更新戳、组件名及运动参数。

在 `samples[].interference.fixed_faces[]` 和 `moving_faces[]` 下读取 `source_trace`。两侧分别绑定请求中的 `part_document_id` 和 `moving_part_document_id`。每条记录包含组件名、组件引用摘要、实例引用配置、源件当前配置和源件更新戳。完全包含时，正交叠体积可能没有干涉面，不能据空列表判断无交叠。

* `source_witness` 表示将临时面的采样点逆变换到零件坐标后，完整源件面集中有唯一的裁剪面匹配，且面积一致。两点距离不超过 1e-7 mm，距离与最近候选相差不超过 1e-7 mm 的其他面会导致拒绝归属。面积相对容差 1e-7，绝对容差 1e-6 mm²。返回源面索引、面积、投影点、距离和源面及特征的持久引用 SHA-256。源面须属于指定实体，源面与特征的引用在源文档中分别解析并通过双向原生身份比较，特征拥有的面中须恰好一次匹配该源面。
* `untraceable` 记录无法归属的原因，包括源件非当前配置、装配加工体、投影点多解、超差、面积不符、无所属特征或超出单次扫描的 65,536 次源面投影预算。按完整面集扣减预算，不从部分候选推断唯一性。
* `unknown` 保留原生读取或身份核验失败的阶段和错误。后两种状态不提供候选面索引和特征身份。文档、实例或拓扑漂移仍使整个扫描失败。

[IFace2.GetFeature](https://help.solidworks.com/2025/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IFace2~GetFeature.html) 返回设计树中最早的所属特征，同一面可能还有其他所属特征。临时副本与源面之间只核对几何采样点和面积，不能据此认定两者为同一 COM 对象，也不能将该点当作接触点。摘要和本轮面索引不能用作编辑句柄或跨重建身份证明。

## 独立原生验证入口

使用 `scripts/ci/verify_tracefaces_130.py` 的 `run(mode, endpoint, base, record)`，由外部监督提供独占空宿主。先用 `write` 在空目录内经公开 SDK 创建两个尺寸不同的矩形凸台和一个装配，关闭并核对摘要。将 `TraceFixed.SLDPRT`、`TraceMoving.SLDPRT`、`TracePair.SLDASM` 和 `tracefaces.json` 原样复制到新目录，再用独立宿主执行 `read`。读回时先加载两份只读零件，再打开装配，分别验证实际姿态交叠和临时平移 60 mm 后的分离，核对每侧源面位置、面积、所属凸台、组件配置、未修改状态及文件摘要。任何失败均停止，不重做写入。本页描述验收方法，尚无该入口的 Windows 实测结论。
