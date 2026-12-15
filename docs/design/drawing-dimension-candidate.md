# D9：模型关联工程图尺寸候选（1214）

**部分产品实现，原生创建仍阻塞。** 本分支不是“关联尺寸已可创建”的交付，也不是上一轮离线 JSON 判据的重打包。新增代码进入实际 operation catalog、resident worker、CLI、生成式 Python SDK 和 MCP bridge；提供可执行的原生上下文只读预检与不可绕过的创建拒绝。尚无经过复核的原生校准，不能把未知 COM 行为猜成可写能力。

基线：`bfa9cc751798550769ff2d7ce00f8577a193b92a`；候选分支 `codex/astra-d9-1214`。原生调度、证据复核、整合与唯一清理由 Codex 负责。本轮不触及 Windows/SSH/VM/CAD，不修改工作流、不合并、不发布、不清理。

## 产品入口

| 入口 | 实际行为 | 不代表什么 |
| --- | --- | --- |
| `drawing.dimension.preflight` | 只读核对当前工程图、唯一前向独立视图、源零件、配置、注册模型直边、唯一可见边及双向映射、文件摘要及重复观察 | 不验证尺寸存在、文字位置、附着、动态关联或重开；不发写票据 |
| `drawing.dimension.create` | 在 worker 的宿主探测、命令状态 setter、生成件记录器之前返回 `DrawingDimensionCalibrationRequired` | 不调用 SelectEntity/AddHorizontalDimension2；不支持用参数/环境变量/合成证据解锁 |

预检 `ok=true` **只表示该次上下文观察完成**。返回固定 `ready=false`、`native_verified=false`、`association_verified=false` 和五项 blockers。创建始终 `ok=false`。所有正常 D9 结果的 mutation 三字段均为 false；失败不发布部分 observation。通用文档/租约/更新戳守卫可直接返回无 result 的协议错误，不能捏造已执行的预检。

### 请求合同

两项操作都要求显式 `document_id`、非负整数 `expected_update_stamp`、精确 `lease_id`，以及以下参数：

- `source_document_id`、`source_update_stamp`：本 worker 中源零件及其当前更新戳，不得与工程图相同。
- `entity_id`：通过已有 `entity.list --kind edge` 明确发现的源件短句柄；不得用尺寸名、路径、几何坐标或显示文字代替。只读重开需显式重新发现；不复活旧短句柄。
- `sheet`、`view`、`configuration`：精确非空标签，用于核对已枚举的对象，不按相似名字兜底。
- `x_mm`、`y_mm`：请求的文字插入点，严格位于横向 A4 内；产品明确除以 1000，返回米。**不是 Annotation.GetPosition 的文字框左上角**。

CLI 示例（ID/戳均须替换为当前会话真实值）：

```sh
swcli --session d9-trial drawing dimension preflight d-123456 \
  --document d-654321 --if-update-stamp 7 --lease l-123456789abc \
  --source-update-stamp 5 --entity-id e-123456 --configuration Default \
  --sheet Sheet1 --view Front --x-mm 137 --y-mm 91 --json
```

将 `preflight` 换为 `create` 应得到明确拒绝，CLI 退出 1；并非原生创建尝试失败。SDK 为 `Client(...).drawing.dimension.preflight(...)` / `.create(...)`；MCP 为既有 `execute`，operation 使用同名字符串。三路都验证成功和失败回执、request ID、会话/文档/源件/参数绑定，拒绝伪造成功、错视图和错误单位回执。

创建门槛优先于文档动态查验：即便形状正确但实际不存在的上下文，也只会收到校准缺失拒绝；不能将拒绝理解为当前 lease 或 entity 有效。真正核查应调用 preflight。未来开放创建必须新增原生适配器、一次性全链票据及写前/写后检查，**不能删掉门槛即上线**。

## 预检的有限范围

- daemon-owned、hidden、33.5.0 宿主，恰好当前工程图和一个源零件。版本相同不是 D9 校准通过。
- 已保存、清洁、已重建、resolved 的单配置零件，源件实际只读；工程图可只读或可写，但预检不写入。
- 单图纸、横向 A4、无图纸格式/标题块、无 OLE/图片/表格/注解/草图实体；选择为空，非草图/图纸格式编辑。
- 单独立、无对齐/父子依赖/锁定、已加载的模型视图；源文档原生身份和配置必须相同。
- 使用现有完整单实体边观察器（至多 64 边），同时核旧短句柄、旧 persist reference 的 OK+非 NULL 解析、当前 native IsSame 与完整拓扑中的唯一成员。等长或同位新边不等于原边。
- 仅当前模型 X 方向、Sense=true 的非零直边是候选。端点来自已有 `native-edge-parameter-data`，仅规范化毫米到米，不新增“真实尺寸值”声明。
- 保存原始 16 元 `ModelToViewTransform.ArrayData`，标记 `uninterpreted-native-array`；沿用既有前向旋转筛选，但**不按 4×4 解读、不把 View.Position 当平移、不叠乘图纸/视图比例**。可见性单独核对唯一可见组件的模型、视图可见边集合中唯一的对应实体和反向返回的原模型边。隐线或重复匹配均拒绝。
- 通过原生 MathPoint.MultiplyTransform 取得两个模型端点的视图坐标，按原顺序以米返回 target_view_points_m，保留原生 Z，不用作标注文字位置。拒绝无效坐标、投影退化和非水平投影。
- dimension_input_prompt_enabled 记录当前尺寸输入提示开关。开启时仍可完成只读观察。该字段不能授权创建，预检不会改设置。两次读取的坐标和开关必须一致。
- 比较两次完整目标观察、多次上下文及 sheet/view 的原生身份，并对源/图纸的内容和文件身份复核；最终再次核租约。文件门槛沿用既有本地普通单链接、非 reparse、至多 8 MiB 的指纹工具。

预检不选择、不激活、不清空用户选择、不重建、不保存、不创建/删除/重试尺寸，也不消费既有右视图/装配体生成件记录。既有右视图操作的零注解保护保持不变。

## 负控与测试边界

新增便携测试实际执行产品 dispatcher、typed CLI、SDK、MCP bridge、resident worker（COM 全为模拟对象），包含：

- 错文档/源/配置/图纸/视图/边，源戳漂移，旧句柄退休，同位等长替代边、重复目标、原生解析 NULL/非零/布尔/未写状态。
- 占用选择、用户编辑、源件可写、只读状态未知、Detailing、unresolved、依赖视图、同文案 Note/纸面尺寸/游离尺寸的保守拒绝（任何已有注解即拒绝，不假装已分类其语义）。
- 非有限数、bool 冒充数值、错误坐标系、Sense 未校准、非水平边、原生视图身份变化但戳不变、文件内容漂移、最终读期间租约过期。
- fake ready/native_verified/association_verified、跨请求回执、双比例/毫米误回、伪造写票据和 calibration 参数。
- worker 创建拒绝先于探测和 CommandInProgress；预检不调用 CommandInProgress setter、不丢弃现有生成件记录。

复跑：

```sh
PYTHONPATH=src:tests python -B -m unittest test_drawing_dimension test_drawing_dimension_worker test_drawing_dimension_trial -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -IB scripts/ci/verify-sdk-types.py
```

使用 CI 同范围 `mypy>=1.15,<2`；更高大版本可能不再接受 SDK 的 Python 3.9 检查目标。所有本地结果都不是原生机制验证。

## Windows 专项（已编写，未运行）

入口：[verify-drawing-dimension-candidate.py](../../scripts/ci/verify-drawing-dimension-candidate.py)。只能由协调者在已准备好且专用的 Windows 隐藏 daemon 上执行；脚本不启动/附加/退出 CAD，不开关文档，不获取/释放租约，不准备/修改源件，不修改工作流。

协调者先安装固定候选 wheel，独立核对产品 SHA、安装内容和 wheel 摘要，准备唯一前向视图及源零件，在同会话明确发现源边，取得绘图租约。既有 `drawing.view.insert` 只创建右视图，不能假称它已经提供此前向视图夹具。如何生成 D9 原生夹具仍由 G0 专项决定。

请求文件仅含 `session_id/document_id/expected_update_stamp/lease_id/parameters`；parameters 与上文一致。重复键、NaN/Inf、未知顶层字段与超大输入拒绝。endpoint 使用既有 `HOST:PORT` 格式，不带 `tcp://`；示例中的 `$candidateSha` 由协调者设置为待验收的完整 40 位 SHA：

```powershell
python -IB scripts/ci/verify-drawing-dimension-candidate.py --request D9-request.json --output D9-evidence-new --endpoint 127.0.0.1:18495 --product-sha $candidateSha
```

输出目录必须不存在，父目录须已存在；不覆盖失败原件。CLI 子进程显式 `-X utf8`，stdout/stderr 按原始字节先落盘再解析，超时保留半截输出、标记 outcome_unknown 并立即停止验证（不重试、不启动下一路）。脚本依次通过实际 CLI 子进程、SDK、MCP DaemonBridge 执行 `preflight → create拒绝 → preflight`，对所有预检上下文和源/图纸摘要逐项一致比较。这里的 MCP 是产品 bridge，不宣称已验证 MCP stdio 握手。任一步失败即停，不重试修复。

退出 0 仅表示 `candidate-guards-pass/native-association-blocked`。报告始终 `native_verified=false/full_acceptance_eligible=false`；记录声明的 product SHA（`installation_sha_verified=false`）、已安装三个核心模块摘要、包版本、OS/Python、三路原始结果和 CLI 退出码。CAD 退出码/强退状态保留 null，由生命周期拥有者补原件，不能用 Python 退出 0 冒充 CAD 自然退出。

## 尚未实现/尚未验证

仍需 G0 冻结真实 selection mark/count/type/view、实际尺寸类型/参考语义/配置参数、完整附着、文字和值覆盖排除、原生变换与文字原点、持久谱系。之后才实现创建适配器、独立快照/一次性写票据、可能部分写入与首错/清理错分离；再分别证明创建、移图、源边 40→50、等长干扰边 40→60、独立只读重开和 CLI/SDK/MCP 原生完整链路。

本候选没有将旧离线合同的合成 ID、纸面位置、IsSame 自述或退出记录复制为原生证据；没有公开任意 COM/eval 后门，也没有增加菜单覆盖计数。普通 CI 通过也不解除上述阻塞。
