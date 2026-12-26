# 已有二维草图的单段编辑

本页描述开发分支的公开契约和待执行的 Windows 验收。便携测试覆盖 CLI、SDK 和 MCP 请求转发、回执关联、模拟宿主及保存件几何判定。尚无本候选的 SOLIDWORKS 实机通过记录。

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

## 首轮 Windows 记录

首轮公开 SDK 的偏心圆和段引用读取成功。新增构造线时 `write_returned=true`，随后选区数量或标记校验失败，`rebuilt=false`，未保存，监督强制回收并退出 1。现存回执无法区分创建后与构造属性修改后的选区，未证明实际选中的是新段。

后续候选在这两个阶段分别诊断 `after-create`、`after-conversion`。若选择非空，要求仅有一个标记为 0 的草图段，并复核原生归属、点、几何和持久引用解析后的双向身份。只对该项执行一次 `DeSelect2`，检查返回状态及空选择。任何替换、身份不确定或残留选区均报告失败。


## 第二轮 Windows 记录及同戳边界

在选择修复后的公开 SDK 验证中，构造线创建和两次属性转换成功，更新戳依次为 140、142、144、146。旧段 ID 按预期返回 `SketchElementStale`。随后新增圆弧，原生记录包含一次 `CreateArc`、定向取消选择、退出草图和 `EditRebuild3`，但文档更新戳仍为 146，`modified=true`。此次拒绝发生在重建后完整快照之前，未证明圆弧最终保留，未保存或重开。

后续候选对同戳且修改标记为真的情况先读回完整快照，记录段数、约束状态、非目标段核验结果和引用轮换情况。即使单个草图内几何变化可证，文档级更新戳仍无法使其他操作的旧计划和凭据统一失效，故本轮仍拒绝同戳成功，不返回新 ID。遇到此类拒绝应停止原计划并复核现场，不能用旧票继续写入。


## 第三轮 Windows 记录和单次强制重建候选

第三轮在新件上确认普通重建后更新戳 146 → 146、修改标志为真，草图从两段增至三段，原两段、持久身份和局部引用轮换均通过。仍按原规则拒绝，未发出新段引用。

新候选在普通重建成功、同戳且上述核验全部通过时，限定追加一次 `ForceRebuild3(False)`。要求只有目标零件打开、选择为空、无活动编辑、外部依赖或链接控制。必须重新核验文档、租约、配置、特征树、草图状态、几何与持久引用，并取得严格递增的更新戳，才能返回新引用。操作不会再次写入草图或保存文件。

强制重建路径额外报告 `ordinary_update_stamp`、`force_rebuild_attempted` 和 `force_rebuilt`。后者只代表该原生调用返回真，最终结果仍取决于重建后的完整复核。若更新戳仍未递增，保留拒绝结果。单次强制重建候选仅已做便携测试，尚待 Windows 验证。
