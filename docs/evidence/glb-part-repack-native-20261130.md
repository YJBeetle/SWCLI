# 独立零件 GLB 合包原生验收

原生验收版本为 `a32be853656073277dcf28515055f9f4f170b75a`，宿主为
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

`e945b51` 合包仅接受固定的平铺文件对或已验证的单层 `mesh/` 布局、一个同目录 ASCII BIN、
UTF-8 JSON、无纹理材质与默认场景可达的带索引三角网格。已见的内联正交相机保留。
多缓冲、外部纹理、扩展、编码 URI、额外目录以及链接均会被拒绝。
两件的源文件名均为 ASCII 的 `source.SLDPRT`。SOLIDWORKS 在该布局中按源名生成 BIN，
因此该版本的原生发布证据范围为 ASCII 源名。该版本的 BIN 文件名白名单只接受
ASCII 字母、数字、连字符和下划线，后缀为 `.bin`。

## 中文源名取证与独立候选

自建圆柱另以 `零件1.SLDPRT` 保存、关闭并重开，用 `e945b51` 发一次显式导出。
33.5.0 简体中文宿主的 SaveAs3 成功，产出 `mesh/mesh.gltf` 和 `mesh/零件1.bin`。
该导出回执为 `ExportVerificationFailed`，命中 ASCII 文件名边界，目标 GLB 未发布。

- 原生 glTF 为 3,958 字节，SHA256 为 `bdfe3ad05a2a292be3d533ffa5d7031fc64eef0c43c5ce187cc1a6206428d7bb`。
- 原生 BIN 为 9,360 字节，SHA256 为 `9a641a339bf371c631beb65b5e8fcacfbaefdb406bf24b963c8d8b6aaec21a31`，与 ASCII 圆柱相同。
- 根缓冲 URI 的 JSON 字符串 token 为 `22c1e3bcfe312e62696e22`，按 CP936 对应 `"零件1.bin"`，没有 BOM 或百分号编码。
- 场景名 `默认` 和节点名 `零件1` 的原生字节均为 UTF-8。

独立候选只接受单层 `mesh/` 中已枚举且可用 CP936 表示的中日韩统一表意文字基本区 BIN 名。
从该文件名构造唯一匹配的 CP936 token，在内存中将其规范化为 UTF-8 JSON 字符串。
其余 JSON 严格按 UTF-8 校验，并要求规范化字段是根 `buffers[0].uri` 且精确匹配同伴文件。
同伴路径由暂存目录清单决定。旁文件、额外 URI、混合目录、链接和穿越继续被拒绝。

真实原件的离线合包得到 208 个三角面。Blender 5.3.0 对照仅修正 URI 的参考副本，
确认几何和材质一致。容器 JSON 对照确认场景名、节点名和其余元数据均保留。
独立候选仍待原生 Windows 发布验证。
