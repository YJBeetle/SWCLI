# E22 双页空图副本活动页改名

普通安装候选仅对两份已核验的空白工程图副本允许一次活动页改名。**不适用于任意空图、其他工程图或重排。** 模板须与下表逐字节一致，自行按同样外观重新绘制或另存的文件不具备同一来源。安装包不附带这两份文件。没有对应原件时仍可检查元数据和执行精确 no-op。

| 原始有序页名 | 允许改名的活动页 | 字节 | 模板 SHA256 |
| --- | --- | ---: | --- |
| Sheet1、E22-Blank-2 | 第二页 | 26553 | `fdccf0b4daeca9ec8186e6984c7803ca073a4d4899fb96902c76d7a2207c0b8f` |
| Alpha、Beta | 第一页 | 26896 | `b7b600cb0461edba2240bc0bb33fe1d2cb8ff389bfc0de2c92dbb9e7ccde9e44` |

## 创建工作副本

1. 选择本机固定磁盘上的任意目录。把已核模板放为 `Example.SLDDRW`，在同一目录复制到未占用的 `Example.copy.SLDDRW`。Example 可替换为其他文件基名。两者须为不同普通文件，不能是硬链接、符号链接、联网路径或重解析路径。不要打开原件。
2. 使用独占、隐藏、由 daemon 自建的 Windows 原生 AMD64 SOLIDWORKS 33.5.0 宿主。显式用 `document.open` 的 `mode=resolved`、`read_only=false` 打开工作副本，仅允许这一个文档。此类无模型视图的空图实际模式为 unknown，要求所有模型计数为 0、未启用 detailing 或 view-only、初始干净且无加载错误和警告。
3. 同会话读取页表并取得租约。新名仅允许 `[A-Za-z][A-Za-z0-9_-]{0,30}`，不得同名、仅变更大小写或与另一页冲突。页 ID 必须来自本次读取。改名前需处于正常图页状态，清空选择，不能在编辑视图、图纸格式或其他草图。
4. 成功改名的回执包含 `scope=active-blank-template-copy-v1`、`source_template_sha256`、`changed=true`、`native_write_available=true`、`persistence_verified=false`。只允许活动页名和内存脏标记变化，更新戳必须保持不变。不会自动保存、重排、激活或重试。单次绑定在原生调用前消费。
5. 核对成功回执的文档、页序、模板摘要及变更后，才可另行显式保存工作副本。保存前不在脏图上调用 edit-inspect。确认保存后使用 `document_after.modified=false` 和最终戳，再检查干净副本。不要把改名后的文件用作下一次开图的空白模板。

失败时检查 mutation、cleanup_errors 和保留的原始响应。未获明确成功或结果未知时不得自动重试写入、保存、回滚或放弃修改。即使开图失败未取得改名绑定，普通元数据观察仍按自身条件处理。

## 公开入口

| 操作 | 条件和结果 |
| --- | --- |
| `drawing.sheet.edit-inspect` | 文档和更新戳。读取有序页表、当前页 ID 和只读状态。要求图纸干净。 |
| `drawing.sheet.rename` | 文档、戳、租约、完整有序旧页表、当前页 ID、目标 ID、旧名、新名。除精确 no-op 外只支持上面的活动页。 |
| `drawing.sheet.reorder` | 同样上下文。order 必须为完整唯一 ID 置换。只接受原顺序 no-op。 |

### CLI

以下为第二份模板的格式示例，ID 和戳均须使用实际值。执行一个入口后不要在同一件上改用另一入口重复改名。

```sh
swcli drawing sheet edit-inspect --document d-abcdef --if-update-stamp 104 --json
swcli drawing sheet rename --document d-abcdef --if-update-stamp 104 --lease l-0123456789ab \
  --expected-sheets '[{"id":5,"name":"Alpha"},{"id":10,"name":"Beta"}]' \
  --if-current-sheet-id 5 --sheet-id 5 --expected-name Alpha --new-name Alpha_Reviewed --json
```

### SDK

```python
from swcli.sdk import Client
client = Client(session_id="e22")
observed = client.drawing.sheet.edit_inspect(
    document_id=document_id, expected_update_stamp=stamp).require_result()
target_id = observed["current_sheet_id"]
old_name = next(s["name"] for s in observed["sheets"] if s["id"] == target_id)
new_name = "Reviewed"
response = client.drawing.sheet.rename(
    document_id=document_id, expected_update_stamp=stamp, lease_id=lease_id,
    expected_sheets=observed["sheets"],
    expected_current_sheet_id=observed["current_sheet_id"],
    sheet_id=target_id, expected_name=old_name, new_name=new_name)
# 核对 response.raw，再另行决定是否保存。
```

`client.drawing.sheet.reorder(..., expected_sheets=..., expected_current_sheet_id=..., order=[...])` 使用同样上下文。方法和模型从公共 catalog 生成，不手改 SDK 生成物。保留错误对象，跨文档、错误 request_id、错误成功标记和矛盾 mutation 回执会被判为协议错误/结果未知。

### MCP

继续使用 `execute`，`operation` 取上述操作名，`parameters` 与 SDK 同名参数相同；`document_id`、`expected_update_stamp`、`lease_id` 在外层。无需新增 MCP 工具。`daemon.capabilities` 可发现合同，更改范围与其他入口相同。

## 验证与未覆盖范围

2026-12-15，主线整合候选 `a83a5b17` 的普通 wheel 在原生 x64 工作站经 SDK 完成一轮验证。非活动页含线的样件在改名前拒绝，未尝试写入。空图副本的活动页由 Alpha 改为 Alpha_Reviewed，另行保存。独立进程只读重开后两页依次为 Alpha_Reviewed 和 Beta，编号为 5 和 10，活动页仍为 5。保存件与重开副本 SHA-256 均为 `67cc49d8eb880c64bd945c2e0e14b7261365fea2e5e68323b4277c0245834e70`。本次未重复验证另一份模板或 CLI、MCP 的原生调用。

[结构检查与工作站复核](e22-private-rename.md)记录了早期两个候选的证据与正式驱动要求。页 ID 不作为跨进程原生对象身份。其他模板、含视图或引用的图纸、跨页归属、重排持久性和通用名称仍未开放。

```sh
PYTHONPATH=src:tests python -B -m unittest test_blank_sheet_rename test_drawing_sheet_edits test_drawing_sheets
python -B scripts/ci/verify-sdk-types.py
```
