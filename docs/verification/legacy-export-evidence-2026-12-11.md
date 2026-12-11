# 旧导出路线的原件索引

## 文档显示品质与历史 GLB

文档显示品质的公开验收是 `950c833` 的运行
[42361573569](https://github.com/YJBeetle/SWCLI/actions/runs/42361573569)。
CLI 写入、SDK/MCP 读取和保存重开由原回执覆盖。该范围是文档属性持久化，
GLB 导出细分控制仍无证据。 [主线图像品质验收](../evidence/image-quality-main-integration-2026-11-07.json)

`da908e16` 留下了旧版成功回执与 GLB 原字节的对照。两次运行各自重新读取原 native ZIP，
解出同样的一对文件。旧零件回执为成功，现有内容校验拒绝该产物。

| 运行 | 原 native ZIP SHA256 | 零件 BIN | 装配 BIN |
| --- | --- | --- | --- |
| [42173065847](https://github.com/YJBeetle/SWCLI/actions/runs/42173065847) | `ef7dee25e3d995c5cc918d8a41d8d2cb4fc08a59f574fe6c941e12f8f4c323f4` | 声明 720 字节，实际 0 | 720 字节，实际解码 12 个三角面 |
| [42199134982](https://github.com/YJBeetle/SWCLI/actions/runs/42199134982) | `bb200e9a0fd5e67381107c69fdc333aabe96086b9cd1898c5a9aa3dfcea060b5` | 声明 720 字节，实际 0 | 720 字节，实际解码 12 个三角面 |

两次运行的零件 GLB SHA256 均为
`2d49602f1bbd443d60b8975d249b4ed8defb5a5948b869eabfddacb1974a2c5c`，
装配 GLB SHA256 均为
`4091246c9af29a4c858ba73e815c9150dbc37d4c4f9e52d6dabbc4f71e345421`。
两份 GLB 的 buffers、bufferViews、accessors 和 meshes 声明一致。两个历史请求都在
自有隐藏宿主上以干净的当前活动文档导出，因此单靠这些状态无法解释两种结果。

圆柱的单扩展名和多点暂存名实验也得到完全相同的坏件，SHA256 为
`be886c6cb8853fc6e4c516531ed08a874894749bf0e375e7337f434a104e9c51`，
声明 3,696 字节、实际 BIN 为 0。由这些观测无法确定 SOLIDWORKS 内部丢失数据的原因。
当前独立零件已有显式 `--glb-mode gltf-repack` 验收，标准装配的默认 GLB 门禁实际解码网格。
同一 MarkingJig 私有装配与 `默认` 配置已通过公开 CLI 的默认 GLB 导出与发布。
运行使用 `864a240f06666d3bfe903c7c2046c4b465e0c4d2` 的安装 wheel，在 ARM64 Windows 客体的
AMD64 SOLIDWORKS 2025 SP5 上只读打开完整装配。一次 `document export --strict` 退出 0，
原生 trace 成对记录一次 `IModelDocExtension.SaveAs3`，返回 true / 0 / 0。前后同一 STA 的图读取
和输入 SHA256 保持一致，daemon 与 CAD 经独立进程句柄核实实际退出均为 0。

这次原始私有 ZIP 的 SHA256 为 `3be5d745ea95481cdd90636cad5c92812d8038d54c1fee66f6f49fd4fe5efc5b`，
公开 GLB 的 SHA256 为 `1ec5812e591fcf34119d7da8920b45a3a531197960dcea2994eda18506662965`。
原记录中的私有 worker 和外层均退出 1，首错是逐数组位置比较几何和场景失败。按原件实际节点和引用
重索引后，6 个网格、8 个图元、42,432 个三角面的坐标、法线与索引字节逐一一致，节点变换、父子关系、
场景根、相机和所绑定材质一致。节点、网格、访问器、材质表与二进制布局的次序不同。
含 `BLEND` 材质的两个兄弟节点也交换了相对顺序。这份验收覆盖实际几何和材质，像素级渲染等价未验证。
[历史圆柱实验](../image-quality-calibration.md#historical-glb-experiment) · [独立零件合包验收](../evidence/glb-part-repack-native-20261130.md)

## 私有装配图物性与 XR 细分证据

- 私有只读图运行 24 在跨窗口物性比较处失败，零导出。运行 29 在
  `6e00795d465c7a9e5967baa2808593b5b9c88639` 使用显式的 solid、density=1 策略才通过。
  原生 trace 及回执记录了 104 次 `GetMassProperties(1.0)` 完成和 18 组组件体配对，仍为零导出。
  运行 29 的原报告 SHA256 为 `b83dc5bb70f5b4f2cf2a4ee95a7855dfff373f79a328f74aa1191401812c0c89`。
  该比较覆盖当时已加载图的有限物性，未验证原始保存引用、完整 B-rep 同一性或公共物性能力。
- 私有 GLB41 写得有效网格，原 worker 退出 0、监督器退出 1。原监督报告 SHA256 为
  `0e74225407fe32626ef7f3e3d840cc896a39ab0c969307d9b6f97cdbfbcb78d2`。旧分支后续修正了
  保存轨迹与暂存路径身份的判断，离线重放通过。GLB41 原退出与上文独立的公开 CLI 回执各自保留。
- SOLIDWORKS 2025 SP5 的已归档 XR 选项实拍和安装类型库定向扫描，尚未建立公开的 GLB 密度、
  弦偏差或角偏差设置入口。类型库扫描 SHA256 为
  `0495a9dcefebfd2a2ff200ed57618316f96bf62f9f4e045d4a5de0b460f6338b`。
  圆柱原生对照在第一次 GLB 的空 BIN 处停止，未进行 coarse/fine 比较。显示品质读回和保存重开
  的证据只覆盖文档属性。 [图像品质校准范围](../image-quality-calibration.md)

## 现代 SaveAs3 与两个 getter 的组合运行

`88f67067` 补充的历史审计对应 [42405530053](https://github.com/YJBeetle/SWCLI/actions/runs/42405530053)
及其精确执行提交 `0a00751e44823ca46237000479754634bf50a418`。原生 full 结论是 failure。
原 native ZIP 为 artifact `13587729372`，9,159,929 字节，SHA256
`a55c00d7e4b7d07cbece2acd0ef5847138efc074f9ddaa3bfead0aef9e967ec9`。
对 203 个解包文件逐字核对后，在副本中执行原审计，结果与留存 JSON 逐字节一致，
SHA256 为 `a12add4fd133d71ce71add0f1f928c3e48320023b82cf2e70214997289e262b6`。

| 原始观测 | 到达范围 |
| --- | --- |
| 68 个保存或导出请求各调用一次 `IModelDocExtension.SaveAs3`，均返回 true / 0 / 0 | 67 个成功文件，以及一个被内容校验拒绝的独立零件 GLB |
| 1,263 次 `ConfigurationManager` 和 1,263 次 `ActiveConfiguration`，旧 getter 0 次 | 零件、装配配置读回，工程图保存与只读重开均为空配置 |
| 33 次 `GetSystemValue3`，返回单元素 tuple | `Default` 配置中，直径 16→20 mm，矩形宽 40→50 mm、高 30→35 mm |
| 300 条 `GetDefinition` 身份观察均为 `unavailable/com_error` | 未确认 feature-data IID。旋转及简单圆角的对应路径未到达 |

首失败请求 `7712054a-7f17-495b-a30a-7d37690bd042` 属于 `component.SLDPRT`，
发生在创建装配之前。保留的 3,800 字节文件与上表旧零件 GLB SHA256 相同，
包含 3,772 字节 JSON，声明 720 字节嵌入缓冲，实际 BIN 为零。旧运行
`42369257219` 也有内容拒绝，但那次没有保留拒绝文件，无法据此确认其 BIN 大小。
[更早的 SaveAs3 原生原件审计](../evidence/saveas3-modern-native-2026-11-08.json)

后续独立原生运行 [44791882510](https://github.com/YJBeetle/SWCLI/actions/runs/44791882510)
在 `d1a0f08f21cc06fd47b61531e06cefbb75a58b95` 完成 full。它记录同件 A/B 配置保存及
只读重开均为 16/20 mm，并保留标准装配含 720 字节 BIN 的 GLB。两次运行的范围和结论分别保留。
