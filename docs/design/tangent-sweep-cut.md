# S14 两段相切扫描切除 · 1214 产品候选

**状态：产品接线与受限事务可测试，原生启用阻塞。不是已可用的扫描切除功能，也不是上一轮独立离线验收包的重发。**

基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`；候选分支 `codex/astra-s14-1214`。本轮不接触 CAD、Windows/SSH/VM，不改工作流，不派发原生，不合并、不发布、不清理。Codex 是唯一原生调度、复核整合及清理负责人。

## 实现范围与公开合同

- 新操作 `feature.sweep-cut`；CLI `feature sweep-cut PROFILE PATH`、生成式 SDK `client.feature.sweep_cut(...)`、MCP `execute` 共用 catalog 和结果验证器。
- 强制当前明确 `d-...` 文档、非负整数 `expected_update_stamp` 和有效 `l-...` 租约。拒绝 `active` 别名、相同 profile/path、任何未声明参数。不会隐式启动/附加 CAD，也不临时激活其他文档。
- 源是当前文档登记的两个不同未吸收 2D 草图。唯一母体通过含隐藏体的完整实体库存绑定，切除前再次比原生对象身份，不用名称或相同坐标代替身份。
- 固定截面是 Top 原点帧的半径 3 mm 完整非构造圆；路径在 Front 原点帧，直线 `(0,0,0)→(0,20,0)` 与中心 `(30,20,0)`、半径 30 mm、终点 `(30,50,0)` 的 90 度小圆弧相切。段枚举次序不作身份，原生端点方向不在首片内自动翻转。真实 `GetLength` 排除同端点 270 度弧。
- 母体限定六个正确朝外的平面、12 条不重复轴向直边、8 个准确角点的单一长方体 `[-10,0,-10]..[30,60,10]` mm；不用近似包围盒代替 B-rep。此首片允许任意来源但几何完全符合的母体，不声称已绑定某个历史生成 seed。
- 几何前后核验是产品运行时逻辑，不接受调用者输入“expected volume”：路径长度 `20+15π` mm，母体体积 48000 mm³，去料 `180π+135π²` mm³，剩余约 46102.116728206776 mm³。绝对量及差值分别检查。

调用形式（句柄、更新戳与租约必须当次重新发现；以下不是原生成功样例）：

```sh
swcli feature sweep-cut s-circle s-tangen --document d-target --if-update-stamp 7 --lease l-abcdefghjkmn --json
```

```python
reply = client.feature.sweep_cut(
    sketch_id="s-circle", path_sketch_id="s-tangen", document_id="d-target",
    expected_update_stamp=7, lease_id="l-abcdefghjkmn",
)
```

MCP `execute` 使用同名操作、两个 sketch 参数和三个上下文字段。能力发现会明确显示 **candidate / native contract unverified / currently refused**，避免 catalog 中出现操作被误读为原生支持。

## 原生硬边界：目前所有有效创建请求均拒绝

`hosts/windows_sweep_cuts.py::require_native_contract` 固定抛出 `SweepCutNativeContractUnverified`，发生在任何本模块文档读取、选择、`CreateDefinition` 或 `CreateFeature` 前。上游 worker 仍会检查文档、戳、租约、登记句柄并附加文档描述；不能把本模块零调用扩大成整个宿主从未读取 COM。

没有公开参数、环境变量、任意校准 JSON 或网页数值可解除此门禁。没有原生批准表。测试里的枚举 77 和方向 0 **仅是 mock 数据**，不在生产门禁中使用。

门禁后已实现单次事务：写前健康和母体检查 → 精确 Mark 1/4 选择 → 切除定义 → 合同限定 setter → 最后租约/CAS/母体身份复查 → **仅一次** `CreateFeature` → 精确 `SweepCut`/非 boss/显式草图/非薄壁/无导向线/源绑定读回 → 释放访问 → 重建、库存、绝对体积与特征差分检查。拒绝凸台 `Sweep`、普通 `Cut`、`ICE` 和导入体，不套用旧凸台 `Merge=True` 或 Direction 哨兵。

写入前置 `attempted=true, may_have_changed=true`；空返回/异常不能被当作零写入。保留首错、已返回特征句柄、所有清理错误。不自动重试、撤销、保存或删除失败特征。实体域退休、特征登记、文档描述、worker 后验验证失败均保留回执。对未知原生行为的门禁不是由模拟成功解除的。

## 文件与整合面

主要独立文件：

- `src/swcli/sweep_cut.py`：固定几何、解析量、负控、结果合同。
- `src/swcli/hosts/windows_sweep_cuts.py`：原生门禁、B-rep/source 核验、一次创建与读回事务。
- `src/swcli/daemon/sweep_cut_operations.py`：登记、租约/CAS复查及最终失败保留。
- `tests/test_sweep_cut.py`、`tests/test_sweep_cut_scripts.py`：产品级三路与 mock COM/反例测试。
- `scripts/ci/inspect-sweep-cut-tlb.py`、`scripts/ci/verify-sweep-cut-public.py`：Windows 取证和三路门禁拒绝专项。

公共文件只加 catalog、CLI、结果 schema、handler、worker 回执一处接线及文档说明。`sdk/_generated.py` 与 `sdk/models.py` 是 generator 产物，整合时优先重跑生成器而不是手工拼接。没有工作流修改。

## 本地复跑

```sh
python -B scripts/dev/generate-sdk.py --check
PYTHONPATH=src:tests python -B -m unittest test_sweep_cut test_sweep_cut_scripts test_sweep -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -IB scripts/ci/verify-sdk-types.py
python -B scripts/ci/verify-sweep-cut-public.py --mode contract
```

最后一条预期 **退出 2 / BLOCKED**，不访问 daemon/COM，不是测试失败也不是 native PASS。其他命令在安装开发依赖的隔离 Python 中运行。正式测试记录及候选 SHA 见 [status](../status.md) 和任务私有状态文件。

## Windows 专项（只交脚本，未执行）

只由 Codex 在已排期机器、独立证据目录运行。脚本不负责启动、附加、退出或强退 CAD；原生生命周期归监督器。

1. `inspect-sweep-cut-tlb.py --swconst <安装目录/swconst.tlb> --sldworks <安装目录/sldworks.tlb> --output <新证据文件>`：Windows 本机只读安装类型库，按 owner/member 提取枚举、DISPID/原始函数描述与文件 SHA-256；缺项列出。即使库存完整仍退出 2/BLOCKED，签名存在不是行为校准，输出不能解锁产品。
2. `verify-sweep-cut-public.py --mode public-refusal --surface CLI|SDK|MCP --endpoint <明确端点> --session <已有租约会话> --document <文档> --profile <圆草图> --path <路径草图> --stamp <当前戳> --lease <租约> --output <新证据文件>`：每路使用独立夹具/证据文件，连接已监督 daemon，确认运行中 schema 与门禁一致；检查请求前后结构/物性/文档不变以及明确零可能写入回执。CLI 真实退出 1，SDK 真实生成方法，MCP 真实 bridge execute；不会伪标三路为私有 COM 创建。
3. `REFUSAL_CHECK_PASSED` 仅是门禁反例通过，永远 `native_acceptance_established=false`。该脚本**不是**创建、保存、关闭、独立新 CAD 进程只读重开的成功验收器，也不证明内核调用 trace 与自然退出码。超时保留首错和未知结果，不重试。

## Codex 接续阻塞项（必须补齐后才考虑启用）

- 本安装 `swFmSweepCut`、`swProfileSweep` 所有者/值/签名及类型库摘要绑定；真实封送。任何类型库 inventory 都不等于通过。
- 冻结 Direction、TwistControlType、PathAlignmentType、FeatureScope、AutoSelect 的创建 setter/读回值，以及唯一目标体范围证明。不得把测试 mock 值复制成真实合同。
- 校准两段草图定义返回形式、源 sketch/feature 身份、AccessSelections/ReleaseSelectionAccess 的戳/回滚/恢复行为和 B-rep/体积容差；当前实现严格拒绝未认可表示，不尝试参数组合。
- 母体到切后目标的连续身份与孔道位置/截面证明目前未获原生证据；总量只是必要条件。实现默认不会越过硬门禁。
- 补公开 SweepCut 只读再发现/持久绑定及独立 reader 验证。现有 `feature.inspect` 只支持拉伸族，**没有**被本候选扩大，不能拿它冒充 SweepCut 检查。
- 补真正的三路成功 fixture seed/writer/保存/关闭/新进程 reader 监督器；保留真实 CAD/worker/daemon 退出码、强退标记、文件前后 hash。当前两脚本只覆盖库存与拒绝，尚无自动化成功终验 runner。

基线历史包的离线判据有参考价值，但既无真实原生样件也无这套产品创建的原生证明。本轮不增加菜单覆盖计数（仍为 14/160）；普通 CI 即使通过也不满足原生合并门槛。

## 2026-12-15 · 私有制样和未提交定义

[工作站探针](../../scripts/ci/probe-sweep-cut-definition.py) 只提供供独占监督器调用的 `run(app, root)`。仅限已校验两个类型库摘要、安装文件、AMD64 ABI、活动桌面、进程身份、持柄和空闲状态的 SW 33.5.0 自建隐藏宿主。不得附着现有实例。装机库存给出 `swFmSweepCut=18`、`swProfileSweep=1`。观察结果不解锁生产入口。

1. 在新建未保存零件中，Top 四线矩形沿 +Y 拉伸 60 mm，Top 圆与 Front 两段路径另建，不使用临时用户草图。核对母体平面、直边、角点与体积、完整草图坐标系、端点、长度、圆心和非构造性。
2. 分别以 Mark 1、4 验证来源与原对象双向身份，检查状态，单次 `CreateDefinition(18)`，按已核对 DISPID、调用种类与返回类型读取十项默认值。记录 `GetCutSweepOption` 是否等于 1，不以默认值判断实际切除合同。禁止定义写入、提交切除、保存、重试。清除自有选择，复核文档状态、母体身份和几何。
3. 根目录 `fixture-report.json` 记录首错、阶段、清理和未验收标记，结合每次读数、原始草图几何、监督器报告、各层实退码和强制回收记录复核。探针仅关闭当前独占、仍未保存且身份一致的自建件。若遇异常，由监督器收尾。成功也仅表示取得了未提交定义的默认值。提交后定义、目标绑定、切后几何、持久化与三入口均待独立验证。

本机复跑 `PYTHONPATH=src:tests python -B -m unittest test_sweep_cut_probe test_sweep_cut test_sweep_cut_scripts test_sweep`。

### 单次私有切除对照

上一轮在 `CreateDefinition(18)` 返回的未提交定义上读到 Direction -1、TwistControlType 0、PathAlignmentType 0、FeatureScope true、AutoSelect true、CircularProfile false、ThinFeature false。随后 DISPID 20 方法 `IsBossFeature` 抛出 HRESULT -2147352567（异常详情 SOLIDWORKS 61704）。类型库仅能证明签名，无法由这个错误确定方法在所有未提交定义上的适用性，也未取得 `GetCutSweepOption` 或导向线数量的返回值。

[单次对照入口](../../scripts/ci/probe-sweep-cut-once.py)复用同一制样逻辑和留柄监督。仅在新件、相同选中源、上述七项属性原样匹配时，原生私有夹具直接提交一次未改写的定义。创建前单独落盘意图，空结果和异常都保留可能写入。初轮未提交观察入口仍然不提交。两入口均不安装到产品，不提供解除生产拒绝的开关。

仅对创建返回的 `SweepCut` 重新获取定义并进入选择访问，读取上述三个方法和全部七项属性，要求非凸台、草图截面、无薄壁、无导向线、方向与扭转/对齐值未变。AutoSelect 保留实际布尔值，作用域证明还要求 FeatureScope 为真、原生计数与数组均为一、目标与原实体及回滚时唯一实体双向同一。两草图按原对象或其具体草图核对，不用名称。记录释放和更新戳。重建后验证特征差分、实体身份与绝对体积、去料量、入口/相切处/出口 R3 圆边的圆心、轴向和裁剪长度。若内核未暴露上述边界则停止，不能据此直接断定实体错误。圆边只验证三个特定截面，尚不覆盖全路径逐点核验。

只在受监督的新件执行，未知即停、不重试、不保存。即便通过，也不覆盖公开三入口、跨进程重开或多实体。新测试模块为 `test_sweep_cut_once`。

## Windows x64 工作站的几何反例

SOLIDWORKS 2025 SP5（33.5.0）在固定母体上返回一个 SweepCut。定义回读证实截面和路径身份正确，作用域只包含原实体。以下两个独立检查仍然失败。

- 解析剩余体积为 46102.116728206776 mm³。实体读数为 46101.422470136014 mm³，文档最高精度读数为 46101.89156737171 mm³。提高积分精度后仍相差约 0.225161 mm³。
- 入口与相切处均为 R3 圆，出口内环仅有一条非圆边。以 (30, 50, 0) mm 为圆心，去掉重复闭合点后，128 个参数样本中有 127 个偏离目标半径超过 0.000001 mm，径向误差范围为 −0.00233280 至 +0.00228353 mm。此证据只描述出口，不能据此推算整条路径的误差。

截面观察原包 SHA-256 为 `be70325a1cb5d27519ac4630cc7a16cc90c73fcf88a941530e9c653e1b4a67ab`。独立定义观察原包 SHA-256 为 `6c08d8fe358948e92a11dd05fa9db4931e256d522f40504ea1f7d7826a4b3949`。后者读到 MaintainTangency 已为 false，未修改选项或创建特征。以上均未保存模型。保留现有容差和公开拒绝行为。

### 出口中心与轮廓残差

用原始 128 个出口点在 YZ 平面作代数最小二乘圆拟合，圆心相对设计值向 −Y 偏移约 2.308 µm，Z 偏移小于 0.00001 µm。拟合半径为 2.999987675 mm，采样点到拟合圆的最大绝对径向残差约 0.01242 µm。上文相对设计圆的 2.33 µm 峰值主要来自圆心偏移。有限采样无法证明完整轮廓的圆度，也未做同条件 GUI 对照。

工程判断需分别评价孔心位置、半径偏差和圆边识别。即使采样点都在某个尺寸公差内，依赖解析圆边定位或标注的下游操作仍可能失败。将拟合用于诊断，禁止以拟合中心替换设计中心通过原验收。

## 2026-12-16 · 固定样件的工程公差评估

两份工作站原件都在严格体积检查处失败，未保存、未重开。以下数值是为比较固定样件而提出的候选限值，由本次观测启发，尚无独立批次或图纸公差支持。它们不改变 `swcli.sweep_cut.verify_volumes`、解析整圆检查、公开写入门禁或原始验收结论。

| 检查项 | MaintainTangency 开启 | AdvancedSmoothing 开启且 MaintainTangency 关闭 |
|---|---:|---:|
| 原生面数及整圆数 | 7 面、0 圆 | 8 面、2 圆 |
| 入口边、出口边类型码 | 3004、3004 | 3002、3004 |
| 出口设计径向最大采样偏差 | 2.33280 µm | 2.33280 µm |
| 出口端面面积差 | +0.009165 mm² | +0.009165 mm² |
| 入口端面面积差 | +0.008932 mm² | 约 0 mm² |
| 最高精度剩余体积差 | −0.218630 mm³ | −0.225161 mm³ |
| 工程采样评估 | 拒绝，缺入口和相切处解析圆 | 符合本组候选值，出口仍为非圆边 |

### 限值及其依据

- 原点 Top 圆、Front 直线与圆弧由现有 `verify_sources` 复核。保留入口与相切处 Y=0、20 mm 的两个 R3 解析整圆，轴、圆心、长度与直段圆柱壁面积按原数值尺度核验。两个端面均需唯一开口、单条闭边，固定母体六个外平面的朝向、位置、面积以及直段与弯段内壁分别检查。不能用相近的体积代替缺失的截面。
- X=30 mm 出口限定于实测类型 3004 的非直线、非圆边。入口和出口均复算原生裁剪区间、方向、129 次求值状态、端点和单圈顺序。重复闭合点只在拟合时去掉。出口各点距端面不得超过 0.000001 mm。以设计圆心 (30,50,0) mm 计算径向偏差，上限取名义半径的千分之一，即 0.003 mm。拟合圆心相对设计圆心的位移也受此限。
- 为单独限制整体偏心之外的局部变形，拟合半径误差和最大采样残差分别限 0.0001 mm，均小于位置预算的 1/30 或与之相等。周长误差限 2π×0.0001 mm。拟合不能抵消设计圆偏差。
- 端面面积按整面扣除 9π mm²。出口面积误差限开口面积的 0.05%，约 0.01414 mm²。弯段内壁按 90π² mm² 的 0.05% 检查。按局部面积定限可避免外表面很大时掩盖小孔错误。上述两个面积限值都是对原生面积读数的独立约束。
- 仅用整文档质量属性。请求及返回精度都为 2，状态为 0，`use_selected=false`，原始 SI 值与换算值一致。固定样件在切前已选择两个来源、切后无选择。母体沿用严格体积检查，剩余体积和去料量各自允许绝对偏差 0.25 mm³。按 2πR×路径长度折算，这一体积差相当于整段等半径管道约 0.20 µm 的平均半径变化，远小于局部 3 µm 位置预算。该近似只用于解释量级，不能证明沿程各处半径。

### 离线复算

在仓库根目录，将两份未经修改的原件放在同一目录后运行以下命令。脚本按文件名和内置 SHA-256 检查来源并复核 CRC，不解包到磁盘，不执行原件。退出 0 仅表示两份已知样本的筛查结论符合预期。

```sh
PYTHONPATH=src python3 scripts/ci/replay-sweep-cut-engineering.py /path/to/archives
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_sweep_cut*.py'
```

[筛查函数](../../scripts/ci/gate_support/sweep_cut_engineering.py) 仅验证记录中的几何和质量属性。[重放脚本](../../scripts/ci/replay-sweep-cut-engineering.py) 另核来源草图和原严格体积拒绝。[负控](../../tests/test_sweep_cut_engineering.py) 覆盖独立体积上下限、近似等体积但缺失整圆、错误端面、偏心、局部变形、假采样与错误精度。两次试验的结果始终保留 `native_acceptance=false`。采样间隙、完整管道、作用域与跨进程持久化均不能由这个函数证明。关闭写入的决定不变。
