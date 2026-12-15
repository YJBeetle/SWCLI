# B10 多实体布尔差：受守卫的产品候选

## 当前结果与不可越过的边界

本分支不是前一轮离线判据的复制：已实现操作合同、真实驻留 worker 处理器、角色化短期票据、CLI/Python SDK/MCP、候选原生创建与读回、失败保真及 Windows 守卫专项脚本。

**当前构建不能执行原生布尔差。** `require_native_calibration` 无条件返回 `SubtractNativeCalibrationRequired`，且位于 SAFEARRAY 构造及所有创建/回滚调用之前。不存在环境变量、请求参数、版本号字符串或“已隔离”布尔量绕过。测试只能在测试进程中替换这个函数，不能据此宣称 Windows 通过。公开 schema 说明 `native_write_enabled=false`，结果始终 `native_verified=false`、`full_acceptance_eligible=false`。

2026-12-15 已复核工作站上的私有直接 COM 观察。写入原包 `325c831f418b` 使用 0x2009 工具数组，创建前戳 144，创建后 149，访问后 150，释放及重建后 151。该轨迹仅适用固定样件初次创建。已保存模型 SHA-256 为 `863f5bb55ffb52d207a459a2cea8f4b49bde75bbd543bd78558ff8fa4c165cd6`。

无状态重开原包 `413cf0a270a3` 中父特征集合匹配、减法枚举为 1，但工具数组为空。不得据此声称已验证实体角色。新宿主的独立只读牺牲副本原包 `9d0c7fc01576` 在选择访问期间核实两个实体原引用、定义角色、源面和完整几何。戳从 151 变到 155 再到 157，内存变脏，释放后仍脏，磁盘字节未变。较早两次以无状态为前提的重开均失败，结论保留。禁止把这种行为当作被动读取或通用重开合同。

本分支只吸收首次创建的 COM 封送和身份核验。仍须单独验证受监督 SDK 端到端执行和退出，未开放公开写入、重开编辑或任意多体操作。

## 首片约束

仅单配置、活动、可写、无选择/编辑/命令、无方程/设计表/冻结/抑制/回滚的零件。完整原生清单包含隐藏体，须恰有两块可见 solid、无 sheet/旁观体，并来自两个不同的原生拉伸源特征。源特征句柄由既有创建入口或 `feature.list` 取得，不支持名称、数组下标、外来模型、只读 swref2 或面/边句柄冒充写目标。

模型坐标，单位 mm：

- 主体 M：[0,40] × [0,30] × [0,10]。
- 工具 T：[12,20] × [8,14] × [-2,12]。
- M 体积 12000，T 体积 672，主去料 480，结果 11520。
- 全部活动 solid 求和下降 1152 = 工具自身 672 + 主去料 480。两者不能混淆。
- 结果面积 3984，质心 (121/6,91/6,5)；候选读回要求 10 个指定平面、24 条指定直边，顶底双环，其余单环。

固定绝对容差沿用前轮 B10 分析政策：坐标/质心 1e-6 mm，体积 1e-5 mm³、面积 1e-5 mm²；未原生校准，不借用其他特征更宽的容差。

几何用于范围限制，不用于替代身份。两个显式角色分别经过原生源特征归属、完整面/边归属、持久引用严格状态 0 与 IsSame 严格整型 1 校验。接受枚举重排，不接受换同名/同形对象。任何新增合法分割也先拒绝，不自行放宽。

## 公开合同与调用顺序

新增 `feature.subtract-prepare`、`feature.subtract`，均要求准确 `document_id`、当前 `expected_update_stamp`、有效排他 `lease_id`。CLI 参数名延续既有 `--document`、`--if-update-stamp`、`--lease`。

```sh
swcli feature subtract-prepare --main-feature-id f-aaaaaa --tool-feature-id f-bbbbbb \
  --document d-cccccc --if-update-stamp 12 --lease l-dddddddddddd --json
swcli feature subtract --main-feature-id f-aaaaaa --tool-feature-id f-bbbbbb \
  --ticket-id bs-<prepare返回的64位随机十六进制> \
  --document d-cccccc --if-update-stamp 12 --lease l-dddddddddddd --json
```

以上 ID 是占位，不是可用授权。prepare 成功只代表只读观察与绑定完成，不代表原生创建获准。生产 subtract 当前必拒；普通失败结果仍保留 `mutation` 三字段和 `cleanup_errors`。

SDK 对应 `client.feature.subtract_prepare(main_feature_id=..., tool_feature_id=..., document_id=..., expected_update_stamp=..., lease_id=...)` 与 `client.feature.subtract(..., ticket_id=...)`；MCP 使用已有 `capabilities` 查询上述 operation，再用 `execute`，相同参数、上下文及错误合同。三路检查回执 request、action、角色、文档、会话、更新戳与错误信封一致，不把串线回执当成功。

票据仅留在创建它的 DocumentEntry：随机、60 秒到期、绑定精确源特征对象/实体引用/配置/戳/会话/租约/文档代次。重 prepare 替换旧票据；任意介入的普通选中文档操作（包括只读检查或失败写操作）也使旧票据退役。**prepare 与 subtract 必须相邻调用，不要中间 inspect/measure/renew。** 旧票据错误不能消耗另一个最新票据；针对当前票据的拒绝会消耗它。保存重开后不得沿用。

## 一次调用与失败证据

候选执行链（目前仅替身可进入）：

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
- [原生候选与关闭的准入](../../src/swcli/hosts/windows_boolean_subtract.py)
- [定向负控测试](../../tests/test_boolean_subtract.py)
- [Windows 守卫专项](../../scripts/ci/verify-boolean-subtract.py)

```sh
PYTHONPATH=src:tests python -B -m unittest test_boolean_subtract -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -B scripts/dev/generate-sdk.py --check
python -IB scripts/ci/verify-sdk-types.py
```

开发环境依赖沿用普通 CI：`pip install -e '.[mcp]' 'mypy>=1.15,<2' 'PyYAML>=6,<7'`。SDK 两个文件由现有生成器生成，整合时应重跑生成器，不手工搬移生成器输出片段。

Windows 专项**本轮未执行**。仅供 Codex 在已安排的独占 Windows 空闲宿主准备隔离副本与两个源句柄后运行：

```powershell
python -B scripts/ci/verify-boolean-subtract.py --endpoint tcp://127.0.0.1:PORT `
  --document-id d-cccccc --main-feature-id f-aaaaaa --tool-feature-id f-bbbbbb `
  --fixture C:\isolated\b10.SLDPRT --output C:\evidence\b10-guard.json
```

脚本不启动/附加 CAD、不生成/保存/关闭模型；只申请并释放测试租约，三路各自先 prepare，再断言关闭准入的零创建拒绝、戳/modified/文件摘要不变。输出采用排他新建，不覆盖旧证据。退出 0 仅表示守卫检查通过，不能当作原生布尔差或完整验收。仍需独立 trace 核实实际调用计数，进程退出码由调度方采集。

## 交给 Codex 的阻塞清单

- N0：核实际安装 TLB、两组枚举、SAFEARRAY、返回对象、回滚身份和释放后状态；未知即停，不去掉守卫试运气。
- N1：公开固定样件的负 Z 起点与非合并工具体造型仍需校准；三路真正创建、反选/失效引用/临写前变化负控、完整原生拓扑/消费见证。
- N2：保存关闭、新进程实际 resolved/read-only 重开、来源关系、消费和完整几何；读定义不可破坏只读状态。
- N3：上游工具尺寸传播、真正关系修改、保存重开后的第二次编辑均未支持。本候选不松动旧深度守卫。
- 合并门槛：普通 CI + 独立原生验收 + 证据复核；本分支不增加菜单覆盖数字。

API 依据为 SOLIDWORKS 2025 `IFeatureManager.InsertCombineFeature`、`ICombineBodiesFeatureData` 与相关枚举文档。文档说明与替身测试均不等于本机实测：

- https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~InsertCombineFeature.html
- https://help.solidworks.com/2025/English/api/swconst/SOLIDWORKS.Interop.swconst~SOLIDWORKS.Interop.swconst.swBodyOperationType_e.html
- https://help.solidworks.com/2025/English/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swCombineBodiesOperationType_e.html
- https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ICombineBodiesFeatureData~AccessSelections.html

## 标准模板制样与准备范围

准备操作对照 SW 33.5 标准零件模板的 18 个根节点和 27 个展开节点，逐项比对根身份。配置表文件夹仅接受一个双向身份一致、无后代的配置表子项，同时要求没有设计表且方程数为零。模板后仅允许主体再工具的两组 Front 四线矩形及其吸收拉伸，校验父子身份、草图坐标系、中心和尺寸。任何不认识的模板、额外子特征或不确定身份均拒绝签票。

工具体需要跨过前视基准面。工作站私有制样方案使用正向 12 mm 和反向 2 mm 两向盲拉伸，关闭合并。公开单向拉伸 14 mm 产生的 z 范围不同，不能作为正例。准备阶段仍核对原生端点、平面、体积、质心、归属与持久引用。签票只证明准备操作完成，布尔写入保护不变。私有制样和 SDK 准备的原生结果另行记录。
