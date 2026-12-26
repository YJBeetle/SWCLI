# 已有二维草图的单段编辑

开发提交 `66885cb1` 已用公开 SDK 在简体中文 SOLIDWORKS 2025 SP5（33.5.0）验证单段编辑、显式保存与独立只读重开。CLI 和 MCP 仅做了便携转发测试。本次未执行草图约束或驱动尺寸写入。

## 取得当前引用

用 `sketch list` 选定独立草图，再用 `sketch inspect <sketch_id> --segment-references`。
SDK 为 `client.sketch.inspect(sketch_id=sid, segment_references=True, **ctx)`，
`ctx` 包含 `document_id` 和 `expected_update_stamp`。支持 1 至 256 段直线、圆弧和整圆的完整快照，包括开口和构造几何。每段的 `references.segment` 用于删除或转换，端点和圆心引用仅对应其角色。此模式不生成轮廓 ID，不和闭合轮廓、材料区或圆关系选项混用。
段引用绑定会话、文档、草图、更新戳、坐标系及完整几何。枚举排序不影响引用。编辑后请使用新戳和新引用，重开后重新读取。原有闭合轮廓检查签发的段引用仅在同一份完整草图重新验证通过时可用。

## 显式执行一次修改

CLI 用 `sketch edit-segment <sketch_id>`，MCP 用 `execute` 的 `sketch.edit-segment`，SDK 示例假定调用方已经持有目标文档的租约并取得当前戳。

```python
created = client.sketch.edit_segment(
    sketch_id=sid, mode="add-line", start_mm=[-3, 2], end_mm=[5, 7],
    construction=True, lease_id=lease_id, **ctx,
).require_result()
ctx["expected_update_stamp"] = created["final_update_stamp"]
converted = client.sketch.edit_segment(
    sketch_id=sid, mode="set-construction", segment_id=created["new_segment_id"],
    construction=False, lease_id=lease_id, **ctx,
).require_result()
```

所有点均为草图局部 XY 毫米坐标。新增段可指定 `construction`，默认普通几何。

| mode | 必填参数 |
| --- | --- |
| add-line | start_mm、end_mm |
| add-circle | center_mm、radius_mm |
| add-arc | center_mm、start_mm、end_mm、rotation（+1 逆时针，−1 顺时针） |
| set-construction | segment_id、construction |
| delete | segment_id |

仅限活动可写单配置零件，宿主为原生 Windows SOLIDWORKS 2025 SP5。要求空选择、未编辑、特征树健康、未回退，草图未被吸收、无子特征、未冻结或压缩、无现存关系或尺寸。拒绝无法解析的引用、重复段、删除最后一段以及无法确定或过定义的草图。一次只编辑一段，退出编辑并重建，重新核对段的持久引用、非目标几何、构造状态及坐标变换。无自动保存和回滚。失败时查看 `attempted`、`write_attempted`、`write_returned`、`may_have_changed`、`rebuilt` 和 `cleanup_errors`。结果未知或可能已修改时停止并重新读取现场，避免重复写入。

## SDK 原生验收

由监督程序在两个独立空宿主中分别执行 `scripts/ci/verify_sketchedit_130.py` 的
`run(mode, endpoint, base, record)`。先用 `write` 创建偏心圆，添加构造线、核对旧引用拒绝、来回转换构造属性、增加四分之一圆弧并增删另一个整圆。显式保存 `base/sketchedit.SLDPRT`，关闭并记录 SHA-256。再把同字节副本交给 `read`，只读重开核对原圆、构造线、弧向、弧长及各位置，关闭后检查文件未变。监督程序比对两轮返回的 SHA-256 并保留每次 SDK 请求和响应。任何失败保留首错，禁止重做写入。

## 双阶段实测结果

写入阶段 18 个 SDK 请求中，17 个成功，另一个是预期的旧引用拒绝。初始偏心圆由 `sketch.circle` 创建。随后共执行 6 次 `sketch.edit-segment`，每次普通重建 1 次，只有第 10、11 号请求各追加 1 次强制重建。表中请求号包含文档、租约和检查操作。

| 写入请求号 | 编辑 | 段数变化 | 更新戳变化 | 核验的非目标段数 |
| --- | --- | --- | --- | --- |
| 6 | 新增构造线 | 1 → 2 | 140 → 142 | 1 |
| 8 | 构造线转普通线 | 2 → 2 | 142 → 144 | 1 |
| 9 | 普通线转构造线 | 2 → 2 | 144 → 146 | 1 |
| 10 | 新增逆时针圆弧 | 2 → 3 | 146 → 146 → 160 | 2 |
| 11 | 新增临时圆 | 3 → 4 | 160 → 160 → 174 | 3 |
| 12 | 删除临时圆 | 4 → 3 | 174 → 176 | 3 |

第 7 号请求用新戳检查初始圆的旧段 ID，得到 `SketchElementStale`。6 次编辑的原生记录合计创建直线、圆弧和整圆各 1 次，设置构造属性 3 次，定向取消选择 3 次，删除 1 次。两次强制重建都未重复创建几何。6 次编辑后的原生约束状态均为 2。显式 `SaveAs3` 只调用 1 次，错误和警告均为 0。

独立宿主上的 6 个 SDK 请求全部成功。以 resolved、只读且非 view-only 模式打开同字节副本，更新戳为 176、未修改。保存后和重开后均列出一个独立草图。保存前、保存后和重开后均读出 3 段几何，其中 2 段非构造。原圆圆心为 (−10, −5) mm、半径 2.5 mm，构造线从 (−3, 2) 到 (5, 7) mm，圆弧圆心为 (12, 3) mm、半径 3 mm、弧长约 4.712389 mm。重开后重新读取引用，未使用跨进程旧 ID。两阶段关闭后文档列表为空，业务完成，工作进程、SOLIDWORKS 和任务均自然退出 0。

两份部署包内的 378 个产品文件与开发 wheel、该提交源码逐字节一致。写入和重开归档分别含 260 和 22 对原生调用起止记录。两个零件文件均为 45,623 字节，关闭后摘要一致。

| 证据 | SHA-256 |
| --- | --- |
| 开发 wheel | `228d26d7e2b0200fa7637b0b63dbe5df5f7b8cd91c225501d3c94bf8753a3fd3` |
| 保存件及只读副本 | `4b8b440e0be08fd9787e0c8e7f9649d3bac746369701560597b155903db0440f` |
| 写入归档 | `908e939cbbc445cc7a80756777020db523000e4dc37244157bb44553883cec49` |
| 重开归档 | `9a973aa4444c08e78d0b35bb6843637b6152a4d2584cf6f6a0c7bee549ea6c1e` |

## 首轮 Windows 记录

首轮公开 SDK 的偏心圆和段引用读取成功。新增构造线时 `write_returned=true`，随后选区数量或标记校验失败，`rebuilt=false`，未保存，监督强制回收并退出 1。现存回执无法区分创建后与构造属性修改后的选区，未证明实际选中的是新段。

后续候选在这两个阶段分别诊断 `after-create`、`after-conversion`。若选择非空，要求仅有一个标记为 0 的草图段，并复核原生归属、点、几何和持久引用解析后的双向身份。只对该项执行一次 `DeSelect2`，检查返回状态及空选择。任何替换、身份不确定或残留选区均报告失败。

## 第二轮 Windows 记录及同戳边界

在选择修复后的公开 SDK 验证中，构造线创建和两次属性转换成功，更新戳依次为 140、142、144、146。旧段 ID 按预期返回 `SketchElementStale`。随后新增圆弧，原生记录包含一次 `CreateArc`、定向取消选择、退出草图和 `EditRebuild3`，但文档更新戳仍为 146，`modified=true`。此次拒绝发生在重建后完整快照之前，未证明圆弧最终保留，未保存或重开。

后续候选对同戳且修改标记为真的情况先读回完整快照，记录段数、约束状态、非目标段核验结果和引用轮换情况。即使单个草图内几何变化可证，文档级更新戳仍无法使其他操作的旧计划和凭据统一失效，故本轮仍拒绝同戳成功，不返回新 ID。遇到此类拒绝应停止原计划并复核现场，不能用旧票继续写入。

## 第三轮 Windows 记录和单次强制重建候选

第三轮在新件上确认普通重建后更新戳 146 → 146、修改标志为真，草图从两段增至三段，原两段、持久身份和局部引用轮换均通过。仍按原规则拒绝，未发出新段引用。

新候选在普通重建成功、同戳且上述核验全部通过时，限定追加一次 `ForceRebuild3(False)`。要求只有目标零件打开、选择为空、无活动编辑、外部依赖或链接控制。必须重新核验文档、租约、配置、特征树、草图状态、几何与持久引用，并取得严格递增的更新戳，才能返回新引用。操作不会再次写入草图或保存文件。

强制重建路径额外报告 `ordinary_update_stamp`、`force_rebuild_attempted` 和 `force_rebuilt`。后者只代表该原生调用返回真，最终结果仍取决于重建后的完整复核。若更新戳仍未递增，保留拒绝结果。该路径已由上述圆弧和临时圆两次实测覆盖。
