# Linear 尺寸字体读写

`swcli document font-scopes --include-linear --document d-xxxxxx --json`
在原生 Windows SOLIDWORKS 33.5.0 工程图上附加顶层 `linear` 观测值。
`fonts.dimensions` 始终使用总默认 `swDetailingDimension`。原有四范围
`fonts` 以及 Notes 的四范围 CAS 继续使用相同结构。Linear 通过
`swDetailingDimensionTextFormat` 和 `swDetailingLinearDimension` 读取，
以已安装 `swconst.tlb` 为准。

## 原生依据

基线 `4b9f48b39bb44fad7f3fe3394c378e7dc101ad29`，SOLIDWORKS 33.5.0。
工程图由安装的 GB 模板生成，是单页无模型视图且有两个水平显示尺寸的专用样件。
源图 SHA-256 `e6f442b605320ac1209d80a4893bf2e00591ae0616c12a3f6311fe3d84b0a35e`，
只读重开产物 SHA-256 `7edfcb6bdac65fe3740ab86cbe474bd04e3e2bdd6fa204e2d1c35ea6d586b097`，
完整 Windows 证据 ZIP SHA-256 `0ac09be1cc9d186cefb09b9c4813dcbebe7458044fdac776c414ed20fc6da798`。
只改 Linear 的 typeface 后，setter 后、保存前和实际只读重开时 D1 的继承字体和
显示字体均为 Arial 3.5 mm，总默认和 D2 的 17 项原始格式保持。Linear 的
非活动点数从 13 变成 14，活动高度和单位保持。

公开只读验收使用候选 `e7d8c1b67b77e21b0330219fc0a727df8244b2c0`。
安装态 `swcli.exe` 经同一独立 daemon 和同一 SOLIDWORKS 宿主打开并读回工程图，
核对实际只读、文档身份、更新戳、旧四范围快照和原文件摘要。默认调用的字体结果仍为
既有的 `fonts`，显式调用另外返回 Arial 3.5 mm，尺寸总默认仍为 Century Gothic 3.5 mm。
八项实际命令和两个进程的终态检查均通过。验收原始 ZIP 的 SHA-256 为
`0334650ab4c1b1da0f3367639478fff6e7388e0fcf8f968fcf441297b3f5fae4`。

## 公开写入与验收

`swcli document font-scope-set linear typeface` 使用 `--if-linear` 传入完整的
17 字段 Linear 快照，另用 `--if-fonts` 传入原四组完整快照。请求同时绑定显式
文档、租约和更新戳。写入回执使用 `before_linear`、`linear` 和
`observed_linear`，四组原有字体仍由 `before` 和 `fonts` 表示。

公开写入适用于原生 Windows SOLIDWORKS 33.5.0 上符合条件的活动、可写、无待重建
单页工程图。图纸没有模型视图，同一纸面草图上有两个被验证为水平的尺寸，分别继承
Linear 和使用 Courier New 20 pt 局部格式。已验收的非同值写入是 Century Gothic
到 Arial，活动字号保持 3.5 mm。符合条件的同值请求不写入。

提交 `06afc7de39a58a465369ce30eddfc262364bb5be` 的安装态 CLI 验收覆盖实际只读、
两个独立快照冲突、过期更新戳、错误租约和会话、同值请求及一次实际写入。写入显式
标脏，另存返回 true、错误和警告均为 0。独立 SOLIDWORKS 进程实际只读重开后，
继承尺寸的注解和显示均为 Arial，局部覆盖的完整格式及其他字体默认值保持。原始
ZIP SHA-256 为 `f48778f6f98f6d2ef30e58c8653a61cc3828c465691178ccb10bd537fe926a71`，
另存件 SHA-256 为 `b7431d31ca5724eb1facc18566d2b35b772ca86d01291884a85bea826a771240`。
[该提交的主线 CI](https://github.com/YJBeetle/SWCLI/actions/runs/46285022095)
