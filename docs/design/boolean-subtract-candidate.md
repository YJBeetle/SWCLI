# B10 多实体布尔差：受守卫的产品候选

## 当前结果与不可越过的边界

**仅允许已验证的固定双盒源件在独占隐藏宿主中创建一次组合切除。** 普通安装不依赖私有目录、环境变量、证据文件或请求开关。面向 CLI、SDK 和 MCP 的 `native_write_enabled` 由 worker 在 prepare 时动态判定。为 false 时不得尝试创建。即使为 true，写前也须重核。结果中的 `native_verified=false` 和 `full_acceptance_eligible=false` 表示尚未授予完整验收资格。

- 唯一支持的源件是保存后的 76130 字节 SLDPRT，SHA-256 为 `0bab7da39e2ea3c3ae061dba6710b60acf02f42639d7dc5d025e0145d76b6090`。使用本地固定卷上的独立、可写字节副本。文件名可变。按形状重建或重新保存不能代替该来源。仓库不附带此模型。
- 从空文档列表用本会话的 `document.open` 显式指定 `mode=resolved` 和 `read_only=false`。文件位置、文件身份、摘要、当前文档、会话、配置、干净状态和戳 144 均须符合原件。仅发现既有文档不能授权。
- 使用 worker 自有隐藏 SOLIDWORKS 33.5.0，Windows、Python 和 CAD 均为原生 AMD64。运行时核 PID、进程创建时间、顶层窗口、独占进程清单、安装程序与两份类型库摘要。共享附着、其他 CAD 实例、可见窗口或缺证时不授予写权限。
- 准备后立即使用同一文档、会话、租约、戳、角色和短期票据调用一次。成功仅在内存中修改，返回脏态和最终戳 151。该次尝试后本次打开的写资格失效。异常保留实际尝试状态，不自动撤销、保存或重试。

2026-12-15 已复核工作站上的私有直接 COM 观察。写入原包 `325c831f418b` 使用 0x2009 工具数组，创建前戳 144，创建后 149，访问后 150，释放及重建后 151。该轨迹仅适用固定样件初次创建。已保存模型 SHA-256 为 `863f5bb55ffb52d207a459a2cea8f4b49bde75bbd543bd78558ff8fa4c165cd6`。

无状态重开原包 `413cf0a270a3` 中父特征集合匹配、减法枚举为 1，但工具数组为空。不得据此声称已验证实体角色。新宿主的独立只读牺牲副本原包 `9d0c7fc01576` 在选择访问期间核实两个实体原引用、定义角色、源面和完整几何。戳从 151 变到 155 再到 157，内存变脏，释放后仍脏，磁盘字节未变。较早两次以无状态为前提的重开均失败，结论保留。禁止把这种行为当作被动读取或通用重开合同。

旧私有 SDK 原包 `638a5a7ac41a` 使用提交 `7ea2e21b` 加实验准入差异，创建一次，核得体积 11520 mm³，丢弃临时改动后各进程退出 0。该结果不证明普通安装准入。整合后的普通 wheel 验证见[合并记录](../status.md)。本轮 SDK 的 prepare 返回 native_write_enabled=true，创建后核实剩余体积 11520 mm³，未保存。未开放重开编辑或任意多体操作。

## 首片约束

仅单配置、活动、可写、无选择/编辑/命令、无方程/设计表/冻结/抑制/回滚的零件。完整原生清单包含隐藏体，须恰有两块可见 solid、无 sheet/旁观体，并来自两个不同的原生拉伸源特征。源特征句柄由打开后的 `feature.list` 取得，不支持名称、数组下标、外来模型、只读 swref2 或面/边句柄冒充写目标。

模型坐标，单位 mm：

- 主体 M：[0,40] × [0,30] × [0,10]。
- 工具 T：[12,20] × [8,14] × [-2,12]。
- M 体积 12000，T 体积 672，主去料 480，结果 11520。
- 全部活动 solid 求和下降 1152 = 工具自身 672 + 主去料 480。两者不能混淆。
- 结果面积 3984，质心 (121/6,91/6,5)；候选读回要求 10 个指定平面、24 条指定直边，顶底双环，其余单环。

固定绝对容差沿用前轮 B10 分析政策：坐标/质心 1e-6 mm，体积 1e-5 mm³、面积 1e-5 mm²；采用固定样件的实测范围，不借用其他特征更宽的容差。

几何用于范围限制，不用于替代身份。两个显式角色分别经过原生源特征归属、完整面/边归属、持久引用严格状态 0 与 IsSame 严格整型 1 校验。接受枚举重排，不接受换同名/同形对象。任何新增合法分割也先拒绝，不自行放宽。

## 公开合同与调用顺序

新增 `feature.subtract-prepare`、`feature.subtract`，均要求准确 `document_id`、当前 `expected_update_stamp`、有效排他 `lease_id`。CLI 参数名延续既有 `--document`、`--if-update-stamp`、`--lease`。

```sh
swcli feature subtract-prepare --main-feature-id f-aaaaaa --tool-feature-id f-bbbbbb \
  --document d-cccccc --if-update-stamp 144 --lease l-dddddddddddd --json
swcli feature subtract --main-feature-id f-aaaaaa --tool-feature-id f-bbbbbb \
  --ticket-id bs-<prepare返回的64位随机十六进制> \
  --document d-cccccc --if-update-stamp 144 --lease l-dddddddddddd --json
```

以上 ID 是占位，不是可用授权。prepare 成功后须检查 native_write_enabled。普通失败结果仍保留 `mutation` 三字段和 `cleanup_errors`。

SDK 对应 `client.feature.subtract_prepare(main_feature_id=..., tool_feature_id=..., document_id=..., expected_update_stamp=..., lease_id=...)` 与 `client.feature.subtract(..., ticket_id=...)`；MCP 使用已有 `capabilities` 查询上述 operation，再用 `execute`，相同参数、上下文及错误合同。三路检查回执 request、action、角色、文档、会话、更新戳与错误信封一致，不把串线回执当成功。

票据仅留在创建它的 DocumentEntry：随机、60 秒到期、绑定精确源特征对象/实体引用/配置/戳/会话/租约/文档代次。重 prepare 替换旧票据；任意介入的普通选中文档操作（包括只读检查或失败写操作）也使旧票据退役。**prepare 与 subtract 必须相邻调用，不要中间 inspect/measure/renew。** 旧票据错误不能消耗另一个最新票据；针对当前票据的拒绝会消耗它。保存重开后不得沿用。

## 一次调用与失败证据

固定样件执行链：

1. 原生准入守卫；构造一次明确 dispatch 工具数组，不准备异常重试分支。
2. 再次完整观察并解析角色，临写前重新核租约、当前戳、文档和当前票据。
3. 消耗票据、退役全部旧 face/edge 短句柄，再记录 attempted / may_have_changed 为 true。
4. 单次 `InsertCombineFeature(15902, main, tools)`。定义回读使用 **另一枚举 1**；禁止混用。
5. 必须是 `CombineBodies`；准确返回对象保留在 worker 票据内，即使后验失败也不丢失。
6. `AccessSelections` 回滚观察角色与源特征归属，始终尝试 `ReleaseSelectionAccess`；首错优先，释放错误单列；不重试、不 Undo、不删除体或隐藏工具来“补救”。
7. 重建、完整诊断、含隐藏体最终清单、指定几何和物性、保留两个源特征。之后才注册新特征句柄并发布成功形状。
8. 注册、结果 schema、文档描述或 worker 后处理失败保留可能已写入边界，不改成零写入；不发布已验证几何/票据。

任意模型的面环关联、边邻接、顶点与点分类尚未完成独立采集。上述几何检查不声称是通用 CSG 等价证明；旧 2→1 swref2 双射不放宽，新结果不续接旧写权限。

## 文件与复跑

- [独立合同/票据/前端共享逻辑](../../src/swcli/boolean_subtract.py)
- [worker](../../src/swcli/daemon/boolean_subtract_operations.py)
- [受限原生候选](../../src/swcli/hosts/windows_boolean_subtract.py)
- [定向负控测试](../../tests/test_boolean_subtract.py)
- [Windows 守卫专项](../../scripts/ci/verify-boolean-subtract.py)

```sh
PYTHONPATH=src:tests python -B -m unittest test_boolean_subtract test_boolean_subtract_scope -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -B scripts/dev/generate-sdk.py --check
python -IB scripts/ci/verify-sdk-types.py
```

开发环境依赖沿用普通 CI：`pip install -e '.[mcp]' 'mypy>=1.15,<2' 'PyYAML>=6,<7'`。SDK 两个文件由现有生成器生成，整合时应重跑生成器，不手工搬移生成器输出片段。

**正式候选正例需要新宿主和新副本。** 从提交构建原样 wheel 并逐项比对源码。检查宿主归属和唯一进程，依次执行上述打开、租约、两项源特征检查、prepare 和单次 subtract。核对实际请求关联、一次 InsertCombineFeature、选择访问与释放、重建、角色和几何。成功后核对同一活动临时文档仍未保存且磁盘字节不变，方可持原租约与最终戳 discard。归档原件、内外层清场、真实退出。任何未知写入均停止，不重试、不自动关闭文档，交持柄监督处理。

下方脚本仅用于拒绝负控。例如改用新会话操作已打开的测试件。遇可写票据立即停止，不执行创建。

```powershell
python -B scripts/ci/verify-boolean-subtract.py --endpoint tcp://127.0.0.1:PORT `
  --document-id d-cccccc --main-feature-id f-aaaaaa --tool-feature-id f-bbbbbb `
  --fixture C:\isolated\b10.SLDPRT --output C:\evidence\b10-guard.json
```

脚本不启动/附加 CAD、不生成/保存/关闭模型；只申请并释放测试租约，三路各自先 prepare，再断言无来源许可的零创建拒绝、戳/modified/文件摘要不变。输出采用排他新建，不覆盖旧证据。退出 0 仅表示守卫检查通过，不能当作原生布尔差或完整验收。仍需独立 trace 核实实际调用计数，进程退出码由调度方采集。

## 待验证范围

正式构建尚需独立工作站验证三路创建、实际消费和进程退出。只读无状态的完整工具角色、任意双体输入、保存重开后再次编辑、尺寸传播仍不支持。菜单覆盖数字保持不变。

API 依据为 SOLIDWORKS 2025 `IFeatureManager.InsertCombineFeature`、`ICombineBodiesFeatureData` 与相关枚举文档。文档说明与替身测试均不等于本机实测：

- https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~InsertCombineFeature.html
- https://help.solidworks.com/2025/English/api/swconst/SOLIDWORKS.Interop.swconst~SOLIDWORKS.Interop.swconst.swBodyOperationType_e.html
- https://help.solidworks.com/2025/English/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swCombineBodiesOperationType_e.html
- https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ICombineBodiesFeatureData~AccessSelections.html

## 标准模板制样与准备范围

准备操作对照 SW 33.5 标准零件模板的 18 个根节点和 27 个展开节点，逐项比对根身份。配置表文件夹仅接受一个双向身份一致、无后代的配置表子项，同时要求没有设计表且方程数为零。模板后仅允许主体再工具的两组 Front 四线矩形及其吸收拉伸，校验父子身份、草图坐标系、中心和尺寸。任何不认识的模板、额外子特征或不确定身份均拒绝签票。

工具体需要跨过前视基准面。工作站私有制样方案使用正向 12 mm 和反向 2 mm 两向盲拉伸，关闭合并。公开单向拉伸 14 mm 产生的 z 范围不同，不能作为正例。准备阶段仍核对原生端点、平面、体积、质心、归属与持久引用。签票后仍须根据动态写资格决定能否发起创建。
