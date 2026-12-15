# D9 工程图单边水平尺寸

## 产品入口

`drawing.dimension.preflight` 只观察当前工程图、模型边、可见性和投影。它可检查只读工程图，不生成写入票据。调用 `drawing.dimension.create` 时，worker 会重新验证整套上下文。

创建要求 SOLIDWORKS 2025 SP5 的独占隐藏宿主、干净可写的单页 A4 横向图、唯一前视图及已只读打开的零件。图纸和视图比例均为 2:1，视图位置为 (148.5, 130) mm。模型直边端点按顺序为 (−5, −3, 3)、(5, −3, 3) mm，对应视图端点 (138.5, 124, 3)、(158.5, 124, 3) mm。插入点固定为 (137, 91) mm。坐标仅作限制，不能替代实体身份和可见性核对。

**运行期间会临时关闭全局尺寸输入提示并恢复、读回原值。** 启动前须独占 SOLIDWORKS。恢复异常会在 `cleanup_errors` 中报告，worker 停止接单。如果进程异常终止，使用桌面前应检查设置。只选择目标边一次，核对视图、选中实体和反向模型映射，再次检查租约和更新戳后调用一次 AddHorizontalDimension2。返回成功要求实际尺寸为 10 mm、无数值覆盖、注解唯一附着于原模型边、源件和磁盘文件未变。图纸保持修改状态，不自动保存。发生错误时核对 mutation，未知写入不得直接重试。

成功回执中的 `observation` 描述写入前现场，`document` 为操作后的状态。实测图纸更新戳可能不变，应同时核对 modified 和附着证据。`attached=true` 是当前附着证明。保留的 ready、native_verified、association_verified 和 blockers 表示完整资格仍未授予，包括干扰边和独立重开后的动态关联。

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

准备好可写副本后，将 `preflight` 换为 `create` 即发起真实写入。SDK 使用 `Client(...).drawing.dimension.create(...)`，MCP 使用 `execute` 并指定相同操作名。仅选择一种入口执行。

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
- 共享实例拒绝创建，选择后租约失效时停止写入并恢复提示；预检不调用 CommandInProgress setter、不丢弃现有生成件记录。

复跑：

```sh
PYTHONPATH=src:tests python -B -m unittest test_drawing_dimension test_drawing_dimension_worker test_drawing_dimension_trial -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -IB scripts/ci/verify-sdk-types.py
```

使用 CI 同范围 `mypy>=1.15,<2`；更高大版本可能不再接受 SDK 的 Python 3.9 检查目标。所有本地结果都不是原生机制验证。

## Windows 原生证据

公开 SDK 在独占 x64 Windows 上对新副本创建成功，原提示由开启临时关闭再恢复，附着核对通过，关闭时丢弃临时改动，不保存。私有对照另验证了模型宽度 10 → 12 mm 以及前视图水平移动 1 mm 时的标注跟随。未验证保存重开后的关联或干扰边。

[三入口预检脚本](../../scripts/ci/verify-drawing-dimension-candidate.py)仅在已准备好文档和边句柄的隐藏宿主上对照 CLI、SDK、MCP DaemonBridge 的只读结果。它不发送创建请求。调用示例如下。

```powershell
python -IB scripts/ci/verify-drawing-dimension-candidate.py --request D9-request.json --output D9-evidence-new --endpoint 127.0.0.1:18495 --product-sha <完整提交号>
```

请求文件包含 session_id、document_id、expected_update_stamp、lease_id、parameters。实际 SDK 写入的原始证据索引见[进度记录](../status.md)。
