# Linear 尺寸 4.5 mm 公开原生验收

2026-12-01 在原生 Windows SOLIDWORKS 33.5.0 上以独立的中文 GB 工程图副本验收。
安装态产品提交为 `1d5671dc15e74a9cafb80a31a025fe8521c5b7e2`，基线为
`d3ab7177059b4943e878f3ffed93f1fda0cbe8bb`。
普通 CI 绑定该产品提交。 [CI 46563046313](https://github.com/YJBeetle/SWCLI/actions/runs/46563046313)

## 早期私有探针首错

早期探针固定在 `ab6e5a733648d920542cfb7e5e12bc133837df58`，批次首项为
`linear-height_mm`。SOLIDWORKS 33.5.0 上有一次字体缓冲赋值和一次文档
setter，setter 返回 true。旧探针把 D1 的显示片段纳入身份比较。原报告中它从
`" 1.57 "` 变为 `"1.57"`，显示高度从 3.5 mm 变为 4.5 mm，D2 完整覆盖和
受保护默认值保持。比较在 `set-document-default` 拒绝，标脏和保存调用均为
零，外层退出 1，后续字段未运行。下文公开验收另行核对尺寸系统值、逻辑文字和
独立只读重开。

旧工作树证据根为 `artifacts/font-scopes/drawing-font-field-probes/`。
`windows-dec1-size/02-wts-native/windows-original.zip` 的 SHA-256 为
`362cf0dcd3a3791677d2ee1abce9d5a914ca2bd8376e6eb81c54d2004d578e20`。
ZIP 内 `linear-height_mm/case/report.json` 的 SHA-256 为
`29685f62d99c3fa8956aeb67b615539bdb4fdc36a4512ab38942c194bf6aaf3b`，
与旧工作树解包件逐字节一致。

## 精确包和两次原件

| 文件 | SHA-256 |
| --- | --- |
| 两次共同的源码 ZIP | `6d6914348028da8594fa9d001da83322f4f03fd08c40c2a1af8218d030b31385` |
| 两次共同的安装 wheel | `6d202d386d9528e25deb42de85dcf3b676a14d48216af36264084e0e367f89f0` |
| `dimensions-fixture-seed.SLDDRW` | `e6f442b605320ac1209d80a4893bf2e00591ae0616c12a3f6311fe3d84b0a35e` |
| 首次公开门禁包 | `7dfe0a03e16042dc730d2ce1119aa5d3d878c1626ceab90248f4792e1585bf3c` |
| 首次 Windows 原件 | `5322ead66af6ea48b144628bb2803b37a55016320ff85aa12ddb3cac39c9e4ed` |
| 修订公开门禁包 | `bbcbbcc4826d2e8b48997a40138f81b36c0c22609c9cc176dcb64eb989d88941` |
| 修订 Windows 原件 | `572195a6fb10556e6e7183ee557cfe6453fde5e31eb9a10bbd065ae7c21fc737` |
| 修订 Windows 另存图纸 | `68935779a84a2749ca598b75161764a45184e2eb4ab4c6d89d05c2fd462a49fa` |

候选工作树原件根为 `artifacts/font-scopes/linear-height-mm-public-1d5671dc15e7/`。
`windows-dec1-public/` 保存首次的 `windows-original.zip`、`first-stop-audit.json`
和原始退出码。首次的隔离 Python `-I` 预检加载不到同目录 `linear_evidence`，返回
`ModuleNotFoundError`，预检和外层均退出 1。此时尚未启动 daemon 或 SOLIDWORKS，
没有发生赋值、写入或保存。首次 Windows 清场独立核验两次。

`revision-2/` 保存修订门禁包。修订显式加入门禁目录，增加实际 `-I -B`
子进程回归，并固定无门禁回执时的审计消息。两个包中的源码 ZIP、产品 wheel、
原生读取器、保存步骤和样件字节相等。修订后的 `windows-dec1-public/` 中，
`windows-original.zip` 包含实际 CLI 回执、daemon 调用轨迹、另存图纸和独立重开报告。
其相邻 `host-terminal-audit.json` 在宿主重新审计原件。

## 公开写入与独立重开

实际安装的 `swcli.exe` 经独占 daemon 执行
`document font-scope-set linear height_mm 4.5`。仅一次 CharHeight 赋值、
`SetUserPreferenceTextFormat(1, 206, ...)` 与 `SetSaveFlag`。实际只读、分别只破坏旧四范围
CAS 和 Linear CAS、stamp 不匹配、错误租约、错误会话、两端同值及反向修改均零写。
随后一次 `SaveAs3` 返回 `true / 0 / 0`。

独立宿主实际只读打开源图和另存图，原生错误／警告分别为 `0 / 0` 和 `0 / 2`。
两图均保持 `modified=false`，文件字节保持。D1 的活动字号从 3.5 mm 到 4.5 mm，
`IDisplayData` 在索引 0 的唯一片段从 `" 1.57 "` 到 `"1.57"`，仅去掉首尾
各一个 U+0020。两枚尺寸的系统值 `0.04000000000000001` m 与
`0.05500000000000001` m、精度、公差精度、单位、数值覆盖状态与逻辑文本保持。
D2 完整 Courier New 20 pt 局部格式及显示保持。原四范围、General 和其余受保护
表格默认值均保持。

修订组预检、CLI gate、daemon、独立读取、外层和终态审计均退出 0。
02:47:24Z 与 02:47:26Z 两次复核活动 Console 1、zh-CN、相关进程与端口为空。
Windows 以 `running`、`Pause idle: off` 状态交回。
