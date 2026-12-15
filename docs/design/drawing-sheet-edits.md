# E22 图页重命名与重排产品候选

本页描述上游候选。当前隔离分支的[固定双页空图验证](e22-private-rename.md)仅供工作站实验，不能作为公共产品合入。

## 当前结论

**这不是已可用的原生重命名/重排功能。** 候选实现了真实 CLI、Python SDK、MCP 路由、严格合同、Windows 无写前检和单调用编辑状态机；Windows 适配器仅允许同进程元数据观察及精确 no-op。改变名称或顺序的请求固定返回 `DrawingSheetNativeUnverified`，不调用 setter，不保存，不启用任何绕过开关。

基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`。未改变既有 `drawing.sheet.list/current/activate` 的只读导航语义，未改工作流或菜单覆盖数。本候选不能合并为“原生编辑已验收”，不能据普通 CI 或合成后端测试声称 Windows 成功。

## 公开入口

| 操作 | 条件和结果 |
| --- | --- |
| `drawing.sheet.edit-inspect` | 明确文档和更新戳；读取有序 `{id,name}`、当前页 ID、只读标记，双读并校验同进程 COM 身份。读取可写或只读的干净副本。 |
| `drawing.sheet.rename` | 文档、戳、本人租约、完整旧 inventory、当前页 ID、目标 ID、旧名、新名；精确原名 no-op，否则原生证据阻塞。 |
| `drawing.sheet.reorder` | 同样的上下文与完整旧 inventory；`order` 必须为完整唯一 ID 置换；相同顺序 no-op，否则原生证据阻塞。 |

所有成功结果固定 `native_write_available=false`、`persistence_verified=false`。公开结果 schema 当前只接受 `changed=false`；无法伪造一个 changing-success 回执越过客户端校验。失败不发布已验证的 inventory、更新戳或 changed；写操作失败始终携带 mutation 和 cleanup_errors。

### CLI

以下 ID/戳仅为格式示例，须以当前会话实际观察替换。CLI `--expected-sheets` 拒绝重复 JSON 键和非有限数。

```sh
swcli drawing sheet edit-inspect --document d-abcdef --if-update-stamp 7 --json
swcli drawing sheet rename --document d-abcdef --if-update-stamp 7 --lease l-0123456789ab \
  --expected-sheets '[{"id":11,"name":"Sheet1"},{"id":22,"name":"定位-2"}]' \
  --if-current-sheet-id 22 --sheet-id 11 --expected-name Sheet1 --new-name 生产图-A --json
swcli drawing sheet reorder --document d-abcdef --if-update-stamp 7 --lease l-0123456789ab \
  --expected-sheets '[{"id":11,"name":"Sheet1"},{"id":22,"name":"定位-2"}]' \
  --if-current-sheet-id 22 --order 22 11 --json
```

后两条改变状态的请求预期退出 1；准确错误应为 `DrawingSheetNativeUnverified`。其他上下文错误可能更早拒绝；不能把任何失败一概当作专项通过。

### SDK

```python
from swcli.sdk import Client
client = Client(session_id="e22")
observed = client.drawing.sheet.edit_inspect(
    document_id=document_id, expected_update_stamp=stamp).require_result()
response = client.drawing.sheet.rename(
    document_id=document_id, expected_update_stamp=stamp, lease_id=lease_id,
    expected_sheets=observed["sheets"],
    expected_current_sheet_id=observed["current_sheet_id"],
    sheet_id=target_id, expected_name=old_name, new_name=new_name)
# Changing requests return a refusal. Inspect response.raw; do not retry.
```

`client.drawing.sheet.reorder(..., expected_sheets=..., expected_current_sheet_id=..., order=[...])` 使用同样上下文。方法和模型从公共 catalog 生成，不手改 SDK 生成物。保留错误对象，跨文档、错误 request_id、错误成功标记和矛盾 mutation 回执会被判为协议错误/结果未知。

### MCP

继续使用 `execute`，`operation` 取上述操作名，`parameters` 与 SDK 同名参数相同；`document_id`、`expected_update_stamp`、`lease_id` 在外层。无需新增 MCP 工具。`daemon.capabilities` 可发现合同，描述明确注明 native-blocked。

## 实现与拒绝边界

- [独立合同/编辑引擎](../../src/swcli/drawing_sheet_edits.py)：完整旧状态 compare-and-set、名称规范化碰撞、完整置换、双读、紧邻调用前租约重验、调用前 mutation 标记、单次调用和严格后验。
- [Windows 适配器](../../src/swcli/hosts/windows_drawing_sheet_edits.py)：按精确名称取 Sheet，再校验 `GetID/GetName/IsSame`；不用 GetViews 外层索引，不读取或猜测跨页 view 归属。原生 `Sheet` getter 的绑定异常直接拒绝，绝不尝试其他写绑定。
- [daemon 接线](../../src/swcli/daemon/drawing_sheet_edit_operations.py)：保留文档/会话/租约上下文，后处理失败保留首错和可能写入边界。无临时活动文档切换。
- 名称为候选保守策略，不是厂商完整规则：非空、最多 256 字符、无首尾空白和 Unicode C 类控制/格式/代理等字符；碰撞按 NFC+casefold，case-only/规范等价自改拒绝。
- Windows 前检拒绝非活动文档、dirty、view-only、Detailing、选择非空、format/view/sketch 编辑、错误更新戳。写接口拒绝只读文档。路径必须为规范化本地真实路径，非符号链接/网络共享/重解析点、单硬链接、大小 1 B 至 8 MiB；复用已有文件指纹防守，内容/文件身份变化拒绝。
- `GetID` 仅为文档范围内的短期观察，不是持久引用或写权限；对象同名同 ID 被替换也会因 IsSame 失败而拒绝。
- 精确 no-op 只证明调用时元数据和文件未变化；不证明源模型/视图/保存持久性，不能续用为编辑票据。当前 Windows 更改入口没有 `apply` 实现，硬拒绝在其前面，不存在隐式原生 fallback。
- 合成后端运行的是产品编辑引擎，覆盖 inactive/active rename、reorder、单调用和后验失败；它不进入 daemon 可选后端配置，也不作为公开成功回执。未来开启原生编辑必须同时实现已校准适配器、完整不变量与独立复核后调整结果合同，不是改一个布尔值。

## 本地测试

```sh
PYTHONPATH=src:tests python -B -m unittest test_drawing_sheet_edits test_drawing_sheets
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -IB scripts/ci/verify-sdk-types.py
python -B scripts/dev/generate-sdk.py --check
```

需在任务专用环境安装仓库及测试依赖（`pip install -e . 'mypy>=1.15,<2' 'PyYAML>=6,<7'`），否则外部类型负控无法解析 SDK。专项覆盖三前端真实路由、Windows 适配器零写/no-op、未知原生拒绝、名称/置换/旧戳/旧顺序/租约/上下文、同名同 ID 换对象、同路径换字节、故障不重试、归属/源/活动页漂移、伪成功与错误回执，以及 Windows 脚本的整条流程（合成运输层）。

## Windows 专项交给 Codex

[可执行专项脚本](../../scripts/ci/verify-drawing-sheet-edits.py) 是**公开拒绝与 no-op smoke**，不是原生正向验收或离线 checker。只连接明确指定的、由 Codex 独占启动且已打开两页以上干净可写绘图副本的 daemon；不启动 CAD，不附加其他实例，不创建/关闭文档，不保存，不停止 daemon，不清场。输出目录必须不存在且父目录存在。

```powershell
python -I scripts/ci/verify-drawing-sheet-edits.py --endpoint tcp://127.0.0.1:49181 --session e22 --document <当前文档ID> --stamp <当前戳> --lease <本人租约> --drawing <隔离副本绝对路径> --output-dir <新证据目录> --coordinator-owned-daemon
```

CLI/SDK/MCP 各执行：inactive rename 拒绝、reorder 拒绝、错误当前页和旧 inventory 拒绝、原名 no-op、同序 no-op；每步重新观察并核对绘图字节。任一不符合即停，保留首错和已完成回执，不继续写、不重试。脚本退出 0 仅代表 `refusal_smoke_pass=true`，固定 `native_edit_acceptance=false`。本任务未在 Windows 执行此脚本。

Codex 仍须监督独占、原生调用 trace 完整性、零 setter/save/activation、文档源文件、宿主/daemon/CAD 自然退出与清场。脚本并不独立证明没有未记录的 native 调用，也不证明自然退出。

### 原生更改的 P0 阻塞

1. SetName 完整签名/返回封送、活动和非活动页行为；ReorderSheets SAFEARRAY/布尔返回。
2. 多页全部 view 的真实身份、归属、源/配置/几何/属性不变量；不能 zip GetViews 与 tab 顺序，不能靠同名同形补位。
3. GetID 和 view 关联跨保存、完全关闭、不同 CAD 进程只读重开的实际范围。
4. 显式保存错误/警告、原生变更的唯一差异、活动页对象不漂移、文件及源摘要、完整诊断与自然退出。

以上全部没有本轮原生证据。不可依据 SOLIDWORKS 版本、请求自报 witness、JSON true、环境变量或本地测试开启 Windows setter。由 Codex 原生调度、复核整合和唯一清理；此候选未合 main、未发布、未清理。
