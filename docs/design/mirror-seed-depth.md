# M15 · 镜像 seed 改深产品候选

状态：**已实现可测试候选，未通过 Windows 原生验收，不得据此合入或发版**。基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，候选分支 `codex/astra-m15-1214`。Codex 负责原生调度、独立复核、整合和唯一清理；本次未使用 CAD、VM、SSH 或原生工作流。

## 公开入口与范围

新增 `feature.set-mirror-seed-depth`，不扩大通用 `feature.set-depth` 的既有合同。复用既有深度写入器，以两个可选内部回调在 SetDepth 和 ModifyDefinition 前核对绑定、树、原始几何，在重建后先验证镜像再完成种子复核。没有创建、替换、复制或直接改写镜像的路径。

- 零件必须是原生 Windows SOLIDWORKS 2025 SP5，版本 `33.5.0`，单配置、单实体、可写、空选择、无编辑/活动命令。
- 外形严格为 60 × 30 × 10 mm；源孔为标准 Front 上中心 `(10,0,0)`、半径 2 mm 的盲切 Cut；只支持 **4→6 mm 或 6→4 mm**，不支持相同值 no-op。
- 精确 seed 和 MirrorPattern ID 必须属于同一当前文档；Right 必须为标准主基准面，镜像定义只含该一个 seed。`GeometryPattern=false`，零镜像面，无面/体镜像降级。
- 仅允许一个 Boss/Extrusion、一个 Cut、一个 MirrorPattern、三个前置标准面和一个原点。只接受列明的非建模文件夹及已归属 Boss/Cut 的轮廓；未知树、返回类型或依赖一律拒绝。
- 入口要求文档 ID、更新戳和租约；写入前重复核对原绑定和租约。跨文档、旧 ID、旧戳与竞争会话不能进入 setter。

CLI（ID、租约和更新戳均由当前会话取得）

```sh
swcli feature set-mirror-seed-depth f-ab12cd --mirror f-12abcd --depth-mm 6 \
  --document d-ab12cd --if-update-stamp 12 --lease l-ab12cd34ef56 --json
```

Python SDK

```python
response = client.feature.set_mirror_seed_depth(
    feature_id=seed_id, mirror_id=mirror_id, depth_mm=6,
    document_id=document_id, expected_update_stamp=stamp, lease_id=lease_id,
)
```

MCP 使用现有 `execute`，operation 为 `feature.set-mirror-seed-depth`；parameters 包含 `feature_id`、`mirror_id`、`depth_mm`，文档、更新戳和租约仍在 request context。三路共享同一输入/输出合同。SDK 和类型文件由生成器产生，MCP 不新增专有工具。

## 验证与首错边界

`mirror_checks.before/after` 分别在种子写前与重建后验证以下证据：

1. MirrorPattern 的原生 Plane、PatternFeatureArray 和 GeometryPattern；使用 native `IsSame` 验证 seed/plane，不用名称或坐标相同代替对象身份。
2. 完整的 10 个面，两个圆柱壁位于 X=±10、Y=0、半径 2、轴向 Z；侧壁面积必须对应当前深度；两盲孔底面位于 Z=当前深度，面积各 `4π`。完整外边界与 12 条外框边同时匹配。
3. 实体数 1；体积 `18000−8πd`，表面积 `5400+8πd`；质心 X/Y=0，Z=`(90000−4πd²)/(18000−8πd)`。
4. 原树的每项对象身份、名称、类型与顺序不变；不能将删除重建的等形镜像视为成功。
5. AccessSelections 前后的编辑对象、前台文档、配置、dirty、选择和几何恢复。stamp 完整记录，候选只接纳增量 0 或 2，其他增量拒绝；这是待原生校准的严格窗口，不是镜像已实测结论，更不表示访问/释放是纯读。

AccessSelections 一旦尝试，即使返回 false 或抛异常也只执行一次 ReleaseSelectionAccess；不重试、不自动清选择、不 Undo、不 Save。首错独立保留，释放/恢复错误记入 `cleanup_errors`。释放成功并不自动代表状态恢复。

`mutation` 仍描述 seed setter；额外的 `observation_may_have_changed` 表示发生过镜像选择访问。因此 `staging_attempted=false` **不等于整个操作绝对零状态变化**。观察失败或 setter 已尝试都会作实体句柄退休处理。写后验证失败保留 committed/可能修改标志，不宣称模型已回滚。手工/外部变化导致状态漂移时拒绝而不补偿。

公开 `feature.inspect` 未增加隐式 AccessSelections。只读重开专项使用显式、受保护、可失败的内部探针；若真实 SOLIDWORKS 不允许只读访问，不转成可写、不降级为只比几何，而是保留失败证据交回。

## Windows 专项（仅编写，未执行）

脚本：[`verify-mirror-seed-depth.py`](../../scripts/ci/verify-mirror-seed-depth.py)。由外部调度准备已有、独占、daemon-owned Windows host。脚本不启动/停止宿主，不派发工作流；不修改安装样件；每次必须使用新的输出目录。只关闭专项自身创建/打开的文档，不删除文件。宿主自然退出、退出码、强制退出标志及完整原生 trace 由 Codex 单独收集。

在指定原生时段，每个 route（cli/sdk/mcp）分别执行一个 save 阶段，再在**不同 PID 的独立只读 reader** 执行 reopen 阶段。以下路径为原生执行机器自行指定的测试目录，不是本轮本机调度指令。

```powershell
python scripts/ci/verify-mirror-seed-depth.py --route cli --source-head <完整候选SHA> --phase save --endpoint <writer-endpoint> --output-dir <新的writer目录>
python scripts/ci/verify-mirror-seed-depth.py --route cli --source-head <同一SHA> --phase reopen --endpoint <reader-endpoint> --writer-directory <writer目录> --output-dir <新的reader目录>
```

SDK 和 MCP 各用自己的全新 writer/reader，替换 `--route`，不能借用 CLI 的模型和回执抵数。

- save：公开创建 seed 和原生镜像；记录三路拒绝/租约竞争、4→6→4 的每步合同和实测；同树身份不变；另存原生 SLDPRT 并记 SHA-256，关闭文档。
- reopen：核对 writer 阶段、路线、源码声明、文件哈希及不同 PID；实际 resolved/read-only/非 view-only 打开；重新解析本进程唯一 Cut/MirrorPattern 与 Right，并读取定义关联和最终 4 mm 几何；关闭后再次核对文件哈希。
- 不跨进程复用旧 feature ID/COM 对象；树名称比较只作结构证据，不能冒充持久引用验证。本候选不承诺同名替换件的跨进程持久身份。
- `source_head_expected` 是调度者传入的预期 SHA，不是安装包已验证的证明；另记本地安装合同文件摘要。验收者必须将源码 SHA、安装 wheel 摘要和逐文件比对与所有原始回执绑定。
- 每阶段 `success=true` 也只表示该阶段，`native_acceptance_passed` 固定为 false；独立审查、原件与宿主退出未齐全前不得提升为原生通过。

## 本地复现与整合面

```sh
PYTHONPATH=src:tests python -B -m unittest test_mirror_seed_depth
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -IB scripts/ci/verify-sdk-types.py
```

独立文件：合同/几何判据、Windows 适配器、daemon 桥接、专项和测试。公共手工改动仅注册入口、CLI 参数、结果模式与深度写入器的可选钩子；另有生成 SDK 两文件和简短交接/路线索引。无工作流修改，不增加菜单创建覆盖计数。

遗留：本机测试与普通 CI 不能证明 native API 返回形态、树文件夹白名单、释放恢复、动态传播、保存重开或自然退出符合预期。首次原生遇到未知行为必须保留首错，由 Codex 复核再决定是否扩展；禁止为追求通过绕过校验。
