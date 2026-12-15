# C16 · 25°／总数 3 圆周阵列候选

**2026-12-15**  Windows SDK 已通过 25° 三实例创建和独立重开几何检查。跨进程方向轴身份及孔底深度仍待验证。
基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`；候选分支 `codex/astra-c16-1214`。
原生调度、独立复核、整合及清理由 Codex 负责。本候选不改工作流、不派发原生、不合入 main。

## 产品边界

沿用单实体 60 × 30 × 10 mm 板、中心 (−19, −12) mm、半径 2 mm、深 4 mm 的唯一盲孔 Cut。
轴必须是 (−30, −15, 0) 到 (−30, −15, 10) mm 的准确竖直边，核原生对象、所属体、持久引用；几何相同不能替代身份。
总数包含种子，绕全局 +Z 逆时针，固定角节距（Spacing 为弧度、EqualSpacing=False）。

- 保留 `(30, 3)`、`(45, 2)`；候选仅新增 `(25, 3)`，不是角度与数量的笛卡尔积。
- 21°／4、25°／2、25°／4、30°／4、任意角度、整圈、双向、跳过实例、body/geometry/vary 模式均拒绝。
- 要求精确文档 ID、有效 lease、当前 update stamp；原生仍要求 33.5.0、可写零件、空选择、单配置、无编辑/活动命令。
- 两层创建入口均在访问宿主前拒绝未知配对、布尔角度/数量、非整数数量、NaN/Infinity；不猜测 API 行为或自动改用其他组合。
- 创建只尝试一次，回读定义、种子/轴身份、scope/skip 计数、重建与健康诊断、实际孔心和体积。失败保留首错、部分特征与 cleanup_errors；可能写入后的失败不声称回滚，不自动重试。

25°／3 的解析孔心（mm）为 (−19, −12)、(−21.298469127818947, −7.632275759742358)、
(−25.227469622805, −4.645148296631624)；前后体积分别为 `18000 − 16π` 和 `18000 − 48π` mm³。
这些是固定夹具的期待值，**不是真实 CAD 采样证据**。结果与原生观察独立核对孔数和一一对应孔心；不能只比较体积。

## schema 修复与最小集成点

- [circular_pattern.py](../../src/swcli/circular_pattern.py) 集中离散配对、候选声明、结果配对关联、参数化孔心和成功结果几何校验。
- 旧结果规则用“角度匹配或总数匹配”触发整组约束；新增同为 count=3 的配对后会同时要求 pitch=25 与 pitch=30。新规则用每个完整配对的 `anyOf`，同时关联顶层意图、verification 和数组长度。成功回执必需字段完整，恰好匹配一个配对；失败回执允许缺字段，所以不能对所有失败回执直接使用无条件 `oneOf`。
- `result_schemas.py` 仅接入该约束与独立成功校验，去除写死 30°/45° 的孔心分支，去重数量枚举。长度先核对，避免 zip 截断；孔心顺序不影响多重集判定。
- 请求 operation schema 已从配对常量生成精确 `oneOf`，不另加操作或修改协议。daemon/MCP 共用原合同，CLI 更新帮助，SDK 使用现有生成器再生。未改 daemon 路由和 MCP 公共文件。
- 新测试 [test_circular_pattern_c16.py](../../tests/test_circular_pattern_c16.py) 独立存放，旧圆周测试保持不动。生成文件仅有圆周相关差异，整合时可重跑 `scripts/dev/generate-sdk.py`。

## CLI／SDK／MCP

仅在已明确授权的独占 Windows 测试宿主上使用，示例 ID 必须替换为本次模型重新发现的实际 ID。

```powershell
swcli feature circular-pattern $seedId $axisEdgeId --pitch-deg 25 --total-instances 3 --document $documentId --if-update-stamp $stamp --lease $lease --json
```

SDK 使用 `client.feature.circular_pattern(feature_id=seed_id, entity_id=axis_id, pitch_deg=25, total_instances=3, document_id=doc_id, expected_update_stamp=stamp, lease_id=lease)`。
MCP `execute` 的 operation 为 `feature.circular-pattern`，parameters 为上述四个业务参数；文档、戳与 lease 放在上下文。
`capabilities` 的请求/结果 schema、CLI 帮助和 SDK 方法文档均说明 25°／3 的候选性质。

## 便携测试

```sh
PYTHONPATH=src:tests python -B -m unittest discover -s tests -p 'test_circular_pattern*.py' -v
python -IB scripts/ci/verify-sdk-types.py
PYTHONPATH=src:tests python -B -m unittest discover -s tests -v
```

专项覆盖新旧配对、混搭/未知模式/非有限/布尔/缺上下文、错误与部分失败回执、同总数错角度、同体积错孔位、重复/缺失/额外孔心、SDK 不重试、原生写前零访问拒绝、定义漂移及 ReleaseSelectionAccess。
真实 loopback CLI/SDK/MCP→daemon 校验使用 mock worker，验证非法配对不到 worker；**没有启动或连接 SOLIDWORKS**。

## Windows 专项入口（本轮未执行）

新增 [verify-circular-pattern-c16.py](../../scripts/ci/verify-circular-pattern-c16.py)，复用既有只连接的 PatternSmoke。
不启动、停止或重启宿主，不执行 workflow_dispatch。三路各建新夹具；支持 `25x3`、旧 `30x3`、旧 `45x2`，不开放 21x4。

Codex 先锁定产品/验收 SHA、安装包摘要、安装内容、Python/OS/SOLIDWORKS 架构及版本，确认独占空宿主。
脚本的 `--source-head` 是调用者提供的来源标签，**不能代替实际安装文件比对**。
对每个 route/fixture，在新的输出目录依次执行两阶段；两条命令之间由外部监督确认 writer 的 daemon/CAD 自然退出后，提供全新 reader endpoint。

```powershell
python scripts/ci/verify-circular-pattern-c16.py --route cli --fixture 25x3 --source-head $productSha --phase save --endpoint $writerEndpoint --output-dir $writerDir
python scripts/ci/verify-circular-pattern-c16.py --route cli --fixture 25x3 --source-head $productSha --phase reopen --endpoint $readerEndpoint --output-dir $readerDir --writer-directory $writerDir
```

将 route 分别改为 sdk、mcp 并使用各自新夹具/目录。旧配对分别回归，不共享已创建的模型冒充三路创建。
夹具创建、观察与保存仍经 CLI；目标圆周创建、重放及负控在选定路由上执行。
MCP 路由使用公开 DaemonBridge，不是 stdio 客户端/服务器传输验收。所有原始响应都留证，不将未知写结果当作预期拒绝。

脚本继承竞争/错误 lease、旧戳、错种子/轴、旧拓扑句柄、请求重放、前后台恢复、几何与体积、原生保存回执、文件摘要、独立 PID 只读 resolved 重开检查。
增加配对负控和 reader 的 route/fixture/source SHA/成功及清理一致性检查。失败不再次创建；部分模型按既有保留机制交还操作者。

## 严格保留的验收缺口

脚本 `success` 只表示所执行阶段的既有检查通过，始终写入 `full_native_acceptance=false` 与 `evidence_limits`，不能据此合入：

1. 产品 4818913f 配合验收脚本 14d319e7 在 Windows ARM64 客体、AMD64 进程中完成 SDK 创建、保存和独立只读重开。重开后核对三个孔心、圆柱及体积，文件哈希不变，两个宿主均自然退出。CLI、MCP 本轮未运行。
2. 公开 CirPattern 重开定义/seed/axis 身份观察尚无合同。继承 reader 只核几何、类型和名称；不能把名称或私有 COM 补充观察称为公开定义闭环。
3. 圆柱壁/体积检查没有独立采样每个孔底和盲深。完整验收须补充并复核真实孔底/深度，不从模板填值。
4. 保存前后的持久轴引用跨进程稳定性、只读 AccessSelections rollback/释放恢复仍须原生证据。不新增 GetTransform 下标猜测或 EqualSpacing=True 行为。
5. reader 不管理 writer 生命周期；不同 PID 不证明前者已退出。实际 CAD/daemon 退出码、强退标志和 writer 先退出须外部监督记录。强退、清理失败、缺完整原件均不得计为全通过。

本候选不增加菜单覆盖计数。由 Codex 补齐这些证据并独立复核后决定整合；不扩大本分支的执行授权。
