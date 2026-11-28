# General 表格字体只读候选

`document.font-scopes` 新增可选布尔参数 `include_general_table`。CLI 为
`swcli document font-scopes --include-general-table --document d-xxxxxx --json`。
SDK 使用 `client.document.font_scopes(include_general_table=True, document_id=...)`，
MCP 的 `execute` 使用同名参数。结果的顶层 `general_table` 是完整的
17 字段字体快照。该选项和 `include_linear` 可以独立或同时使用。

四个既有 `fonts` 键和值保持原语义。尤其 `fonts.tables` 继续读总表格
默认。Notes 写入 CAS 仍只接受四个精确范围。没有 General 表格公开 setter。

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
