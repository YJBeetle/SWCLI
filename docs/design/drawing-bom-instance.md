# 工程图 BOM 实例验收

首轮覆盖单页 A4 工程图上的一个未拆分、顶部表头的零件级 BOM。调用方指定绘图视图名称、已注册装配文档、视图实际引用的装配配置、Windows 主机上的绝对 `.sldbomtbt` 路径，以及以毫米表示的页内起点。插入以指定视图调用 `IView.InsertBomTable4`。回执的 `view_name` 是传给原生调用的视图，`template_path` 是实际传入的显式模板路径。再次读取时，`matching_views` 表示当前图纸上引用同一模型路径和配置的视图集合。多个投影视图可以同时匹配。

读取使用 BOM 特征及其表格注解，列返回原生列类型和自定义属性绑定，行返回表头标识、显示值、组件实例名称、文件路径及引用配置。两条操作都要求明确的工程图 ID 与更新戳。插入还要求当前会话的绘图租约，并检查源装配的对象身份、配置和其他会话租约。插入后的错误回执包含 `mutation.attempted`、`may_have_changed` 与 `annotation_returned`，由调用方据此决定是否枚举、保留现场或关闭副本。所有 BOM 单元格当前只有读取入口。

## 原生 Windows 门禁

使用已经连接到独占 SOLIDWORKS 2025 SP5 测试席位的候选 SWCLI。工作区启动前为空，输出使用一个新的可写目录。提供与工程图门禁相同的 A4 图纸模板和 SOLIDWORKS 安装目录里的 `lang\english\bom-standard.sldbomtbt`。两份模板会被读取。以下示例在候选版本源码根目录运行，安装路径和端点按席位实际值填写。

```powershell
py -3 scripts/ci/verify-drawing-bom.py `
  --cli-command 'C:\swcli-candidate\Scripts\swcli.exe' `
  --output-dir 'C:\swcli-qa\drawing-bom-001' `
  --drawing-template 'C:\swcli-qa\templates\a4.drwdot' `
  --bom-template 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english\bom-standard.sldbomtbt' `
  --endpoint '127.0.0.1:18495' --request-timeout 60
```

- 门禁生成独立零件和装配，保存后记录源文档结构、更新戳与文件 SHA-256。图纸使用新建文档与单独输出的 `bom-result.SLDDRW`。
- 先验证空枚举，再验证过期戳、错误租约、错误配置与缺少模板的拒绝；随后插入一次，独立枚举并核对原生列类型以及对应零件行与配置。重复插入必须在原生边界前拒绝。
- 实际保存图纸，关闭句柄后以只读模式重开。使用新文档 ID 核对实际只读状态、未修改标记、同一 BOM 完整读回与关闭后的图纸 SHA-256。最后核对两个源文件 SHA-256。
- `drawing-bom.json` 按请求记录结果及首个失败阶段。原生部分写入由定向测试模拟原生调用写入后再抛错，检查首错、变更可能性、重新枚举、无自动重试，以及晚期 Worker 异常后的回执保留。
- 热机预估 5–10 分钟。首个原生错误记录后结束该轮并清理生成的会话文档。

SDK 入口为 `client.drawing.bom.list(...)` 和 `client.drawing.bom.insert(...)`。MCP 通过 `execute` 使用 `drawing.bom.list` 与 `drawing.bom.insert`，从 capabilities 获取参数与结果 schema。后续单元格写入需有原生证据证明目标为可编辑的本地单元格，并拒绝自动生成或属性绑定内容。
