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

## Windows 专项步骤

在独占受监督的 Windows x64 SOLIDWORKS 2025 SP5 上将 `scripts/ci/verify_mechanism_130.py` 与 `verify_mate_solve_sdk.py` 放在同一导入目录。调用 `run(mode, endpoint, base, record)`。记录每次 SDK 请求、原始响应、两组件矩阵、根坐标平面点及间距。控制端另核对真实进程身份、退出状态和原始日志。

1. `write` 使用空目录和默认模板，通过 SDK 自建直径 8 mm、长 10 mm 的圆柱及双实例装配。创建 13.25 mm 距离配合后，先尝试 `alignment="anti-aligned"`，要求返回 `UnsupportedAssemblyMateScope` 且三个修改标志为假。复核快照不变后，以同一快照指定 `alignment="aligned"` 创建同向导向。错误旧值也必须在写前拒绝，重新读到的目标保持不变。随后依次改为 21.625、16.75 和 13.25 mm，逐步保存并测量。回程要求初末两姿态和配合端点一致。
2. 控制端核验最后记录的三个 SHA-256，将同字节的 `solve.SLDPRT`、`slider.SLDASM`、`mechanism.json` 复制到独立目录，在新 CAD 和新 daemon 中运行 `read`。按实际只读、解析状态、源件路径、两配合、平移和间距核对最终姿态，关闭后复核文件摘要。中间姿态仅在写入会话内验证。
3. 首错即停，保留可能已写的状态和监督清场记录。便携测试覆盖柱轴错误、导向丢失、替换、求解偏移、旧快照和回执伪造。CLI 与 MCP 仅做参数及回执测试。没有验收反向同心作为导向、任意连杆、齿轮传动、剩余自由度或跨进程原引用身份。

[独立反向同心](concentric-alignment.md)仅可在空配合组创建。它的 `concentric_reference` 只用于重开核对，不能作为距离驱动的 `guide_mate_id`。两个验收脚本共享默认圆柱制样代码，写入目录必须分开。反向同心读端保留原路径，距离驱动读端使用副本。

## 公开 SDK 实测结果

Windows 中文版 SOLIDWORKS 2025 SP5（33.5.0），开发提交 `5ed2550cded9798b63804623c68adcade6218665`，含距离驱动 `b8f2e8e6` 和独立反向同心 `2c76d2ae`。写、读两份部署包中的 378 个产品文件及相关验收脚本均与该合并提交逐字节一致。

距离配合创建后更新戳为 145。已有距离时，反向同心请求被拒绝。随后用同一快照创建同向导向，浮动件原点的 X、Y 从 30、10 mm 变为 0、0 mm，有符号间距保持 13.25 mm。首次驱动前故意将预期旧值填为 14.25 mm，也被拒绝。两次均返回 `UnsupportedAssemblyMateScope`，三个修改标志均为假，拒绝前后完整目标快照相同。

| 阶段 | 更新戳 | 有符号间距（mm） | 浮动件根坐标 Z（mm） | 本步 Z 平移（mm） |
| --- | ---: | ---: | ---: | ---: |
| 同向导向创建 | 146 | 13.25 | −18.25 | 0 |
| 第一次改距 | 148 | 21.625 | −26.625 | −8.375 |
| 第二次改距 | 150 | 16.75 | −21.75 | +4.875 |
| 回到起点 | 152 | 13.25 | −18.25 | +3.5 |
| 独立只读重开 | 152 | 13.25 | −18.25 | — |

固定件原点始终为 (0, 0, −5) mm。三次改距中，浮动件的 X、Y 和方向均保持不变。两次创建和三次改距均经显式保存，错误和警告均为 0。读端用独立进程以解析、只读方式打开同字节副本，复核最终两配合的名称、端点、方向和两实例姿态，关闭后文件摘要不变。

写端 42 个 SDK 请求含上述两次预期拒绝，读端 10 个请求均成功，全部响应 ID 与请求对应。两阶段关闭后文档列表为空，业务完成，守护进程停止成功，CAD、工作进程和计划任务均自然退出 0。两份原始归档 CRC 通过。下表均为 SHA-256。

| 对象 | 摘要 |
| --- | --- |
| 写端归档 | `7efe6247078b4d838b069d981b6e90aad172af93ab6698f8b2b48e61a0ad7e1c` |
| 读端归档 | `66e65f7edd40f7c5af395396dedd733277bc44f0be9e2c7c62c6f896e0814558` |
| 姿态清单 | `72ce019aa8990053f8255588513c6aa669c24c3d25f7a2cb9daf3cc863deb4aa` |
| 最终装配 | `f8ab34899c2f9527c10cf1b0950e4a3d67443daeddcb0872b7e9eeea2d54d6ae` |
| 源零件 | `77c6df9d01109d549e55809923dba3e708a953bfe7564cf7a1c591c38d2e6c74` |

仅最终姿态做了跨进程复核。单次编辑回执中的 `native_acceptance_proven`、`dof_verified`、`persistence_verified` 仍为假。此专项未测剩余自由度、连续干涉、跨进程原引用身份、CLI 或 MCP 实机写入。
