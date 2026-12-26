# 在当前零件的内存副本上试改

`document.preview-experiment` 和 `document.apply-experiment` 使用同一工作进程、同一已打开零件和同一租约。预览会把当前模型写到随机私有临时目录，完成试改和体积比较后关闭并删除副本。应用只在当前原件的内存中重放同一计划。需要持久化时，检查应用结果后单独保存。原来从只读磁盘件开始的[变量预览](variable-preview.md)仍使用原流程和独立凭据。

> **超时处理**　`WorkerTimeout` 可能发生在原生操作尚未结束或已经写入时。不要重发预览或应用。守护进程保留本次工作进程，等它结束当前调用和清理。在同一会话用新请求 ID 调用 `document.list`，若收到 `ExperimentRecoveryRequired`，稍后再用新的 ID 读取清单。迟到的回执和预览凭据不会交给清单请求。清单成功后仍须检查文档身份、戳、修改状态和租约。若收到 `ExperimentHostUncertain` 或工作进程断开，应先独立检查原进程和文档，不能假定回滚、已保存或仍然可写。

## 请求

仅限 daemon 自有、隐藏且只打开一个可写实体零件的实例。先通过 `document.inspect(detail="structure")` 取得配置名称与顺序，使用 `document.diagnose(parametric=True)` 取得目标名称、类型、压缩状态或变量原始表达式。所有调用都绑定明确的文档 ID、更新戳和租约。以下示例的 `client`、`doc_id`、`stamp` 和 `lease_id` 已由调用方取得。

```python
ctx = dict(document_id=doc_id, expected_update_stamp=stamp, lease_id=lease_id)
plan = dict(configuration="默认", configurations=["默认", "对照"],
            source_modified=True, scope="active-configuration",
            feature=dict(name="圆角1", kind="Fillet",
                         expected_suppressed=False, suppress=True))
trial = client.document.preview_experiment(**ctx, **plan, prepare_apply=True).require_result()
print(trial["activation"])
print(trial["added_mm3"], trial["removed_mm3"], trial["net_mm3"])
```

核对体积、`discarded`、`source_unchanged` 和 `cleanup_errors`。仅当决定应用时执行下一步。

```python
result = client.document.apply_experiment(
    **ctx, **plan, preview_id=trial["preview_id"]).require_result()
print(result["volume_mm3"], result["document"]["update_stamp"])
```

CLI 命令为 `swcli document preview-experiment` 和 `swcli document apply-experiment`，两者均需 `--document`、`--if-update-stamp`、`--lease` 和 `--plan`。计划用 JSON 对象表达，预览时可加 `"prepare_apply":true`，应用时换为 `"preview_id":"xp-…"`。MCP 通过 `execute` 传同名操作和 `parameters`，上下文字段放在外层。凭据只交给原会话，勿将带凭据的请求、响应或日志公开。

| 计划 | 适用范围和核对内容 |
| --- | --- |
| `feature` | 仅当前配置。指定一个名称唯一、类型匹配、持久引用可双向核验的已有特征。通过 `SetSuppression2` 按名称指定当前配置，复查所有配置上该目标的压缩状态、当前配置的特征树和方程。可选类型见请求 schema，包含圆角、倒角、切除、阵列等。禁止同值、连带压缩其他树项或无法解析的引用。解除压缩同样要求原生持久引用状态正常。 |
| `dimension` | 仅当前配置。按特征名称、原生类型、尺寸名称、旧值和目标值选择一个已有驱动长度。要求所有配置上的目标特征都未压缩。活动配置须为单实体，试改必须产生可测量的材料差。 |
| `changes` | 将 `feature` 替换为 `"changes":[{"name":"depth","expected":"\"depth\"=10","value":12}]` 并设置 `"scope":"all-configurations"`。复用 `document.set-variables` 的字面量或单个首项系数检查。影响所有配置，只有当前配置执行重建和几何验证。 |

## 已有特征的驱动长度

`dimension`、`feature` 和 `changes` 三选一。沿用上面的预览和应用调用方式，例中的尺寸完整名称为 `D1@草图1@零件1`，特征为二维草图。必须使用实际名称和配置清单，不能靠编号猜测对应关系。

```python
plan = dict(configuration="默认", configurations=["默认", "对照"],
            source_modified=True, scope="active-configuration",
            dimension=dict(name="草图1", kind="ProfileFeature", parameter="D1",
                           expected_mm=16, value_mm=20))
```

宿主交叉检查目标特征的持久引用、尺寸所有者、长度类型和尺寸对象身份。拒绝参考尺寸、角度、只读、方程或设计表控制，以及无法明确读出的控制状态。旧值和新值均为正数，毫米绝对容差为 0.000001，两个目标区间不能相交。按 `configurations` 顺序读出 `before_mm` 和 `after_mm`，要求非活动配置值逐一不变。只调用一次当前配置的 `SetSystemValue3` 并检查整数 `native_status=0`，随后强制重建、重读尺寸和树。试改与显式应用各执行一次上述过程。

尺寸凭据在同一宿主内保留试改前、后实体的独立临时副本。重放前核对原件，重放后核对试改结果，均比较质心和体积并对临时实体求交。`trial_difference_mm3` 是应用结果和试改结果各自体积与交集体积之差的绝对值中的较大者，须不超过 0.000001 mm³。几何漂移可能在写入后才被发现，仍按已尝试修改处理。这个比较不能证明面 ID 稳定或给出逐点误差上界。

## 状态和边界

- 接受未命名的新件、已保存的干净件及有未保存修改的已命名件。要求 `source_modified` 与实读一致。按原生顺序提供全部 1 至 32 个独立非派生配置。拒绝设计表、链接方程、已检出的外部或辅助引用、回退、活动草图、选择、待重建或诊断异常。仅使用可信独立模型。未命名件没有可检查的磁盘依赖图，保存的临时副本打开后再查其文件依赖。
- `save_attempted/api_saved/save_errors/save_warnings` 只描述临时 `SaveAs3` 的 Silent + Copy 调用。`snapshot_sha256` 属于临时文件。调用失败、出现警告、文档被重新命名、修改标志或更新戳变化时停止，不尝试其他保存方式。已命名件另查原路径、文件身份、时间和内容摘要。副本必须可写、完全解析、未修改，初始双向体积差各不超过 0.000001 mm³。
- `copy_attempted` 表示尝试修改副本。`source_unchanged` 仅覆盖受检的文档状态、配置、树、方程和磁盘身份。活动配置用现有[实体体积算法](volume-diff.md)核对，保留该算法的实体和面数上限。应用后体积与预览比较，绝对容差 0.00001 mm³，相对容差 1e-9。相同体积不证明局部工作面等价。其余配置不切换、不测几何。
- 默认不发凭据。每个工作进程仅保留最新一次成功准备的试改，五分钟到期。关闭文档、租约到期或释放也使其失效。进入宿主后，凭据和会话匹配即消耗，后续核对失败也不能再用。入口旧戳或租约拒绝可能先发生。应用需要新请求 ID、完全相同的计划（含数值表示）、原文档 ID、更新戳和原租约。应用不覆盖磁盘。若 `attempted` 或 `may_have_changed` 为真，先检查原件，不能假设撤销或自动重试。
- 若原件或副本身份、打开状态、文件版本无法确认，可能保留临时文件或文档。检查首错和 `cleanup_errors`。不能用文件名推断所有权。
- 离线负例覆盖新预览替换旧凭据、真实注册表释放租约、同名配置 ID 改变、写前切换同名文档、写入中切换后禁止继续重建及旧凭据重放。工作目录恢复抛错时保留首错，不签发凭据。

## Windows 专项入口

首次 Windows 单配置圆角试改在副本打开后以 `preview ownership changed` 拒绝。临时保存成功，试改写入未开始，关闭与原件状态复核未通过，监督强制收尾。原始跟踪过滤了属性读取，离线回放中应用可见性检查提前拒绝可以重现调用序号和清理错误，仍缺实际返回值。不能据此认定可见性变化原因或允许继续写入。

第二轮独立新件的 `experiment-ownership` 记录确认，打开副本前应用和原文档都隐藏，`GetDocumentVisible(1)`、`UserControl`、`UserControlBackground` 均为真。打开后应用和两文档都变为可见，后三项仍为真，双向身份和活动副本匹配。该轮在试改前按可见性条件拒绝，监督强制收尾。上述读数不能排除外部接管。

第三轮仅在启动时绑定的自有隐藏宿主上，核对进程、原件、租约、空选区和单文档清单。若新零件默认可见，仅围绕一次副本打开调用 `DocumentVisible(False, 1)`，读取 `GetDocumentVisible(1)` 确认真正生效。无论成功、失败或设置调用异常，均在 `finally` 中核对同一宿主、恢复原策略并回读。策略原本为假时不调用设置方法。恢复有异常则保留首错和清理错误，拒绝写入并停止工作进程继续接单。此操作不设置应用或现有文档的 `Visible`，不修改用户控制标志。

第三轮 Windows 新件在 `masked` 和 `afterOpen` 阶段保持应用与两文档隐藏。显示策略从真改为假并恢复为真。副本身份正确，但 `activeSource` 双向均为 1，`activeCopy` 双向均为 0，试改在写入前拒绝，监督强制收尾。

第四轮独立新件使用动态分派激活，返回对象与副本双向相同，与原件双向不同。激活后副本确实活动，应用及两文档仍隐藏，两件更新戳均保持 148。但状态保留传入的 `-2147483648`，无法证明原生状态为 0。该轮在试改前拒绝，显示策略已恢复，监督强制收尾。仅靠这份记录不能区分动态分派未传回状态和宿主实际未写状态。

第五轮独立新件改用显式类型调用，返回两项元组，首项为副本调度对象，活动文档也是副本，原件和副本均保持隐藏。第二项仍为传入的 `-2147483648`。本轮按原规则在试改前拒绝，不能推断原生状态为 0。

当前候选仅在副本未激活、原件仍是唯一活动对象时尝试一次 `ActivateDoc3`，继续限定新零件隐藏。以生成的副本文件名（带扩展名）为参数，传入 `UseUserPreferences=False`、`swDontRebuildActiveDoc=1`，检查返回对象和原始状态。按装机类型库查询 `ISldWorks` 接口并调用一次 `InvokeTypes`，DISPID 306，第四参数为 `VT_BYREF | VT_I4`、输入输出标志 3，传入上述整数标记。仅接受两项元组，首项为原生调度对象，次项为整数。查看 `activate.arity`、`activate.document` 的返回类型及 `activate.status`。激活调用或状态检查失败时，通过 `activationFailure` 记录实际活动文档、可见性与更新戳。禁止回退到动态调用。空返回、非法类型、重建警告 2、错误或前景与预期不符均拒绝。已活动的副本直接核验，不再调用激活。禁止通过重新隐藏窗口、重试或后台改写来恢复。

`beforeActivate` 和 `afterActivate` 核对两文档的更新戳、待重建状态、配置、选区、修改标志、绑定租约、文档身份、文件版本与可见性。`activate` 记录状态和返回对象的双向身份。随后还原显示策略，只有在 `restored` 再次确认隐藏和副本活动后才能试改。关闭也要求两文档和活动副本一致，关闭后核对原件重新活动。未证明归属时保留临时文件和文档，交给独占监督处理。

预览回执中 `activation.verified_by` 为 `already-active` 时未调激活，`native-status` 表示明确返回整数 0，`unverified` 表示未完成核验。仅当精确整数哨兵原样返回时，允许独立核验。此时 `status=-2147483648`、`status_returned=false` 保留原始观察，成功依据为 `hidden-pair-postconditions`。这一判定限独占隐藏的 33.5.0 宿主，`UserControl` 与 `UserControlBackground` 均持续为真，新零件可见策略必须从真变为假并恢复为真。原件和副本是仅有的两份文档，返回对象及活动文档均双向指向副本并排除原件。两件均须无选择、无待重建、无诊断问题或截断，诊断扫描数与完整树一致。试改前重新核对身份、路径、配置、修改标志、文件版本、更新戳和初始几何。回执 `postconditions` 列出版本、配置、两件更新戳和修改标志以及各项证明。SDK 样例在显式应用前再次核对回执。下述单配置新件已通过这条独立核验路径。

第六轮独立新件的类型化状态仍为上述哨兵，隐藏双文档独立核验、临时压缩和重建通过，原件未变且副本文件已删除。随后删除临时目录出现 `WinError 32`。该轮没有记录工作目录，无法确定占用者。预览整体失败，未签发应用凭证。

当前候选在保存副本、打开、激活及关闭前后读取 CAD 与 Python 的工作目录。查看原生跟踪 `experiment-ownership` 下的 `cwd.*.workerUnchanged`、`cadOriginal`、`cadSnapshot`，仅记录比较结果。仅在自有调用使 CAD 工作目录切到本轮新建目录、独占隐藏的原件重新成为唯一活动文档且身份和内容未变时，才按类型库方法 87 调用一次 `SetCurrentWorkingDirectory` 恢复原目录。要求返回真、方法 86 读回原目录并再次验证原件。不修改 Python 工作目录。路径身份不明、出现外来目录、用户接管或回读不符均拒绝。只删除核验过的副本和本轮空目录，禁止递归、跟随重解析点或忽略删除失败。`discarded=true` 仅证明副本文件已删除，仍须核对整体成功和空的 `cleanup_errors`。

## Windows SDK 实测结果

八份成功归档均通过 CRC 和退出记录核对，任务与 CAD 退出码均为 0，无强制收尾。七个阶段由公开 Python SDK 调用独占隐藏宿主，另一个阶段直接用原生 API 制备双配置样件。SDK 宿主为 Windows 简体中文 SOLIDWORKS 33.5.0，未挂接用户交互实例。三组预览均通过 `hidden-pair-postconditions`，每组只在试改副本和显式应用原件时各修改一次、各强制重建一次。另存均无错误或警告。三次重开都由不同的新 CAD 进程读取同字节副本，实际为完全解析、只读、未修改。以下证据不覆盖 CLI、MCP 实机执行、用户接管拒绝、变量计划或多配置尺寸编辑。

### 未保存单配置零件

新件圆角未压缩、戳 148、体积 11991.415926535898 mm³。临时副本打开后 CAD 工作目录首次切入临时目录，关闭后仍在其中。恢复调用返回真，随后两次读回原目录，删除空目录成功。预览前后原件状态和体积不变，预估增加 8.584073464100584 mm³。一次显式应用后圆角已压缩、戳 164、体积 11999.999999999998 mm³。显式另存错误和警告均为 0，独立新宿主只读完全解析，文件摘要不变，圆角保持压缩，单实体体积相同。保存件 SHA-256 为 `69705e7aac033b6611a9eb8a496e1b112e37dc142a6e3fcf4bda17aa3e4e2fda`。

### 双配置零件及制样边界

SDK 从空白零件生成仅有“默认”配置的圆角种子，SHA-256 为 `7ffe31c760626fdc5f0324803e324ae3e202e42e029aca40b233a21baf6b32b1`。另一个独占进程对种子的独立副本直接调用 `ConfigurationManager.AddConfiguration2` 新增非派生配置 `ExperimentControl`，重建并保存。种子摘要未变。SDK 接收的双配置输入摘要为 `e0fd5925c0509c36786900b5196bbde4e42eb8acf8f40f5a603b077636a17336`。新增配置这一步仅属于原生制样。

首轮双配置 SDK 预览成功，但专项脚本逐位比较体积，11991.415926535898 与 11991.4159265359 mm³ 不完全相等，整轮失败。未请求应用。专项脚本现对重复测量的体积、面积和各质心坐标分别采用绝对容差 0.000001，单位依次为 mm³、mm² 和 mm。要求数据有限、字段完整且都为单实体，文档状态、配置及目标名称仍按原值比较。该调整不改变产品准入或历史结果。

修正夹具后，在同字节新副本上完成双配置 SDK 预览、应用及独立重开。活动配置是 **`ExperimentControl`**，非活动配置是“默认”。两次请求和预览前、预览后、应用后、独立重开的读取均对应相同顺序 `["ExperimentControl", "默认"]`。预览前后文档未修改、戳 165，活动配置圆角未压缩，体积均为 11991.415926535898 mm³。预览增加 8.584073464100584 mm³，移除量为 0。显式应用后戳 182、圆角压缩、单实体体积 11999.999999999998 mm³。双配置输入摘要不变，另存件 SHA-256 为 `1ca6414fa29176f9bb23352ef6a511f0a745e486aebb860313c5527b7a9f577e`。重开后活动配置、目标压缩状态和体积与保存前一致。

宿主在预览和应用中校验配置清单、配置 ID 及各配置上目标特征的压缩状态。写入阶段原生跟踪记录了 28 次 `IsSuppressed2` 调用，宿主要求非活动配置目标压缩状态保持不变。跟踪未逐项保存这些调用的原始布尔值。独立重开只核对配置清单及活动配置，没有切换到“默认”逐项检查其目标、树或几何，不能据此证明非活动配置保存后几何等价。

### 未保存单配置驱动尺寸

SDK 对偏心圆柱试改直径。预览前后直径均为 16 mm、戳 144、体积 2010.619298297468 mm³。预估增加 1130.9733552923285 mm³，移除量为 0。应用后戳 159，直径 20 mm，`trial_difference_mm3=0`。保存件 SHA-256 为 `8bfae25778444d6f247044e6e2542ba137575694796423c22650b3a833ddc602`。独立重开后通过公开接口重新发现吸收草图和驱动直径，读到 20 mm，实体数 1、体积 3141.5926535897966 mm³、面积 1256.6370614359182 mm²，质心约为 (3, 4, 5) mm。重开后重新发现尺寸，不依赖跨进程复用旧尺寸句柄。

## 阶段与输入

每阶段由外层监督启动独立空宿主，提供空工作目录，任何输入仅由上阶段成功的合成件复制得到，连同同名 `.sha256` 一起传入。SDK 驱动入口是 `scripts/ci/verify_experiment_130.py` 的 `run(mode, endpoint, base, record)`。每阶段出现首错即停，未知写入留给监督处理。

1. `write` 从未保存新件创建 40 × 30 × 10 mm 凸台和 R2 竖边圆角，预览压缩、检查原件，再显式应用并另存 `experiment.SLDPRT`。预期增加 40(1−π/4) mm³。下一独立宿主 `read` 对另存件只读重开，核对特征、体积和文件摘要。
2. `seed` 生成带未压缩圆角的 `seed.SLDPRT`。公开 SDK 没有新增配置操作，制样使用 `scripts/ci/direct_experiment_130.py` 的 `run("dual", app, base, record)` 在独立副本中新增第二个非派生配置并保存为 `dual.SLDPRT`。随后 SDK `multi` 只在传入的合成副本上试改和显式应用，另存为 `experiment.SLDPRT`。最后 SDK `readmulti` 只读重开，核对当前配置和两配置清单。非活动配置的目标状态由试改、应用阶段检查。
3. 独立的 `dimension` 模式只用 SDK 从空白件创建偏心圆和直径驱动尺寸，拉伸 10 mm。预览直径 16 → 20 mm，增加 360π mm³。复核原尺寸及测量未变，显式应用并检查直径、面积、体积和双向体积差，再另存 `dimension.SLDPRT` 及 `dimension.sha256`。下一独立空宿主用 `dimension-read` 只读重开同字节副本，重新发现吸收草图及直径，复核实体测量和文件摘要。此模式仅覆盖单配置草图尺寸，多配置长度和其他特征仍需另做原生验证。
