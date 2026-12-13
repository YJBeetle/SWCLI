# Z26 参数化计划离线预检收紧

基线：`bfa9cc751798550769ff2d7ce00f8577a193b92a`。候选分支：`codex/astra-z26-1214`。
本轮交付的是产品代码与可运行测试，不是再次提交私有建议层。Codex 负责独立复核、原生调度、整合及唯一清理。

## 实现与边界

- 独立模块 `src/swcli/batch_preflight.py` 实现原始 JSON 数字守卫及完整建模计划的解析几何预检。
- CLI `batch-check`/`batch` 的 JSON 文件与 stdin 使用新 SDK `parse_batch_json(raw)`；接受 bytes 或 str，限制 1 MiB、1–256 步，拒绝重复键、非有限、无效 UTF-8/孤立 surrogate 和浮点 token 在最短十进制往返中改变数值。`4.000e1` 不会因拼写不同被拒绝。
- JSON 整数保持精确整数，尤其更新戳不经过 float；几何整数仍要通过工作域与无损 native 表示守卫。相比前轮建议层的全局 int→float 检查，这是有意避免误拒更新戳。
- SDK `check_batch(parse_batch_plan(decoded))`、MCP `batch_check(plan=decoded)` 检查已解码值，**不能恢复上游已经舍入或归零的原始 token**。MCP 不新增 raw JSON 参数、文件读取或执行工具。
- 矩形宽高与三种轮廓的拉伸深度均限定 `(2e-6, 1e6] mm`，矩形还须经过多边形退化验证。多边形所有坐标、胶囊起终点/圆心均在 `±1e6 mm` 内；非零毫米转米归零拒绝，米空间 ULP 不得大于观察容差。
- 胶囊圆弧做保守完整圆包络检查：按精确十进制有理数比较两端点相对圆心的半径平方与域内余量平方，取较大的半径。避免先算浮点半径再求和把域外微小增量舍入到边界；即使半径差仍在既有轮廓容差内也不放宽工作域。不仅检查端点，也不扩大为任意圆弧。
- 复用既有矩形、多边形、胶囊解析估算器核面积、体积、总表面积为正有限，质心为有限；不输出估算作为原生证据。
- 共享 `_batch_model.prepare_model_steps` 在返回计划前应用守卫，所以引用式 `Client.execute_batch` 在首个请求前也拒绝。**普通无 `$ref` batch、单操作执行、原生宿主守卫没有被本补丁全局替换**，不可把此结论推广到所有 CAD 写入。
- 原有文本属性计划、引用绑定、首步更新戳、可选 inspect/save 与错误对象不变。双孔板仍由现有 plan-plate/preview-plate 验证，不作为新 batch step 接纳。

这两个数值边界是离线工作域/可观察性策略，**不是 SOLIDWORKS 最大尺寸或最小内核精度的官方承诺**。离线成功只描述计划静态成立，仍保留 `offline=true`、`executed=false`、`live_state_checked=false`。不签发句柄/租约、不测量、不判活状态、不证明重建/保存/重开成功。合法的 `0.01 mm` 不会被猜成 `0.01 m`。

## 可复跑测试

在独立检出中安装项目开发依赖后：

```sh
PYTHONPATH=src:tests python -B -m unittest test_batch_numeric_preflight test_batch_numeric_mcp_stdio -v
PYTHONPATH=src:tests python -B -m unittest test_batch_check test_batch_inspect_preflight test_batch_contour_reference test_batch_polygon_references test_estimate_batch -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -IB scripts/ci/verify-sdk-types.py
```

类型检查使用与普通 CI 一致的 `mypy>=1.15,<2`，不是改变产品的 Python 3.9 最低合同。

新增测试覆盖三路正/负控、引用执行前零派发、输入不变、上下界、容差退化、自交、域外坐标、两类归零、双侧圆弧包络、bool/字符串/非有限、重复键、UTF-8/BOM、1 MiB 临界、步数、超大精确更新戳、单位意图和 SDK/MCP token 证据边界。核心预检测试守卫禁止网络、进程、daemon 调用/启动；离线入口还禁止路径翻译，执行 CLI 负控仅运行无路径参数的真实翻译函数。独立可选 MCP stdio 测试启动本机 MCP 子进程与本机伪 daemon 观察器，验证真实协议返回且观察器零请求，不启动 CAD。所谓“零派发”是离线可观察程序边界，不是已有 CAD 实例的前后测量。

本地首轮专项 32 方法通过（新增 11 个，相关既有 21 个）；SDK 生成、严格类型及 46 个消费者拒绝验证通过。前轮 116 份 raw fixtures 逐个校验 SHA256 后重放符合预期，其中接受 26、拒绝 90；文本属性计划有意保留，而不是照搬旧建议层的范围排除。首跑 mypy 使用了不兼容 Python 3.9 目标的 2.x，后对齐 CI 版本范围通过。Windows 脚本首次本机演练因标准 ctypes 初始化被挡而退出；已先初始化 Python API 句柄再安装不变的执行期守卫，第二次演练 10 方法通过。所有首错保留在私有证据中。

首轮本地全量（4427 方法）与中间提交 Windows CI 均发现旧预览测试把 `1e-7 mm` 极薄矩形作为正控，与新的最低尺寸策略冲突。没有绕过预检或放宽产品阈值：将比例绘图正控改为仍极薄但域内的 `1e-5 mm × 1e5 mm`，新增两轴下界/低于下界拒绝且不输出 SVG 的测试。预览脚本继续原样复用真实 `batch-check`；相关 16 方法复跑通过。最终提交的普通 CI 另行跟踪，不拿中间失败或演练宣称原生通过。

## Windows 专项入口（由 Codex 调度，默认不启动 CAD）

在候选完整 SHA 的干净 Windows 检出安装依赖后，指定真实完整 SHA 与**不存在**的报告文件：

```powershell
python -B scripts/ci/verify-batch-numeric-preflight.py --expected-sha <完整候选SHA> --report <新报告路径.json>
```

- 先验证 OS、完整 SHA、工作树干净及报告不覆盖；仅身份检查调用 Git。
- 标准库 ctypes 初始化 Python API 句柄后，在产品导入/测试前安装审计守卫，禁止网络、进程创建、后续 ctypes 动态库加载与 COM 导入。
- 执行真实 CLI/SDK/MCP bridge 测试，记录 Python/位数、系统标签、实际 SHA、源码 SHA256、方法数、失败/跳过及完整日志。失败、跳过或环境不匹配不能报通过。
- 只有真实 Windows、干净检出、无演练开关且测试通过才报告 `windows_verified=true`，其含义也仅为 Windows **离线**通过。`native_executed`/`native_accepted` 始终为 false。
- Mac/Linux 演练必须显式 `--allow-non-windows`；开发中有修改还须 `--allow-dirty`。任何演练均不能作为 Windows 或原生验收。报告使用独占创建，已有证据不覆盖。

如 Codex 决定做原生回归，须另行授权与独占调度，只先使用普通尺度已支持样件。负控先核候选写前拒绝，不向 CAD 试投极小/极大危险参数。原生范围仍需文档/配置/租约/更新戳核对、创建 trace、重建与真实几何/单位、保存后新进程只读重开、真实退出码和首错/清理错。离线正控的 `1e6 mm` 不构成相同尺寸原生创建授权。

## 本轮证据状态

本轮在 macOS 本地执行。没有接触 VM、SSH、CAD，没有新增原生通过记录，没有修改工作流、合 main、发布或清理。Windows 脚本在本机演练的结果只能作脚本预演；普通 CI 的 Windows portable 测试与该脚本的独立 Windows 执行须分别记录。具体候选 SHA、普通 CI 终态及原始日志见任务私有状态文件，由 Codex 复核后整合。
