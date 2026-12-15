# J23 距离配合改值候选

2026-12-15，dd9adb1f 在 Windows ARM64 客体上通过 SDK 将同源双实例距离配合从 7.5 改至 10 mm，并保存。私有脚本在关闭前误取文档字段，写入任务退出 1，测试 CAD 和 daemon 强制清理。独立只读重开确认原端点位置、同侧间距、求解值与两个实例的位姿，读端自然退出 0。跨进程持久引用身份、自由度、CLI 与 MCP 仍待核验。
基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，候选分支 `codex/astra-j23-1214`。
本候选不扩大菜单创建覆盖。

## 三路入口

复用 `assembly.mates.edit`，保留原先 coincident/concentric 换面模式。两种模式互斥：

- 旧模式：必须同时给 `fixed_face_index`、`floating_face_index`，不接受 `distance_mm`。
- 新模式：只给 `distance_mm=10`，绝不允许任意一个面索引，端点必须保持原样。
- 两种模式都需要当前 `assembly.mates.targets` 返回的 `snapshot_id`、`mate_id`，以及同一 session/document/live lease/update stamp。

```shell
swcli --session SESSION assembly mates targets --document DOC --if-update-stamp STAMP --lease LEASE --json
swcli --session SESSION assembly mates edit MATE_ID --snapshot-id SNAPSHOT --distance-mm 10 \
  --document DOC --if-update-stamp STAMP --lease LEASE --json
```

```python
client.assembly.mates.edit(
    snapshot_id=snapshot, mate_id=mate_id, distance_mm=10,
    document_id=document, expected_update_stamp=stamp, lease_id=lease,
)
```

MCP `execute` 使用 operation=`assembly.mates.edit`，parameters 只含 `snapshot_id`、`mate_id`、`distance_mm`，同一请求外层携带 document/stamp/lease。
SDK 本地和 daemon 共用运行时参数校验；MCP 将请求交给 daemon 校验。schema 条件与运行时早拒绝同时保留，不能只依赖 schema `const`/`allOf`。

## 受限原生路径

1. 仅原有 SP5 `33.5.0` 原生 Windows gate；已激活、已保存、干净、可写的单配置装配，空选择，无命令/草图/组件编辑。源件实际 readonly/clean/resolved。
2. 恰好两个不同顶层实例：一固定一浮动，**同一个原生源 PRT、相同配置和原始平面**；一实体，完整平面/圆柱面清单。不能用同路径、同形状或名字代替源和实例身份。
3. 唯一普通 `MateDistanceDim`，aligned，非 advanced、非 flip，初值和独立几何均为 7.5 mm。使用 outward normal 计算有符号间距；允许初始正侧或负侧，但法向必须同向，改后不得反侧。
4. 读取官方 `IDistanceMateFeatureData`；逐一检查原 `EntitiesToMate`、原生 owner、alignment/advanced/flip。原定义端点顺序可正反，但不重写 EntitiesToMate。
5. 捕获原 mate、两 component、两 assembly-context face 的持久引用；在 setter 前和求解后解析**原始引用**，要求原生整数 status=0、非 NULL 和双向唯一 IsSame。新 census 自己能自洽不等于旧对象还在。
6. 重核 snapshot、lease、上下文后消费 generation；**先标记 attempted/may_have_changed，再调用一次 Distance setter（0.010 m）**，一次原 feature `ModifyDefinition(data, document, null dispatch)`，一次 `EditRebuild3`。不自动重试、Create/Delete/Select、SetTransform、ForceRebuild 或保存。
7. ModifyDefinition true 不是成功判据。完整 mate tree/feature inventory、原组件/源/固定姿态、源面、原端点、typed 定义、signed gap、dirty/new stamp、根诊断都须复核。浮动件只准沿固定面原法向平移到新间距：完整 Transform2 与该预期差不超过 1e-10（平移单位 m），任何额外切向漂移或旋转均拒绝；这是一次姿态观测，不是 DOF 探针或锁定其他自由方向。全部特征 GetErrorCode2 必须严格整数 0，warning 输出必须明确 false；未写输出、布尔冒充错误码均拒绝。
8. 失败保留首错、`cleanup_errors` 和 `mutation`；setter 抛错也视为可能写入。旧 snapshot 已消费。成功产物再次取 fresh snapshot 仍因初值已为 10 mm 拒绝。不是跨任意外部编辑的永久一次性锁。

返回 `scope=active-assembly-distance-7.5-to-10-candidate-v1`，附 `distance_edit.before_signed_gap_mm/after_signed_gap_mm`。
`native_acceptance_proven`、`dof_verified`、`persistence_verified` 都严格为 false。
这些字段不是失败标志：操作可完成受限运行时复核，但不能自行认证外部原生验收、DOF 或保存重开。
其他 edit/delete 结果不能借用此证据或 scope。

## 实际验证与证据边界

便携测试使用明确标识的 COM doubles，覆盖实际 daemon 产品路径、CLI 映射、生成 SDK、MCP 透传、原始引用、同形异源、翻侧伪正例、上下文过期、setter/Modify/rebuild 故障及结果伪造。Windows 专项驱动和 trace 审计也有离线反控。它们不运行 Windows/CAD，不证明 COM 封送、原生解算或持久化。

原 1213 离线包的 DOF 六轴双向探针仍是未校准协议；不得填理论矩阵当实测，不调用未证明存在的 DOF 方法。本候选不返回“完全约束”或“实测三个自由度”。

## Windows 专项入口（仅由协调者另行安排）

脚本：`scripts/ci/verify-assembly-distance-edit.py`。它只连接协调者已准备好的 loopback daemon，不启动/附加/停止 CAD，不生成样件，不自动关文件、不回收 lease，也不修改工作流。

每路 CLI/SDK/MCP 使用独立 writer 宿主及独立样件副本。协调者先核定 API/TLB、样件 normal 方向、原引用稳定性、完整特征健康 warning 输出、进程所有权和包身份；任一未知行为拒绝，不降低条件迁就结果。

协调者以 installed-wheel Windows venv 的 `python -I -B` 运行，grant JSON 必须显式包含：

- `authorized: true`；`write_authorized: true/false`（分别对应 writer/reader）；`phase: writer/reader`；`route: cli/sdk/mcp`。
- `product_sha`（完整候选 SHA）、`wheel`（绝对路径）、`wheel_sha256`。脚本逐字节比对 installed package 和 wheel；SHA 与 Git 源码对应关系仍须协调者独立核实。
- `endpoint: 127.0.0.1:端口`、`session_id`、`document_id`、`expected_update_stamp`，writer 另给现有 `lease_id`。
- `isolated_root`、位于其下的 `assembly` 和 `source` 绝对路径、各自 `assembly_sha256/source_sha256`。writer 装配是干净可写副本，source 是实际 readonly；reader 使用精确保存输出，实际 readonly/clean。
- reader 另给 `writer_report` 和 `writer_report_sha256`，使用不同的 session/document，匹配 route、product 和 wheel。

```shell
python -I -B scripts/ci/verify-assembly-distance-edit.py --grant writer-grant.json --output NEW_WRITER_DIR
python -I -B scripts/ci/verify-assembly-distance-edit.py --grant reader-grant.json --output NEW_READER_DIR
python -I -B scripts/ci/verify-assembly-distance-edit.py --audit-report NEW_WRITER_DIR/report.json \
  --native-trace daemon.stderr --output NEW_AUDIT.json
```

输出目录必须未存在并位于 isolated_root 内；原件写入均使用排他创建，不覆盖。MCP 通过实际 stdio frontend 调用；保留其返回和清理错误。

writer 流程：targets → 错戳/错 mate/旧 snapshot 负控 → 单次 edit → 确认文件未隐式保存 → dirty 旧 snapshot 拒绝 → 显式 Save3 真/整数0/整数0 → saved 旧 snapshot 和 fresh snapshot 重复拒绝。失败不自动保存/修复/重试，原始 request/result、CLI stdout/stderr/exit 或 SDK/MCP wire/presentation 均留存。

reader 流程：由协调者先自然关闭 writer、另起独立 reader 并实际只读打开；脚本重新 list 和 readonly face census，核定义、同侧距离、保存位姿和文件 SHA。**新 session/document 不证明新 CAD 进程，名称/索引相同不证明重开仍是原对象。** 原始持久引用跨新进程重解、旧短句柄拒绝、DOF 校准、实际宿主退出码与未强退均须协调者另补。

trace 审计要求每个 writer 恰好一个 setter、ModifyDefinition、rebuild、显式 save，顺序正确；负控/reader 中任一写入、补救、激活都拒绝。审计通过也只标为 `trace_contract_pass`，不是原生通过；原 trace 的真实性、完整性及 wire 绑定仍需复核。

## 接手验收清单

- [ ] 固定三路产品/脚本 SHA、wheel 摘要及安装文件；原生版本/架构/TLB/只读原件完整。
- [ ] 三路独立的 writer 和 reader，配合/组件/面完整持久引用链与替身反控。
- [ ] 符号距离不翻側，同源双实例不能互换，固定件不动，自由方向不被假定锁定。
- [ ] DOF 原生六轴双向协议和容差校准；不得只用 constrained status 推导 DOF 数目。
- [ ] 完整真实保存、独立只读重开、旧句柄拒绝、所有进程自然退出与首错/清理错。
- [ ] 普通 CI 与便携全量回归；原生 skipped 不计通过。

开发复跑：`PYTHONPATH=src:tests python -B -m unittest test_assembly_distance_edit test_assembly_distance_edit_driver`；全量与 SDK 类型命令见 [status](../status.md)。
