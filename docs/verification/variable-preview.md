# 在副本上预览变量变化

开发版 `document.preview-variables` 在一个请求内复制磁盘上的零件、比较初始体积、在副本中改变量并强制重建、[比较实体体积](volume-diff.md)，最后关闭并删除副本。成功时不会留下可继续编辑的试验文档。没有保存、自动应用或撤销原件的步骤。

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

此处的计划传递和磁盘核对由测试脚本完成。现有改参接口不要求提交预览凭据，无法单凭目标变量的旧值发现其他变量或外部文件变化。发生冲突时应重新读取并评估整个计划，不能仅刷新更新戳重试。本轮没有开放自动应用。
