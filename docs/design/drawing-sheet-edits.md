# E22 空图副本的活动页改名与图页重排

活动页改名仅允许在下表两份已核验的空白工程图副本上执行一次。图页重排采用[独立的副本与结构检查](#空白图页重排开发版)，请按对应入口准备文件。模板须与下表逐字节一致，自行按同样外观重新绘制或另存的文件不具备同一来源。安装包不附带这两份文件。没有对应原件时仍可检查元数据、执行精确 no-op 或按下文准备重排副本。

| 原始有序页名 | 允许改名的活动页 | 字节 | 模板 SHA256 |
| --- | --- | ---: | --- |
| Sheet1、E22-Blank-2 | 第二页 | 26553 | `fdccf0b4daeca9ec8186e6984c7803ca073a4d4899fb96902c76d7a2207c0b8f` |
| Alpha、Beta | 第一页 | 26896 | `b7b600cb0461edba2240bc0bb33fe1d2cb8ff389bfc0de2c92dbb9e7ccde9e44` |

## 创建改名工作副本

1. 选择本机固定磁盘上的任意目录。把已核模板放为 `Example.SLDDRW`，在同一目录复制到未占用的 `Example.copy.SLDDRW`。Example 可替换为其他文件基名。两者须为不同普通文件，不能是硬链接、符号链接、联网路径或重解析路径。不要打开原件。
2. 使用独占、隐藏、由 daemon 自建的 Windows 原生 AMD64 SOLIDWORKS 33.5.0 宿主。显式用 `document.open` 的 `mode=resolved`、`read_only=false` 打开工作副本，仅允许这一个文档。此类无模型视图的空图实际模式为 unknown，要求所有模型计数为 0、未启用 detailing 或 view-only、初始干净且无加载错误和警告。
3. 同会话读取页表并取得租约。新名仅允许 `[A-Za-z][A-Za-z0-9_-]{0,30}`，不得同名、仅变更大小写或与另一页冲突。页 ID 必须来自本次读取。改名前需处于正常图页状态，清空选择，不能在编辑视图、图纸格式或其他草图。
4. 成功改名的回执包含 `scope=active-blank-template-copy-v1`、`source_template_sha256`、`changed=true`、`native_write_available=true`、`persistence_verified=false`。只允许活动页名和内存脏标记变化，更新戳必须保持不变。不会自动保存、重排、激活或重试。单次绑定在原生调用前消费。
5. 核对成功回执的文档、页序、模板摘要及变更后，才可另行显式保存工作副本。保存前不在脏图上调用 edit-inspect。确认保存后使用 `document_after.modified=false` 和最终戳，再检查干净副本。不要把改名后的文件用作下一次开图的空白模板。

失败时检查 mutation、cleanup_errors 和保留的原始响应。未获明确成功或结果未知时不得自动重试写入、保存、回滚或放弃修改。即使开图失败未取得改名绑定，普通元数据观察仍按自身条件处理。

## 空白图页重排（开发版）

在独占隐藏的 Windows 原生 AMD64 SOLIDWORKS 33.5.0 上，使用空宿主打开一份专用副本。支持 2 至 16 张无格式 A4 空页，检查所有图页的伪视图、草图、块、图片、注解、表格、标题栏、模板和图页属性。不得包含模型视图、OLE 对象、活动选择或未完成的编辑，必须已经重建。最多 16 页用来限制每轮原生对象间双向比较的次数。不能将这种空图检查用于有模型引用的普通工程图。

1. 在固定本地磁盘上准备 `Job.reorder.SLDDRW`，将它原样复制到同目录新文件 `Job.reorder.copy.SLDDRW`，均须为普通独立文件且不超过 8 MiB。记录原件 SHA-256。图页名称无需匹配改名模板。保留后缀会让宿主在显式可写打开时读取同目录原件以核实身份和内容。
2. 按改名入口相同的打开模式，仅打开副本。使用 `drawing.sheet.edit-inspect` 读出完整有序页表和活动页 ID。同一会话取得写租约，传入文档 ID、更新戳、完整旧页表、原活动页 ID、目标 ID 全排列和小写原件摘要。未传摘要时只能执行同序 no-op。
3. 仅在全部检查通过后消费一次性绑定。宿主按目标顺序从已核对的旧页表构造名称数组，调用一次 `IDrawingDoc.ReorderSheets`。成功要求 `api_reordered=true`、`scope=blank-sheet-reorder-copy-v1`、`changed=true`、`document.modified=true`，名称与 ID 的对应、活动页、对象身份、图页属性、文件摘要和戳保持不变。调用返回 false 或后续检查失败时仍保留可取得的原生布尔值及 mutation。不得自动重试。
4. 重排只改内存。`persistence_verified=false`。需要持久化时单独调用 `document.save`，检查 `api_saved`、错误与警告，并使用 `document_after.modified` 判断保存后状态。保存、关闭后对同摘要文件在新进程只读打开，分别核对名称顺序、ID 顺序、活动页及修改标记。跨进程 ID 一致仅作数值对照。此前私有改名后又重排的保存件曾在打开时已标记为修改，不能据此推断单独重排的结果。

```sh
swcli drawing sheet reorder --document d-abcdef --if-update-stamp 104 --lease l-0123456789ab \
  --expected-sheets '[{"id":5,"name":"Alpha"},{"id":10,"name":"Beta"}]' \
  --if-current-sheet-id 5 --order 10 5 --source-sha256 "$SOURCE_SHA256" --json
```

SDK 和 MCP 使用 `source_sha256`。只读重开时如需诊断已经标记修改的图纸，可显式传入 `drawing.sheet.edit-inspect` 的 `allow_modified_read_only=true`，CLI 对应 `--allow-modified-read-only`。该选项仅允许观察，保留 `document.modified` 实值。页序匹配但打开即已修改，仍判持久化验证失败。未传选项仍要求图纸干净。

### 逐页重建选项与历史失败

仅在实际置换顺序且传入原件摘要时可指定 `rebuild_sheets=true`，CLI 为 `--rebuild-sheets`。不传时保持只重排。原生重排并核验成功后，按新页序依次激活每张非活动页，最后激活原活动页。每次调用一次 `ForceRebuild3(False)`，激活和重建前后均按同一更新戳、租约、图页身份和原始属性核对。`rebuilt_sheet_ids` 只列完成重建并复核的页。发生错误后停止，在仍能核准租约、图纸和活动页时才恢复原活动页，恢复失败不重试。重排和重建均不保存图纸。

在 Windows x64 SOLIDWORKS 33.5.0 中文版，原生制样和 SDK 写入使用三个空页。初始 ID 顺序 5、10、14，重排后为 14、10、5，活动页仍为 10。未调用逐页重建的首轮中，更新戳保持 105。保存成功，错误和警告均为 0，保存后修改标记为 false。独立只读进程首条打开回执的修改标记为 true。页名、页序、ID、活动页及文件摘要均匹配，持久化验收仍失败。与早期改名再重排的样件相比，此次未改名，故无需改名也能出现该现象。未证明原因。

原图 SHA-256 为 `22b7c0a3497eb100c60b4f71bd5702504ede462e96d9f24b307f19dd5afd803a`，保存件为 `5792f3dd83a470c5549c4a221d54c8e45727469af34d158dba7068a3a4d340ca`。制样和写入都已关闭文档，CAD 进程自然退出 1。读端因首次打开已修改而停止，文档仍在，监督器执行强制清理。三阶段均保留失败。

### 自建样件验收

由监督器在四个独立空宿主中依次调用下列函数。每阶段使用新目录，保留原始请求、响应及退出状态，失败不重试。客户端仅经公开 SDK 访问宿主。

1. `scripts/ci/direct_sheets_130.py` 的 `run("fixture", app, base, record)` 使用装机 GB 模板和原生 API 制作三页空图 `tabs.reorder.SLDDRW`，中页为活动页。另可选 `fixture2` 制作双页对照，保留模板原始首张名称，新增 Sheet2，首张为活动页。
2. `scripts/ci/verify_sheets_130.py` 的 `run("baseline", endpoint, base, record)` 仅输入原图，创建同字节工作副本并只读打开。检查修改状态、活动页、顺序和摘要。原图打开即修改时停止，不继续写入。
3. `scripts/ci/verify_sheets_130.py` 的 `run("write", endpoint, base, record)` 在仅含上述源文件的目录内创建独立副本，验证同序 no-op，再交换首末页，逐页强制重建并恢复原活动页，显式保存并关闭。成功才输出 `tabs.reorder.copy.SLDDRW` 对应的 `tabs.json`。
4. 同脚本 `run("read", endpoint, base, record)` 输入上一步的工作副本及 `tabs.json`，独立只读重开，检查页表、活动页、修改标记和 SHA-256。

新版脚本在关闭后确认空目录，等待两秒再复核文档目录和 SHA-256。制样进程另释放文档对象并处理 STA 消息。此举用来观察延后退出是否影响结果。监督器仍须检查保留句柄的实际退出码。[Windows 逐页重建与重开记录](../verification/drawing-sheet-reorder-159.md)中，三页空图保存后在新进程只读打开，原图和保存件均无修改标志，页序、活动页和文件摘要正确。只读对照、写入与重开三次 CAD 均退出 1，整轮仍判失败。

## 公开入口

| 操作 | 条件和结果 |
| --- | --- |
| `drawing.sheet.edit-inspect` | 文档和更新戳。读取有序页表、当前页 ID 和只读状态。默认要求图纸干净。 |
| `drawing.sheet.rename` | 文档、戳、租约、完整有序旧页表、当前页 ID、目标 ID、旧名、新名。除精确 no-op 外只支持上面的活动页。 |
| `drawing.sheet.reorder` | 同样上下文。order 必须为完整唯一 ID 置换。修改顺序须绑定空图重排副本及原件摘要。 |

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

[结构检查与工作站复核](e22-private-rename.md)记录了早期两个候选的证据与正式驱动要求。页 ID 不作为跨进程原生对象身份。其他模板、含视图或引用的图纸、跨页归属、重排持久性和通用名称均不在该次验证范围内。

```sh
PYTHONPATH=src:tests python -B -m unittest test_blank_sheet_rename test_drawing_sheet_edits test_drawing_sheets test_sheet_reorder_130
python -B scripts/ci/verify-sdk-types.py
```
