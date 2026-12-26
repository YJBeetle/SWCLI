# 在副本上预览变量变化

开发版 `document.preview-variables` 在一个请求内复制磁盘上的零件、比较初始体积、在副本中改变量并强制重建、[比较实体体积](volume-diff.md)，最后关闭并删除副本。成功时不会留下可继续编辑的试验文档。没有保存、自动应用或撤销原件的步骤。可另行[显式应用](#用一次性凭据应用预览)。

在隐藏的 SOLIDWORKS 实例中只打开一个已保存、干净、完全解析的只读 SLDPRT。要求单个非派生配置、无活动草图、无选择、无需重建。发现设计表、链接方程、外部文件引用或辅助引用即拒绝。仅用于可信的独立零件，这些检查无法把任意第三方零件隔离在安全沙箱内。

使用 `document diagnose --parametric` 读取当前配置与原始表达式，按原样保留空格。在同一会话取得文档租约。示例使用合成件配置 P0B。

```sh
swcli --session modeler document preview-variables \
  --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" \
  --plan '{"configuration":"P0B","scope":"all-configurations","changes":[{"name":"depth","expected":"\"depth\"= 10","value":12}]}' --json
```

```python
preview = client.document.preview_variables(
    document_id=doc, expected_update_stamp=stamp, lease_id=lease,
    configuration="P0B", scope="all-configurations",
    changes=[{"name": "depth", "expected": '"depth"= 10', "value": 12}],
).require_result()
print(preview["added_mm3"], preview["removed_mm3"], preview["net_mm3"])
```

MCP 使用 `execute`，操作名为 `document.preview-variables`，计划放在 `parameters`，文档 ID、更新戳和租约放在请求上下文。支持与 `document.set-variables` 相同的变量计划，禁止临时移动回退条。

- `copy_attempted` 表示是否尝试编辑临时副本。即使为假，也可能已打开副本。
- `source_unchanged` 为真表示已复核原件状态、配置、方程、文件 SHA-256 和活动文档。未能确认时为假。
- `discarded` 为真表示临时文件已删除。若身份或活动文档变化，无法证明安全关闭，或临时文件内容被改写，保留异常并查看 `cleanup_errors`。不要直接重试。
- 体积以 mm³ 表示，含隐藏实体。相同体积不保证局部形状或关联引用相同。初始副本的新增和移除量各不得超过 0.000001 mm³。求交不自洽时不输出体积。

### 试改期间的隔离和清理

开发版在每次变量写入和强制重建前复核宿主进程、文档清单、活动文档、更新戳及租约。中途接管会停止后续写入。应用失败时，结合 `completed`、`attempted` 和 `may_have_changed` 确认已完成的步骤及可能的部分修改。应用不自动保存或回滚。

只有在确认副本关闭、原件仍绑定且工作目录变化可归因于本次打开或关闭后，才允许在守护进程自有的隐藏实例内恢复原工作目录。附着的隐藏实例不能由预览重设工作目录。副本释放、目录恢复或清理失败会保留首错及 `cleanup_errors`，不发新凭据，工作进程须退出接单。请先检查未关闭的文档和临时文件。以上异常路径已用离线替身验证，尚待 Windows 实测。

## Windows 宿主验证

在 SOLIDWORKS 2025 上使用自建四孔板，只在制样阶段保存单配置样件。对公开操作调用 daemon 的操作分派函数并校验响应。CLI、SDK 和 MCP 另有本地参数和模拟传输测试，未逐个在实机上调用。

| 预览 | 新增 mm³ | 移除 mm³ | 公共体积 mm³ |
| --- | ---: | ---: | ---: |
| 10 → 12 mm | 620.929219 | 0 | 3284.646094 |
| 10 → 8 mm | 0 | 620.929219 | 2663.716875 |

两次结果都符合截面积 400 − 28.5π mm² 与另一个不变实体 180 mm³ 的解析值。减薄前先给出错误旧值 9，副本未写且丢弃成功。两轮更新戳均保持 341，原件未标记修改，文件摘要一致，CAD 自然退出 0。

保留两轮失败。放样件在变量编辑前出现交集体积超过原实体的异常，双配置件在复制前被拒绝。两轮测试原本期待正向结果，任务退出 1。尚未确定放样件测量差异的成因。

持有本地证据包时运行 `PYTHONPATH=src python scripts/ci/check_variable_preview.py <证据目录>` 复核摘要、原始回执、解析体积、拒绝与退出状态。

## 在同一隔离文件上显式重放计划

在 76d3bf0b 的 Windows 宿主上，先用只读方式打开自建四孔板的独立副本，预览 depth 从 10 改到 8 mm。确认临时文件已删除、源件状态和摘要不变后关闭只读文档。在同一路径以可写方式重开，重新注册文档、取得新租约并读取更新戳。测试脚本核对路径、磁盘摘要、配置、变量原值和初始体积后，才调用现有的 `document.set-variables`。两个阶段的更新戳碰巧同为 341，但文档 ID 不同，不能跨打开周期复用旧上下文。

| 实验 | 原生结果 |
| --- | --- |
| 重放相同计划 | 强制重建后更新戳 362。实测减少 620.929219 mm³，与预览及解析值一致。 |
| 可写重开后先将 depth 改到 12 mm | 旧计划携带更新戳 341 时得到 `DocumentUpdateConflict`。 |
| 在上述冲突样件中仅换为当前戳 362 | 原表达式仍要求 10，写前拒绝。变量保持 12，更新戳及体积未变。 |

两轮均在自建副本上操作，没有保存。关闭后文件摘要与原件相同，CAD 和计划任务自然退出 0。运行 `PYTHONPATH=src python scripts/ci/check_variable_replay.py <证据目录>` 复核。

此处的计划传递和磁盘核对由测试脚本完成。现有改参接口不要求提交预览凭据，无法单凭目标变量的旧值发现其他变量或外部文件变化。发生冲突时应重新读取并评估整个计划，不能仅刷新更新戳重试。这组历史实验没有调用后续新增的应用接口。

## 用一次性凭据应用预览

开发版 `document.apply-variables` 把核对工作移入宿主。默认预览仍只在临时副本中试改。要准备应用，请在预览计划内指定 `prepare_apply: true`。仅成功的准备操作会返回 `preview_id`。CLI 文本输出列出新增、移除、净变化与交集体积（mm³）。准备成功时还会显示一次性凭据，文本和 JSON 输出都应避免进入共享日志。每个工作进程只保留最近一份准备成功的计划，五分钟内有效。另一份成功的准备、工作进程重启或凭据过期都需要重新预览。

1. 保持同一 daemon 工作进程和会话，先在唯一的只读零件上预览。检查新增、移除和净体积是否符合预期。
2. 确认要应用后，关闭只读件，在同一路径完全解析、可写重开。读取新文档 ID、当前更新戳并重新取得租约。不要沿用旧文档的上下文。
3. 将 `prepare_apply` 换成返回的 `preview_id`，原样保留配置、作用范围、有序变量列表和旧表达式。使用新的请求 ID。凭据与会话匹配并进入应用处理后立即消耗，后续核对失败也不能复用。入口的旧戳拒绝可能先于凭据消耗。发生冲突请重新读取并重新预览。
4. 检查应用回执、特征诊断和所关心的工作面。此命令不保存，也不自动撤销。若 `attempted` 或 `may_have_changed` 为真，先检查当前文档，避免重复写入。

```sh
swcli --session modeler document preview-variables \
  --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" \
  --plan '{"configuration":"P0B","scope":"all-configurations","changes":[{"name":"depth","expected":"\"depth\"= 10","value":8}],"prepare_apply":true}' --json

# 检查预览并完成上述重开步骤，将返回的 preview_id 作为 PREVIEW_ID。
swcli --session modeler document apply-variables \
  --document "$NEW_DOC" --if-update-stamp "$NEW_STAMP" --lease "$NEW_LEASE" \
  --plan '{"configuration":"P0B","scope":"all-configurations","changes":[{"name":"depth","expected":"\"depth\"= 10","value":8}],"preview_id":"'"$PREVIEW_ID"'"}' --json
```

SDK 使用 `client.document.preview_variables(..., prepare_apply=True)`，重开后使用 `client.document.apply_variables(..., preview_id=preview["preview_id"])`。MCP 通过 `execute` 调用同名操作。凭据仅传给同一受信会话，避免记录到共享日志。

应用要求隐藏实例、单独打开的干净独立零件和同一配置。首次写入前再次核对路径、磁盘摘要、方程、活动文档及租约。写入使用预览时保存的计划，强制重建后对照方程和体积。前后体积分别与预览的交集加移除量、交集加新增量比较，绝对容差 0.00001 mm³，相对容差 1e-9。总体积一致无法证明局部形状一致。普通 `set-variables` 继续独立可用。

预览凭据还绑定磁盘文件身份。Windows 宿主从打开的文件句柄读取[卷号和 128 位文件编号](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_id_info)，同时核对[创建、变更及写入时间](https://learn.microsoft.com/en-us/windows/win32/api/winbase/ns-winbase-file_basic_info)、长度和 SHA-256。元数据变化也可能使凭据失效。原路径换入同字节文件时请重新预览。读取期间会复查文件版本，应用时还会在读取后复查活动文档、更新戳、未保存标记及租约。Windows 清理仅对通过身份和内容核验的独占临时文件句柄[标记删除](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfileinformationbyhandle)。身份无法确认时保留文件并返回清理错误。

Windows 实测中，临时副本的写句柄关闭时已采字段未变。试改前及清理时，已采字段仅见同一次 `ChangeTime` 前移。当时未记录文件属性，也未确定变化原因。现仅在宿主打开和关闭自有副本的前后允许该字段单独前移。两次读取各自必须稳定，卷号、完整文件编号、创建时间、写入时间、长度、属性、单链接和内容摘要都必须一致。试改前、关闭前和最终删除时仍严格检查当前阶段的全部字段。原件从准备预览到应用的核对不接受这项例外。修订后已在 Windows x64 的 SOLIDWORKS 2025 SP5 复验。

这些核对只覆盖各次读取时的状态。预览和重开之间不占用源文件句柄，磁盘核对和 SOLIDWORKS 写入也不构成原子事务。若首次写入后才发现变化，回执保留可能已修改的标记。后续显式保存独立进行，不沿用预览时的文件身份。

在 Windows 宿主操作分派入口复用上述四孔板。10 → 8 mm 实测减少 620.929219 mm³，重复提交同一凭据在写前拒绝。另一轮预览后先改至 12 mm，原更新戳被拒绝，使用当前戳时因零件已有修改再次拒绝。两轮均未保存，文件摘要不变，CAD 和任务自然退出 0。三客户端另做便携测试。上述重放脚本同时复核两组新旧实验。

### 文件替换的 SDK 专项入口

[验证脚本](../../scripts/ci/verify_variable_preview_sdk.py)仅使用指定摘要的单配置四孔板。每轮使用守护进程自有、独占、隐藏的空宿主和新的临时文件路径。脚本从 `daemon.health` 读取实际 CAD 进程 ID，在预览、应用前及结束时核对同一宿主。脚本只读取原样件，SOLIDWORKS 始终打开工作副本。由调用方监督进程并记录退出状态。

```sh
python scripts/ci/verify_variable_preview_sdk.py --endpoint "$ENDPOINT" --case replace "$PLATE" "$NEW_PART"
```

- `replace` 在只读副本关闭后，将另一份同字节、同写入时间的副本换入原路径。要求宿主明确拒绝并返回零写入，再次核对方程、体积、更新戳和未保存状态。文件锁阻止替换时终止该轮。
- `different` 在另一条路径重开同字节副本，独立验证路径冲突。该结果不能替代同路径换件验证。
- `apply` 在原路径重开，按预览应用一次 10 → 8 mm。核对重建、变量和体积后放弃自有副本的未保存修改。

三种情形均不保存。意外结果会立即停止，保留现场交由监督进程处理。脚本日志隐去预览和租约凭据。当前便携测试使用真实 SDK、模拟传输和临时文件。

### 三种重开结果

在 `786ca24a` 上使用同一版本的自建四孔板，三轮分别启动独立宿主。每次预览完成后，临时文档和临时文件均已清除，原件摘要保持不变。

| 情形 | 公开 SDK 回执 |
| --- | --- |
| 同路径、同字节和同写入时间，更换实际文件 | 文件身份或版本冲突，未发起修改 |
| 另一条路径、同字节 | 路径冲突，未发起修改 |
| 原路径和同一文件 | 按一次性凭据执行一次深度修改和强制重建，10 → 8 mm，预览净体积变化 −620.929219 mm³，复核通过 |

三轮均未保存，CAD、工作进程及任务自然退出 0。保留早期两次试改前拒绝。第二轮诊断显示临时副本的 ChangeTime 前移约 109 ms。两次均尚未进入换件步骤，监督程序强制结束了各自的 CAD 和工作进程，退出码 1。
