# 独立零件 GLB 合包原生验收

ASCII 样件的原生验收版本为 `a32be853656073277dcf28515055f9f4f170b75a`，宿主为
Windows 11 IoT Enterprise LTSC、简体中文 SOLIDWORKS 2025 SP5（33.5.0），
使用独占 Console 1 和同一个受控可见宿主。两个样件均由门禁新建、保存并重新打开。
Blender 5.3.0 分别导入原生 glTF 和合包 GLB，逐项核对几何、材质、场景 JSON 和 BIN 内容。

| 样件 | 默认原生 GLB | 原生 glTF/BIN 合包 |
| --- | --- | --- |
| 半径 12 mm、深 15 mm 的圆柱 | 声明 BIN 9,360 字节，实际 0 字节，校验拒绝 | 208 个三角面，几何和材质一致 |
| 17 × 9 × 6 mm 长方体 | 声明 BIN 720 字节，实际 0 字节，校验拒绝 | 12 个三角面，几何和材质一致 |

两件的默认失败均保留原目标。两次显式导出各记录一次 `IModelDocExtension.SaveAs3`。
再向同一个已发布目标执行显式导出时，两件均返回 `OutputExists`，输出 SHA256 一致，
跟踪中无 SaveAs3。原生门禁、收证、daemon、SOLIDWORKS、Blender 与 VM 恢复退出码均为 0。

| 样件 | 原生 glTF SHA256 | 原生 BIN SHA256 | 已发布 GLB SHA256 |
| --- | --- | --- | --- |
| 圆柱 | `c872fae6298d195edd157672fab11ecfeeaf467dd99919da6d00bac157df9e54` | `9a641a339bf371c631beb65b5e8fcacfbaefdb406bf24b963c8d8b6aaec21a31` | `2af068a16dfbe06146c14ffe6f1f6f2bb7d4f42f7a04322d7e92aff8d0397465` |
| 长方体 | `e81d9d4de064e7b2f555728d7615ac87a0c9989b3bace36754ec5a17222c9f4e` | `5be7c659148e7f2d8689639fc6d223bbe1e0b82b293311d5bc41c541321beca0` | `886ad8b4b053aadf8ac355d4d3af33c31d68dcc03b5407f88685237483147d35` |

原始验收回执 SHA256 为
`2ec5010532446609ee45148f3433fa27163d86d85b9c6c38c801953caa09e31a`。
首次 `37f6ebb` 原生运行记录了 SaveAs3 成功但在根目录找不到预期文件的失败。
后续递归收证确认实际布局为 `mesh/mesh.gltf`、`mesh/source.bin`，
其中 URI 精确等于 `source.bin`，且 JSON 含一个正交相机。修订后的两件原生复验使用这一实际布局。

## 公开用法与边界

```powershell
swcli document export out.glb --glb-mode gltf-repack
```

`document.export` 的请求字段为 `glb_mode: "gltf-repack"`。SDK 使用
`client.document.export(output="out.glb", glb_mode="gltf-repack")`。
显式合包要求已保存、无未保存修改且无需重建的独立零件。目标扩展名为 `.glb`，
默认拒绝覆盖，产物在容器、几何和源状态校验后才发布。
省略该选项时使用 SOLIDWORKS 原生 GLB 导出及已有内容校验。

合包接受固定的平铺文件对或已验证的单层 `mesh/` 布局、一个同目录 BIN、
无纹理材质与默认场景可达的带索引三角网格。已见的内联正交相机保留。
多缓冲、外部纹理、扩展、百分号编码 URI、额外目录以及链接均会被拒绝。
ASCII 样件使用 `source.SLDPRT` 与 UTF-8 JSON。中文源名的范围见下节。

## 中文源名原生验收

早期 `e945b51` 取证中，自建 `零件1.SLDPRT` 的 SaveAs3 成功生成
`mesh/mesh.gltf` 和 `mesh/零件1.bin`，合包因当时的 ASCII 文件名边界返回
`ExportVerificationFailed`。原生 JSON 中只有根 `buffers[0].uri` 的字符串为
CP936，场景名和节点名仍为 UTF-8。

最终验收执行版本为 `84c57c18905c873cb95309cea8351e29b2c60a4b`，使用
SOLIDWORKS 2025 SP5（33.5.0）简体中文宿主和独占 Console 1。
门禁新建、保存并重开 `零件1.SLDPRT`，一次 `IModelDocExtension.SaveAs3` 后成功发布 GLB，
保存错误与警告均为 0。再次向已存在的目标请求导出返回 `OutputExists`，
未调用 SaveAs3，GLB 与源零件的 SHA256 各自保持不变。

| 原件或产物 | 字节数 | SHA256 |
| --- | ---: | --- |
| `mesh/mesh.gltf` | 3,956 | `53028343c5b49ff1cc1489e73a9a53d886298de5a958785ed5bb63aae75335b8` |
| `mesh/零件1.bin` | 9,360 | `9a641a339bf371c631beb65b5e8fcacfbaefdb406bf24b963c8d8b6aaec21a31` |
| `packed.glb` | 11,020 | `b1da282b11386f3e95c02fef31d055055c1ebcf360d7125d1fa4aa4f8d5a06f8` |

原生 URI 的 CP936 字符串 token 为 `22c1e3bcfe312e62696e22`，
对应 `"零件1.bin"`。场景 `默认`、节点 `零件1` 的原生 UTF-8 字符串分别为
`22e9bb98e8aea422`、`22e99bb6e4bbb63122`。
独立 Blender 5.3.0 对照仅修正 URI 的参考副本，确认 208 个三角面、几何和材质一致。
容器 JSON 和 BIN 检查确认中文名称、其余元数据和嵌入几何字节均保留。

精确 wheel SHA256 为 `194bc18913caaf0c259c05c1aa2fc7d6e2246c433bbe663af1e243407e4ecce3`，通过 110 项定向测试，
并在离线回归中逐字节复现两件已验 ASCII 样件的 GLB。
原生门禁、收证、daemon、SOLIDWORKS、Blender 与 VM 恢复均退出 0。
原始中文验收回执 SHA256 为 `e53109ed31f7c7287777a6f77db97a93fa7dcf7b47d2bef10d4855fa4a1f0bd1`。

中文 BIN 仅适用单层 `mesh/` 布局。文件主名可含 CP936 可表示的中日韩统一表意文字
基本区字符（U+4E00–U+9FFF）及 ASCII 字母、数字、连字符和下划线，后缀为 `.bin`。
合包从实际枚举的同伴文件名构造 CP936 token，只将根 `buffers[0].uri` 中唯一精确匹配的
SOLIDWORKS 原生字符串规范化为 UTF-8 JSON。其余 JSON 按严格 UTF-8 解析，
同伴路径由暂存目录清单决定。重复或额外 URI、路径穿越、混合目录及链接均会被拒绝。
