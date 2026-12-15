# G19：两条直线的二元垂直约束（产品候选）

## 状态与范围

基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，分支 `codex/astra-g19-1214`。这是可测试产品代码，不是再次提交离线设计，也不是已通过原生验收的功能。公开成功回执始终包含 `native_verified=false`、`full_acceptance_eligible=false`：运行时检查通过不等于 Windows 原生证据闭环。候选不能直接合入或发布。

新增且不替换旧 H/V 操作：

- `sketch.perpendicular-lines`：在活动、未保存、可写、单配置、无实体/特征/选择/编辑/方程/设计表/标注的空白零件上创建标准 Front 草图、两条固定自由斜线，再添加**一个同时绑定两条线的 PERPENDICULAR（类型 8）关系**。必须显式 document、writer lease、CAS 更新戳。只接受 `plane=front`；不接受端点、角度、线 ID、任意草图 ID 或 force。
- `sketch.perpendicular-lines-inspect`：显式 document 与当前 registry 中 sketch ID 的只读重观察，可带 CAS，不带 lease。保存重开必须重新发现 ID。它只确认当前有界图，不证明创建历史、授予写授权或返回续写票据。
- SDK 使用 `client.sketch.perpendicular_lines(...)` / `perpendicular_lines_inspect(...)`，MCP 走已有 `execute` 工具相同操作名及上下文。CLI、SDK、MCP 共用 schemas、daemon owner-STA 处理器与结果交叉校验。
- 仅支持 native Windows AMD64、SOLIDWORKS 33.5.0。没有修改 workflow、扩大平台准入或绕过 native host 策略。

## 三路调用形状

以下只用于已获协调者批准的测试宿主；document/lease/stamp/sketch 均取当前会话实际回执，不复制示例 ID，也不使用 active 别名。创建使用空白未保存 part，检查可用于重新发现的只读 part。

```text
swcli --session <session> sketch perpendicular-lines --plane front --document <document_id> --lease <lease_id> --if-update-stamp <stamp> --json
swcli --session <session> sketch perpendicular-lines-inspect <sketch_id> --document <document_id> --if-update-stamp <stamp> --json
```

```python
made = client.sketch.perpendicular_lines(
    plane="front", document_id=document_id,
    expected_update_stamp=stamp, lease_id=lease_id)
seen = client.sketch.perpendicular_lines_inspect(
    sketch_id=made.result["sketch_id"], document_id=document_id,
    expected_update_stamp=made.result["update_stamp"])
```

MCP `execute` 工具传 `operation="sketch.perpendicular-lines"`、`parameters={"plane":"front"}`，以及相同 session/document/lease/expected_update_stamp 上下文；检查时改为 `operation="sketch.perpendicular-lines-inspect"`、`parameters={"sketch_id":实际ID}` 并去掉 lease。可以通过 schema/catalog 查询当前 daemon 是否包含这两个候选入口，不能假定用户已安装该分支。

## 固定输入与独立验真

单位 mm：A `(2,3,0) -> (12,4,0)`；B `(22,13,0) -> (23,24,0)`。初始既不水平/竖直，也不垂直，不靠绘制已经垂直的坐标制造成功。

1. 精确 standard Front 身份、2D/非派生、单位变换；已有自动求解开启，原有 AddToDB 必须为 false。
2. 新草图内临时 AddToDB=true 创建两条线，finally 恢复并读回 false，**随后**才添加关系。不关闭自动求解，不 Fix、不加 H/V、不改端点、不加角度尺寸，不循环尝试 AddRelation。
3. 种子检查恰好两条非构造直线、四个不同端点；段和点都绑定同一个原生草图。点 census 必须刚好等于四个端点，块/图片/path 为零。任何未知枚举形态都失败，不将 NULL 当作完整 census（仅新空白 sketch 和零关系的有界空集合允许 NULL）。
4. 零初始关系；类型 8 调用只传这两个原生对象。返回非 NULL，唯一枚举关系与返回对象须双向同一。仅当关系包装对象双向明确返回整数 2（不支持比较），改为对返回和枚举两侧分别核验同一唯一关系图，两侧所有直线均须完成下述端点和持久引用证明，不声明包装对象同一。双向 0、异向、布尔及未知结果拒绝。关系必须满足 type=8、未抑制、entity count=2、types=(3,3)。独立读取 `GetEntities` 和 `GetDefinitionEntities2`，都必须无重复地绑定确切的两条 native 直线；直线直比明确双向返回 0 或上述关系包装对象不可比时，须以完整原生身份链核对：两边双向属于同一草图且均为直线；两个端点同序双向同一、交叉双向不同；局部键与完整快照一致；各自非空持久引用解析状态为 0，解析对象与唯一原线双向同一且与另一原线双向不同。两组数组分别构成一一对应。引用字节、坐标或局部 ID 单独相同不构成身份；不支持、非整数、异常或非对称结果均拒绝。
5. swAll=1、swDangling/swOverDefining/swExternal 均为 0，约束状态严格为 2。GetID 仅作当前草图的局部 census；不是持久/全局身份，更不进入写接口。
6. 使用归一化方向点积，残差不大于 1e-8；点有限、非零长度、共面。求解后每个固定端点距原种子不大于 5 mm，角色必须唯一。这个窗口只是**候选拒绝阈值，不是原生求解结果预测**；本地 fixture 中旋转 B 的坐标不是 CAD 证据。
7. 退出草图、重建之后再次检查图、几何、支持平面、干净状态和相同端点；相对求解后观察允许 1e-6 mm。只读检查不改 stamp/dirty/configuration，不把 UI 选择作为对象证明。
8. 用 `GetFirstAnnotation2` 拒绝所有标注（不只可见尺寸），并检查零方程/无设计表；这比只查显示尺寸严格。官方契约列出该方法包含隐藏、抑制、悬空等尺寸。无法读到或未知返回一律失败，绝不凭“没看到尺寸”认证零尺寸。

## 失败、重入、权限

- 前置拒绝报告 `modification_may_have_happened=false`；首次选择/草图变更前保守标记 true，任何后续失败不宣称零写或已回滚。
- native 写/退出/重建前复查活动文档身份、可写、writer lease 和当前 stamp；成功终态回读一致。lease 失效不能继续 AddRelation。
- 失败只尝试恢复自己切换的 AddToDB、自己拥有的 sketch edit 和选择；丢失当前文档/草图所有权时保留现场并记录 cleanup_errors，不关闭他人 edit，不删除已创建 profile。
- 主错误不被 cleanup 错误覆盖；即使创建中途失败，可辨认 profile 也注册 sketch ID 便于人工诊断。该 ID 不产生写权限。
- 新请求的新鲜 stamp 不会绕过“一次创建”：已有 profile 的文档拒绝，绝不再 AddRelation。相同 request_id 仍遵循既有 daemon 通用 replay 语义，不增设本模块重试。
- 重开、重连没有续写入口；任意目标图、旧 ID/lease/session/stamp、H/V 替代、仅坐标垂直而没有二元关系、重复关系、外部/悬空/过定义关系、不完整数组、身份不一致、多余点/图元、失败重建均拒绝。

## 验证与交接

本地只执行 Python/JSON schema/CLI/SDK/MCP/合成 COM fixtures，不接触 CAD。测试文件 `tests/test_perpendicular_lines.py`，其中正例明确是合成解，不填报 native_verified。

Windows 专项在 `scripts/ci/verify-public-perpendicular-lines.py`，详见[运行说明](../../scripts/ci/verify-public-perpendicular-lines.md)。该脚本**未执行、未派发、未接 workflow**。Codex 是唯一原生调度/复核整合/清理负责人。

原生待核实：两种 SAFEARRAY 的实际接口包装和 identity 比较、GetSketchPoints2 是否返回这个严格 endpoint census、自动求解状态与移动方向、点 ID 是否稳定、退出/重建漂移、安装 wheel 与完整 source SHA 对应、保存只读重开几何/关系闭环、零退出码。出现未知行为先保留原始证据并拒绝，不放宽准入“刷绿”。更多复杂原生负控仍须协调者单独审查。

## API 依据（契约，不是运行回执）

- [ISketch 成员](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketch_members.html)
- [ISketchRelationManager.GetRelations](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchRelationManager~GetRelations.html)
- [ISketch.GetSketchPoints2](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketch~GetSketchPoints2.html)
- [IModelDoc2.GetFirstAnnotation2](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDoc2~GetFirstAnnotation2.html)

## 退出草图后的身份检查

工作站 c8527713 退出草图后，枚举线与原线直接双向比较为 0，两者的持久引用都解析到原线。仅在退出草图后或重建后复查已有求解结果时，允许按完整原线身份链核验新枚举对象。要求原局部键、同一草图、端点正反比较、两份持久引用唯一解析到原线且排除另一原线，原对象重新读取的完整快照也必须相同。后续关系数组继续对原线核验。活动草图和独立重开不使用此路径。
