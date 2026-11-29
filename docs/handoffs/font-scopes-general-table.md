# General 表格字体

`document.font-scopes` 新增可选布尔参数 `include_general_table`。CLI 为
`swcli document font-scopes --include-general-table --document d-xxxxxx --json`。
SDK 使用 `client.document.font_scopes(include_general_table=True, document_id=...)`，
MCP 的 `execute` 使用同名参数。结果的顶层 `general_table` 是完整的
17 字段字体快照。该选项和 `include_linear` 可以独立或同时使用。

四个既有 `fonts` 键和值保持原语义。尤其 `fonts.tables` 继续读总表格
默认。Notes 写入 CAS 仍只接受四个精确范围。

General 显式读回限定原生 Windows SOLIDWORKS 33.5.0 的常规工程图，支持
实际只读打开，排除仅查看和 Detailing mode。读取绑定安装类型库的
`swDetailingGeneralTableTextFormat` 与 `swDetailingNoOptionSpecified`。
现有文档身份、活动/编辑上下文和更新戳检查继续生效，并要求读取前后访问状态一致。

## 原生证据

证据来自候选 `57c7f2d79865f6e940c3da425f8fcb16cfeb84c4` 的 GB
单页 1×2 General 表格。源图 SHA-256 为
`e8e60fb74c178c2adad6e71da0384f96a4dc10afd029f1e170b0669a0dbdd974`。
独立对照 Windows 原始归档 SHA-256 为
`d3235150d39cf8d91e84b2ef15a9a62db7abc6230d3813b301068dba921e6d43`。

- General setter `(7,0)` 只改变 General 默认。整表与左侧继承单元格
  在 setter 后、保存前和实际只读重开时均读回 Arial 3.5 mm。
  总默认及 BOM、孔表、修订表、标题块默认保持。
- 总 setter `(17,0)` 在三个边界均改变总默认、General 与上述四种子类
  默认，整表跟随。左格虽保留 UseDoc，仍读回原字体完整格式。
- 两组右格完整 Courier New 20 pt 局部格式保持。上述结论来自 COM 读取，
  未验证屏幕渲染或其他类型表格对象。

已保存的 General 专项结果中，总默认仍为 Century Gothic 3.5 mm，
General 是 Arial 3.5 mm。该图 SHA-256 为
`2fbecd9d6b3eabbd150cf4997a3e85b369dd6a60099384e1e01ad91f28265222`。
候选 `b94660abc3c94b8e997ba43c6cafd4c88e52fca1` 使用该图的等字节只读
副本，通过安装态 CLI 到独立 daemon 的原生验收。默认、仅 Linear、仅 General
和组合请求的键集、全量格式、文档身份和宿主退出均通过。Windows 原始归档
SHA-256 为
`5763db52b6fe052248bea59ead716a263e7dd358381749889cf226a3f691125b`。

主线集成沿用同一公开只读路径和宿主边界，保留主线现有的 Notes 写入范围。
上述原生结果绑定旧候选 wheel。集成 wheel 的验收使用同一固定样件和四组请求，
再次核对真实只读打开、文档身份、更新戳、文件摘要及自有宿主退出。

## General typeface 写入

`document.font-scope-set general_table typeface` 要求显式文档 ID、活动租约、
更新戳、原四键 `--if-fonts`，以及 `--include-general-table` 读回的独立
`--if-general-table`（SDK/MCP 为 `expected_general_table`）。成功回执
的 General 前后值分别是 `before_general_table`、`general_table`。原
`before` 与 `fonts` 四键严格保持。

范围是原生 Windows 33.5.0、前台实际可写的常规独立工程图，单页无模型视图、
仅一张 General 1×2 表，整表及左格继承 3.5 mm 标准字体，右格为 Courier New
20 pt 标准局部覆盖。变更仅允许在干净文件上从 Century Gothic 切换到 Arial，
要求非活动点数 13→14，保持活动字号、单位、所有其它原始格式和表格内容。
支持上述已验证状态的同值零写。只写安装类型库解析的 General (7,0)，四范围、
BOM/孔表/修订/标题块默认以及右格须保持。严格检查上下文和原始读回，首赋值
前记录可能的部分变更。成功变更后标记可保存，由用户显式选择保存操作。

隔离原生验证来自 `4234464ff316f03650124367bacfffe564dcb902`，
原始 Windows 归档 SHA-256 为
`91fb729cfec76f1cbc05af50393e07c55b5f1db7dd9a0248dfa0e78ae83d2138`。
公开候选须以同一固定合成源图，使用对应 wheel 通过真实 CLI/daemon、单次
SaveAs3 和独立 owned COM 只读重开。生产路径以可观察的图纸与格式判定范围，
无需匹配合成源图的文件摘要。
