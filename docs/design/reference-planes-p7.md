# P7 · 偏置基准面与圆草图

2026-12-14，固定 Top 沿 +Y 偏置 30 mm、原点半径 5 mm 的两个独立圆草图已在 Windows ARM64 来宾、x64 SOLIDWORKS 2025 SP5 通过原生专项。[CLI 与 MCP 提交](https://github.com/YJBeetle/SWCLI/actions/runs/49182998946) 4284a664 已合入主线。[SDK 提交](https://github.com/YJBeetle/SWCLI/actions/runs/49182013424) 78af50a1 与其产品源码相同，后续仅修改 CLI 验收脚本及测试。

## 原生专项记录

三路共用 wheel，SHA-256 为 `a6bb5217711e63a4c0366ebc0681d75144b824a5f646f5209046a84512e9e25b`。每路写入 30 条、独立只读重开 22 条操作记录。新宿主拒绝旧特征短 ID，解析写入端原始持久引用，复核两个不同草图依附同一基准面，并拒绝只读写入。保存件与清单摘要一致，CAD、daemon、worker、启动器及任务退出码均为 0，无强制终止。

MCP 原生范围为进程内 DaemonBridge。另用模拟 daemon 和 SDK 原件通过真实 stdio 重放 10 个成功调用，覆盖六个操作。该重放未连接 CAD。

| 入口与阶段 | 原始 ZIP SHA-256 |
| --- | --- |
| SDK 写入 | `526ccff48762e18d2d6650da3b11fcf895655ebd7299691bdcbe3dd110ce5dd3` |
| SDK 重开 | `f91f83d65f6cfa6a32a3610c65822296e3921d1f70b2ebd1f96a6212b57a0756` |
| CLI 写入 | `41aa79581a0694ba3e9de1612e0dd4dd3f9415057a13eb750c82a92b154b32e2` |
| CLI 重开 | `f4094d7bcd839a303d22330ddcc9eb9e73b0b43ba55324fc68ca27f346521911` |
| MCP 写入 | `8e74d03a9f23153bd9e506178412447e6d1b476c79675fcdd3f1d4163a724759` |
| MCP 重开 | `64256b3314ae61655d98db3323243697d9adfd9cb71b04cda34dd0531cc88e71` |

## 证据边界

- 基线 `docs/status.md` 的 P7 私有观察只证明了 Top 沿 +Y 偏置 30 mm、放样与保存、只读新进程解析旧引用这一条试验路径；同时存在选择访问与读取清场问题。不能据此宣称公开入口、任意距离、任意面或无损读取已通过。
- 旧放样材料 `docs/evidence/loft-equal-sections-windows-20261201.json` 覆盖 Top 与偏置面上的原点半径 5 mm 圆。旧文档/合成验收不扩展为本候选的产品验收。
- 依据 `InsertRefPlane` 距离约束 API，候选只调用 `InsertRefPlane(8, 0.03, 0, 0.0, 0, 0.0)` 一次。**8 只作为唯一候选约束掩码，不开放用户枚举**。不使用旧 `CreatePlaneAtOffset3`；不使用一般 `Distance` 属性冒充约束式面的 `AngleOrDistance`。
- 仅在写后核验时调用 `AccessSelections` 并释放。只读与写前检查直接读取定义，缺少源面身份时拒绝，禁止回退到选择回滚。
- `Constraint(index)`、`Reference(index)`、`ReversedReferenceDirection(index)` 已在上述固定样件验证。返回未知类型、非预期值、无法释放或读取改变更新戳/dirty 状态均失败关闭。不为适配假对象而添加真实宿主回退。
- 从未把 IFeature 与 IRefPlane 的 `IsSame` 非 1 值视为成功。几何只是验收，不作为身份回退。先核对双向特征身份，定义引用双向均不匹配时才按 IRefPlane 层复核；持久化仅使用 **IFeature 层**，解析必须仍是 RefPlane 类型的 IFeature 并属于目标文档。

## 公开合同

| 操作 | 参数 | 上下文与边界 |
| --- | --- | --- |
| `plane.offset` | `base_plane="top"`, `distance_mm=30` | 显式文档 ID、更新戳、写租约；Windows 33.5.0；空零件、单配置、无活动编辑/命令/选择；恰好三个标准面，只创建一个偏置面 |
| `plane.inspect` | `feature_id` | 精确文档内句柄；第四个面必须为 Top +Y 30 mm；读定义、基面引用和完整变换 |
| `plane.reference-create` | `feature_id` | 上述条件 + 已保存且未修改；生成保存快照引用，不自动保存 |
| `plane.reference-resolve` | `reference` | 只读、resolved、已保存且未修改；同一路径、文件字节摘要与配置；解析原始旧 token 并发新会话句柄 |
| `sketch.circle-on-plane` | `feature_id`, `radius_mm=5` | 写租约及更新戳；复用精确偏置面；只建局部原点圆，不开放中心、任意半径或其他草图形状 |
| `sketch.plane-inspect` | `feature_id`, `sketch_id` | 精确绑定双方身份；未吸收的单圆草图；核实支撑 IRefPlane 与 model-to-sketch 变换 |

全部操作要求显式文档 ID 与非负整数更新戳，不隐式激活文档。写入在即将调用原生前再次核对租约、更新戳、前台文档、编辑状态和选择对象。读取没有写权限；重开解析不会获得编辑授权。`plane.reference-resolve` 拒绝可写文档，`sketch.circle-on-plane` 拒绝只读文档。

CLI 的 `plane` 子命令与操作名称对应；草图子命令是 `sketch circle-on-plane`、`sketch plane-inspect`。SDK 自动生成 `client.plane.offset/inspect/reference_create/reference_resolve` 和 `client.sketch.circle_on_plane/plane_inspect`。MCP 使用现有 `execute` 和 `capabilities`，不新增第二套进程/连接模型。P7 非法 MCP 参数在运输前拒绝。

示意 CLI（ID、stamp、lease 必须来自同一个真实会话的上一条成功回执，不可复制示例值）：

```text
swcli plane offset --base-plane top --distance-mm 30 --document <id> --if-update-stamp <stamp> --lease <lease> --json
swcli sketch circle-on-plane <feature-id> --radius-mm 5 --document <id> --if-update-stamp <stamp> --lease <lease> --json
swcli plane reference-create <feature-id> --document <id> --if-update-stamp <stamp> --json
swcli plane reference-resolve <original-token> --document <new-id> --if-update-stamp <new-stamp> --json
```

## 持久身份与保存重开

`swplane1.` 是独立命名空间，不进入只支持 face/edge/vertex 的 `entity.reference-*`。token 为严格、有限长、无重复键的 JSON/base64url 包封，字段为版本、固定范围、规范化保存路径、文件 SHA-256、配置、基面与偏置面 IFeature 的原生字节引用。

生成时：

1. 文件已经保存、未修改、常规文件，读取摘要前后文件大小、mtime、inode 一致。
2. 基面与偏置面逐个 `GetPersistReference3`，立即用原始字节 `GetObjectByPersistReference3`，状态必须为整数 0，双向原生身份比较均为整数 1。
3. 解析对象必须为 RefPlane，必须在当前文档中精确匹配唯一成员。
4. 面约束只能是 `[8, 0, 0]`，首引用必须精确对应唯一标准 Top，另外两引用为空；实际面原点 `[0,0.03,0]` 米，法向 `[0,1,0]`。
5. 再次计算保存摘要并检查状态不变。

重开时：先比较路径、SHA-256、配置，再解析**原始保存 token**；不先重新生成 token、不要求新生成字节与旧字节相同。新会话句柄不与旧句柄进行字符串等同判断。文件重命名、内容变化、另存、配置变化、删除重建、同名同尺寸替代面、错误接口层及原生非零/未知状态都拒绝。token 不签名、不构成安全凭证，也不是修改能力令牌；其完整性由保存快照与原生身份闭环联合验证。

成功返回完整面变换、约束读数、基面身份确认、文档成员确认；草图返回完整 model-to-sketch 变换与支撑确认。对于现有放样消费的 absorbed sketch，P7 目前明确拒绝草图复用/读取，不扩展 `feature.loft` 的窄合同。

## 失败和恢复

- `mutation.attempted` 在进入 `InsertRefPlane` / `InsertSketch` **之前**置真；调用抛错、NULL 或验证失败仍保留 `may_have_changed=true`。
- `creation_returned` 只表示返回了对象/已进入新草图，不表示整体成功。草图可能已创建但圆段未创建，不能重试。
- 首错不被清理错覆盖。释放选择访问、关闭本次创建的草图、恢复 AddToDB 和清除本次拥有的选择都检查结果；不会清空用户预存选择或关闭别人的草图。
- 原生成功但后验失败时尽可能返回已核实的 partial feature/sketch ID；没有自动删除、撤销、重试、保存或关闭。
- daemon 最终序列化/结果合同失败仍保留首错和 mutation/cleanup 回执。未知或脏状态交给协调者复核，不自动扩大容差或绕过访问失败。

## Windows 专项（本次未运行）

脚本 `scripts/ci/verify-reference-planes-public.py` 只连接协调者已启动的 daemon；不会启动/停止 CAD 或 daemon，不派发工作流，不配置偏好，不清理目录。每次输出目录必须全新，所有回执 JSON 独占创建。CAD 进程必须是 Windows 原生、daemon owned、无第二个 SW；脚本拒绝 Wine。普通 CI 不会调用此脚本。

协调者为每一路 `cli/sdk/mcp` 单独执行 writer，关闭其专属宿主后再启动全新宿主执行 reader。脚本会比对 Windows SW PID 不同。文档生命周期动作使用公开 SDK；P7 六个候选操作使用所选公开入口。CLI 经独立 CLI 进程；MCP 经 `DaemonBridge.execute`，不冒充 stdio 通道验收。

```text
python -I scripts/ci/verify-reference-planes-public.py --phase writer --route sdk --endpoint 127.0.0.1:18495 --candidate-sha <tested-sha> --output-dir C:\P7\sdk-writer --template C:\Templates\Part.prtdot
python -I scripts/ci/verify-reference-planes-public.py --phase reader --route sdk --endpoint 127.0.0.1:18495 --candidate-sha <same-sha> --output-dir C:\P7\sdk-reader --manifest C:\P7\sdk-writer\manifest.json
```

writer：空会话→新空零件→负距离与过期戳负控→一个偏置面→同一面两张圆草图→重复偏置拒绝→显式保存→捕获 token→关闭自己创建且已保存的文档。

reader：确认新宿主与空注册表→原文件只读重开→拒绝旧会话 feature ID→用 writer 原 token 解析→通过新草图 ID 验证两张草图支撑→只读写负控→比较文件摘要与未修改状态。reader 留下只读模型供协调者复核；自然退出证据由协调者另行收集，脚本不代称已取得。

必须补齐三路回执、新进程原 token 解析、真实约束式定义读取/释放、草图支撑、文件未变以及双方自然退出 0 才能升级支持声明。若在定义 API/访问阶段失败，应保留全部失败材料，先核实真实返回类型；不得删掉检查来让测试变绿。

## 本地验证与集成

`tests/test_reference_planes.py` 测试产品参数、CLI/SDK/MCP 路由、跨文档句柄、即时租约、活跃文档、草图支撑、未知掩码/距离/接口/身份状态、文件与配置绑定、读取漂移、首错与清理、原 token 重开等。原生对象均为 fake，明确不作为 CAD 证据。

新增独立模块：`reference_planes.py`、`hosts/windows_reference_planes.py`、`daemon/reference_plane_operations.py`。公共文件只有 catalog/handler/parser/schema 与失败回执分派等接线；SDK 两份产物通过既有生成器重建。`docs/status.md`、建模路线和插入菜单已更新。Codex 为唯一整合与清理负责人。
