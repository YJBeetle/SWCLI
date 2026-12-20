# 零件拓扑计数

开发分支的 `entity.counts` 只读当前配置，适用于 1 至 4 个实体且无曲面体的零件，包含隐藏实体。它不激活零件，不申请写租约。使用同一个文档 ID 和更新戳继续读取，避免在模型变化后沿用预检结果。

```shell
swcli entity counts --document "$DOC" --if-update-stamp "$STAMP" --json
```

```python
counts = client.entity.counts(document_id=doc_id, expected_update_stamp=stamp).require_result()
if counts["count_checks"]["list_faces"]:
    faces = client.entity.list(kind="face", document_id=doc_id, expected_update_stamp=stamp).require_result()
```

MCP 可用 `execute` 调用 `entity.counts`，参数对象为空，文档和更新戳在外层传入。

`bodies` 中的面数、边数按首次读取的实体顺序排列，位置仅在本次结果中有效。宿主再次读取实体，按原生身份双向核对归属和计数，不请求面或边数组，不分配几何句柄。计数漂移、身份不明或文档状态变化时拒绝返回部分计数。数量相等仍可能发生拓扑变化。

| `count_checks` 字段 | 判断条件 |
| --- | --- |
| `limit` | 默认完整枚举上限，当前为 64 |
| `list_faces` / `list_edges` | 单实体且对应数量为 1 至 64 |
| `surfaces` | 每个实体至少一个面，总面数不超过 64 |

这些字段只判断当前数量是否适合默认请求。调用方另设更小上限时需自行比较。实际查询仍会检查拓扑、状态和几何。此处不判断装配扫描资格，也不提供分页。

## 原生验证

产品提交 `c7f8877a`，本地 wheel SHA-256 为 `5a69f6e9aee55b043fd204e2a8f05c8727cac26486830d612caec4a390dd4287`。Windows x64、SOLIDWORKS 2025 SP5，公开 SDK 在两个独立进程中完整解析并只读打开三份自建样件副本。

| 样件 | 实体 / 面 / 边 | 后续核对 | 更新戳 |
| --- | --- | --- | --- |
| [六孔支架](profile-extrusion.md#跨四象限六孔支架) | 1 / 12 / 24 | 面、边完整列表与计数一致 | 146 |
| 30 齿直边试件 | 1 / 62 / 180 | 面数符合默认限制，边列表拒绝并报告 `actual=180, limit=64` | 157 |
| 三截面放样双实体 | 2 / 7 / 6 | 两种单实体列表的数量判断均为假，`entity.surfaces` 实读分别为 3 面和 4 面 | 178 |

三件的源文件和副本摘要、更新戳、修改标志均未变化。两轮进程正常退出。CLI 验证参数解析，MCP 验证调用转发。745 面、1001 边的计数及不取回数组的检查使用[模拟对象](../../tests/test_multibody_references.py)，没有据此推断大模型实机耗时。
