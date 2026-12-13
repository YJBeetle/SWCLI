# Y25 · 批处理引用类型与写入前校验候选

2026-12-14。基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`；候选分支 `codex/astra-y25-1214`。这是产品实现，不是原生验收通过或合并授权。Codex 负责原生调度、独立复核、整合与清理。

## 产品变化

1. `document.property-set` 增加可选 `expected_type: "text"`。使用它时必须同时提供字面量 `expected_value`，不支持其他类型期望，不执行类型转换。
2. 只要执行计划含 `$ref`，其中**所有** property-set（包括字面量 value、第一步、末步）自动发送 `expected_type=text`。调用者不能关闭或覆盖为其他值。普通直接 property-set 和无引用批处理不自动改变既有类型合同。
3. 宿主沿用当前目标文档、配置、租约、戳与 Get6/GetType2 观察，在调用 Set2 **以及提前返回 no-op 之前**检查同一 `before` 快照：名字、原值匹配，原生类型 text/整数代码 30，resolved、was_resolved=true、linked=false，raw/evaluated 为可编码且不含 NUL 的文本。未知、缓存、linked、非文本或不可读一律拒绝。没有新增 COM API、刷新、激活配置、修复或重建。
4. 守卫失败返回 `mutation.attempted=false, may_have_changed=false`，引用链保留此前回执并停止；后续保存为 not_executed。非文本终态不再需要等已调用 Set2 的回执才判 unknown。真正进入 setter 后发生异常仍保留可能变更，不重试、不回滚。
5. 引用类型报告为显式开启的附加信息，默认返回结构保持兼容。白名单仍仅三条：property.evaluated_value→value 为 `text`，sketch.sketch_id→extrude.sketch_id 为 `sketch-handle`，feature.feature_id→inspect.feature_id 为 `feature-handle`。不接受任意 JSONPath、数值/数组/对象引用或句柄与文本互换；不扩大原有有限建模计划。

## CLI / SDK / MCP

离线 CLI：`swcli batch-check plan.json --include-types --json`。
SDK：`check_batch(parse_batch_plan(plan), include_types=True)`。
MCP：`batch_check` 的参数 `{ "plan": [...], "include_types": true }`。
仅开启时 bindings 增加 `value_type`；这不是 live 类型探测，`live_state_checked` 永远 false。

直接带守卫写入：

```sh
swcli document property-set Label new --if-value old --if-type text \
  --document d-xxxxxx --lease l-xxxxxxxxxxxx --if-update-stamp 12 --json
```

SDK 的 `client.document.property_set(name="Label", value="new", expected_value="old", expected_type="text", ...)` 和 MCP 的 `execute(operation="document.property-set", parameters={...})` 传相同参数。用真实上下文替换上述示意 ID，不读取示意值执行。

引用计划保持现有语法：

```json
[
  {"operation":"document.property-add","parameters":{"name":"Source","value":"new"}},
  {"operation":"document.property-set","parameters":{"name":"Label","expected_value":"old","value":{"$ref":{"step":1,"field":"property.evaluated_value"}}}},
  {"operation":"document.save"}
]
```

宿主旧版本的严格参数校验会拒绝新增守卫；绝不去掉守卫重试。若先前 Source 已创建，它不会自动撤销。旧服务端拒绝但未提供 mutation 证明时，客户端仍保守报告 outcome_unknown，不凭错误文字推断零写入。

## 测试与证据分层

- `tests/test_y25_property_guard.py`：真产品 SDK/CLI/MCP 路由和宿主适配器配合合成 COM；类型、缓存、linked、不可读/no-op、三入口一致、64 依赖图、首步/中间/末步拒绝、已写前缀保留、旧服务端不降级、setter 异常不重试、无守卫非文本兼容。
- `tests/test_y25_windows_gate.py`：专项脚本自身负控；缺失/不完整 trace、setter/dirty marker 出现、未显式准入必须拒绝。
- `scripts/ci/verify-sdk-types.py`：再生一致、严格类型和消费者错误集合；expected_type 只有 text 可接受。
- `scripts/ci/verify-y25-property-guard.py`：交给 Codex 的**未运行** Windows 针对性原生入口。没有修改/派发工作流。

本地复跑（使用当前检出的隔离环境）：

```sh
PYTHONPATH=src:tests python -B -m unittest test_y25_property_guard test_y25_windows_gate
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -IB scripts/ci/verify-sdk-types.py
```

## Windows 专项交接（本轮 NOT_RUN）

仅由 Codex 在资源准入后使用候选 wheel 与本提交脚本；脚本拒绝非 Windows/非 isolated 模式，复用既有 owned-host 门禁，仅支持 native AMD64 Windows、SOLIDWORKS 33.5.0。ARM64 仿真不自动视为等效通过。确认无用户实例、全新 RUNNER_TEMP 直接子目录。先核完整产品 SHA、wheel SHA256 与构建来源。

```text
python -IB scripts/ci/verify-y25-property-guard.py --allow-native-write --product-sha <完整候选SHA> --wheel <候选wheel路径> --output <全新RUNNER_TEMP子目录>
```

脚本对比提供 wheel 内 Python 模块与已安装模块；SHA 参数仅记录为 `product_sha_supplied`，不是脚本自行证明的 Git 来源，仍需 Codex 核对构建产物与提交。原件保留：请求/响应、mutation/before、原生逐请求配对 trace、wheel/module 摘要、脚本摘要、模型摘要、首错/清理错、自然退出码/是否强退。

专项执行：自有新零件建立 integer 与 text 目标；引用链 integer 拒绝、保留先前 Source、save 不执行；SDK/MCP 直接 guarded set 同样拒绝；text 正例只调用一次 Set2，保存后同宿主只读重开并检查类型/原值及文件摘要。trace 必须有完整操作和 Get6/GetType2 记录，拒绝请求不能出现 Set2/Add3/Delete2/SetSaveFlag；不把“没有日志”当作零调用。

**证据边界仍保留：**

- 本轮只完成源码、合成 COM 与便携测试；未接触 VM/SSH/CAD，真实 Get6 BYREF、区域设置、类型读取、保存行为与退出均未证。
- Windows 脚本即使通过，也只声明 targeted evidence；同宿主只读重开不等于独立新进程重开。`independent_process_reopen=NOT_RUN, full_acceptance_eligible=false`，Codex 必须补独立读取与完整验收。
- “写前”指该守卫保护的 Set2/no-op 之前，不承诺整批事务、整个计划零写入，也不能隔离外部不守租约的人工/插件并发。已有 stamp/foreground/state 保护继续生效。
- 前缀语义矛盾的成功回执仍可能保留 succeeded，而错误附下一条 not_executed；本次不改变该恢复合同。要看整链、原始回执和首错，不能只数 succeeded。
- 没有开放通用引用、前向 DAG 重排、自动循环修复、数字类型转换或新的原生建模组合；菜单计数不变。
