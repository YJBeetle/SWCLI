# 同心导向下的距离配合驱动

开发版提供单次真实配合求解。调用方可以分步驱动同一装配，每一步都修改内存中的距离配合，调用一次 `ModifyDefinition` 和一次 `EditRebuild3`，成功后由调用方显式保存。另一个入口 `assembly.scan-solids` 仅对临时实体采样。两类结果均不能证明连续运动无干涉。

## 调用条件

保持活动装配已保存、可写、干净、单配置、无选区、无编辑或活动命令。源零件需已保存、干净、只读。仅支持同一源件的两个顶层解析实例，一固定一浮动，每件一个实体，至多 64 个平面或圆柱面。两个端点须对应同一源平面，法向同向。只接受未翻转、非高级的固定距离配合。

允许单独驱动距离配合，也允许额外一个同向且未锁定旋转的同心配合。创建组合时先建距离配合，保存并重新取 `assembly.mates.targets`，再用 `assembly.mates.create` 的 `kind=concentric` 选择同一源圆柱的两个实例面。圆柱轴须垂直于距离平面。同心求解后，原有距离配合、端点和有符号间距都要保持。保存并重新读取目标。

```shell
swcli --session SESSION assembly mates edit DISTANCE_ID --snapshot-id SNAPSHOT \
  --expected-distance-mm 13.25 --distance-mm 21.625 --guide-mate-id GUIDE_ID \
  --document DOC --lease LEASE --if-update-stamp STAMP --json
```

SDK 使用 `client.assembly.mates.edit`，MCP 使用 `execute` 和 `assembly.mates.edit`。同一快照提供 `mate_id`、`snapshot_id` 和可选的 `guide_mate_id`。存在导向时必须显式传导向 ID。传入 `expected_distance_mm` 和 `distance_mm`，均限 0.1–100 mm，差值须超过两倍求解容差（2×10⁻⁵ mm）。省略旧值保留原单配合 7.5→10 mm 模式。两种距离模式都不能同时更换端点。

写前核对租约、更新戳、快照、定义端点、平面间距、同心轴及原生引用。设置距离前消耗快照，失败时保留 `mutation`，不自动重试、回滚或保存。重建后重新解析原配合、组件与端点，检查完整特征健康，固定件位姿、浮动件方向和切向位置均不得变化。成功回执 `distance_edit` 给出前后有符号间距，`drive` 含原快照、目标与预期值、根坐标系下固定面外法向 `root_normal` 和实测浮动件平移 `translation_mm`。有导向时同时返回 `previous_guide` 和 `guide`。下一步须显式保存和获取新快照、新 ID。

## Windows 专项，待实测

在独占受监督的 Windows x64 SOLIDWORKS 2025 SP5 上将 `scripts/ci/verify_mechanism_130.py` 与 `verify_mate_solve_sdk.py` 放在同一导入目录。调用 `run(mode, endpoint, base, record)`。记录每次 SDK 请求、原始响应、两组件矩阵、根坐标平面点及间距。控制端另核对真实进程身份、退出状态和原始日志。

1. `write` 使用空目录和默认模板，通过 SDK 自建直径 8 mm、长 10 mm 的圆柱及双实例装配。创建 13.25 mm 距离配合后，先尝试 `alignment="anti-aligned"`，要求返回 `UnsupportedAssemblyMateScope` 且三个修改标志为假。复核快照不变后，以同一快照指定 `alignment="aligned"` 创建同向导向。错误旧值也必须在写前拒绝，重新读到的目标保持不变。随后依次改为 21.625、16.75 和 13.25 mm，逐步保存并测量。回程要求初末两姿态和配合端点一致。
2. 控制端核验最后记录的三个 SHA-256，将同字节的 `solve.SLDPRT`、`slider.SLDASM`、`mechanism.json` 复制到独立目录，在新 CAD 和新 daemon 中运行 `read`。按实际只读、解析状态、源件路径、两配合、平移和间距核对最终姿态，关闭后复核文件摘要。中间姿态仅在写入会话内验证。
3. 首错即停，保留可能已写的状态和监督清场记录。便携测试覆盖柱轴错误、导向丢失、替换、求解偏移、旧快照和回执伪造。CLI 与 MCP 仅做参数及回执测试。没有验收反向同心作为导向、任意连杆、齿轮传动、剩余自由度或跨进程原引用身份。


[独立反向同心](concentric-alignment.md)仅可在空配合组创建。它的 `concentric_reference` 只用于重开核对，不能作为距离驱动的 `guide_mate_id`。两个验收脚本共享默认圆柱制样代码，写入目录必须分开。反向同心读端保留原路径，距离驱动读端使用副本。
