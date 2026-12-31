# 活动文档的方程读取与单行替换

开发版的 `document.equations` 按原生序号返回活动零件或装配体的当前配置、
方程原文、求值、全局变量标志和配置选项。序号只描述本次快照。只读操作也需要当前文档租约和更新戳。
数值是方程管理器的原生读数，不可将每一行都解释为毫米。

`document.set-equation` 替换已有的独立全局变量。与只改数值的
`document.set-variables` 分开使用。下面的命令在 POSIX shell 中运行，假定已有会话和租约。
SOLIDWORKS 重开文档时可能调整等号两侧的空格。先确认实际名称、引号和空格，再把本次读取的原文传给 `--expected`。

```sh
swcli document equations --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
swcli document set-equation --document "$doc" --if-update-stamp "$stamp" --lease "$lease" \
  --configuration '默认' --name '1周长' \
  --expected '"1周长"= "D1@草图1" * Pi' \
  --expression '"1周长"= "D2@草图1" * Pi' --expected-value 50.26548245743669 --json
```

示例假定第二个直径为 16 mm。`expected_value` 是预期新值。
SDK 入口为 `client.document.equations` 与 `client.document.set_equation`。
MCP 通过 `execute` 传同名点号操作。写入有以下边界。

- 已保存、未修改的单配置可写文档，毫米和度，活动编辑目标为文档自身。要求空选区、无草图编辑、无活动命令界面。
- 保留原变量名和配置范围。禁用、外链、依赖目标的其他方程均会阻止修改。
- 新右式限文档自身二维草图的带引号尺寸、数字、Pi、括号与四则运算，结果为长度。
  例如直径乘包角的弧长要明确写出 `Pi / 360` 系数。引用其他全局变量、函数及跨组件尺寸不在当前范围内。
- 先用原生尺寸复算，再写一行、求值、重建并核对完整方程表。不会自动保存。
  若 `may_have_changed=true` 且操作失败，先重新读取文档状态与方程，再决定如何处置，不能盲目重试。

## 单配置装配体实测

Windows SOLIDWORKS 2025 SP5 的自建空装配含一个二维草图，两个直径分别为 10 和 16 mm。
首次公开读取在刷新文档注册项时因 COM 包装对象变化而拒绝（归档 `a716bc118e00…`）。
改用双向原生身份检查后，读取成功，制样原文在重开后等号前少一个空格，旧脚本因此停下
（归档 `800bd4463c7f…`）。两轮都没有写入方程，因仍有打开文档而强制回收了专用进程。

在新副本上使用读取的精确原文。公开 Python SDK（`5e3f192c`）将上例中的 D1 换成 D2，
求值从 31.4159265359 变为 50.2654824574 mm，戳从 142 推进到 143。
同一请求内只有一次方程写入、一次 EvaluateAll 和一次 EditRebuild3，随后另行保存。
独立进程只读打开后原文、新值和更新戳一致，文件摘要 `25bca3b7ff5b…` 不变。
空装配没有组件，加载模式为 unknown。两轮正常退出，归档 `233de7c71a54…` 与 `794b3b933aae…`。

实机范围为 SDK 和上述空装配。含组件的装配、零件、六段周长及修改驱动尺寸后的联动仍待实测。
CLI 和 MCP 的参数转发、无效输入及回执校验在离线测试中验证。
