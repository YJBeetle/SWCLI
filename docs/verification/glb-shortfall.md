# GLB 内嵌缓冲区短缺

SOLIDWORKS 的 `SaveAs3` 可能返回成功，但写出的 GLB 缺少网格数据。[历史自建圆柱和方块](../evidence/glb-part-repack-native-20261130.md)均出现过这种情况。

默认 `document.export` 仍只调用一次原生导出。若 GLB 的单个内嵌缓冲区声明长度在校验上限内，且 BIN 块缺失或实际字节数不足，结果保留 `ExportVerificationFailed`、原生保存回执和原有的 `error.verification`，并在 `error.glb_buffer` 报告 `declared_bytes` 和 `available_bytes`。无 BIN 块时后者为 0。目标路径不会收到损坏产物，原文件保留。

只有当前零件具有磁盘上存在的绝对 `.SLDPRT` 路径，导出前后均未修改、无需重建，且文档描述和可读更新戳一致时，短缺消息才提示显式合包。若复核源状态抛错，保留短缺首错，并附上 `error.source_check_error`。装配、未保存零件或其他格式损坏不提供该建议。

可在核对目标文档后指定新路径发起独立请求。CLI 示例为 `swcli document export packed.glb --glb-mode gltf-repack`。SDK 和 MCP 的 `document.export` 使用 `glb_mode="gltf-repack"`。这会重新导出原生 glTF 和 BIN 并校验，沿用原有合包格式限制。SWCLI 不会自动改用此选项。

## 验证边界

离线用例模拟缺失、空和偏短的 BIN 块，并覆盖源状态变化、读回异常、过量填充和其他截断。
## Windows x64 公开 SDK 对照

2026-12-27 在 SOLIDWORKS 2025 SP5（33.5.0）上运行开发提交 `7a1d7d5d`。以只读方式打开自建 10 × 6 × 3 mm 零件，测得体积 180 mm³。预放一个已知摘要的目标，在独占隐藏实例用同一文档 ID 和更新戳执行两次独立导出。

| 请求 | 原生回执 | 文件检查 |
| --- | --- | --- |
| 默认 GLB，严格检查并允许覆盖 | `SaveAs3` 返回成功，错误和警告均为 0 | 诊断副本声明 720 字节，BIN 实际 0 字节。SDK 保留 `ExportVerificationFailed` 并提示合包，原目标未改变 |
| 新路径，显式 `glb_mode="gltf-repack"` | `SaveAs3` 返回成功，错误和警告均为 0 | 720 字节全部存在。独立解析 36 个索引和 24 个位置，12 个三角形覆盖六个平面，局部尺寸与零件一致 |

两个请求各有一对独立的 `SaveAs3` 调用记录。测试仅启用拒绝文件的诊断留存，未改变原生临时文件命名或校验逻辑。源文件摘要、文档 ID、更新戳和修改标志不变。CAD、工作进程及任务均自然退出 0。未测试纹理、多缓冲、任意曲面或客户端自动重试。

原始归档 SHA-256 为 `004d164fc6512f3f511bd9d41fcb13b93145e4c774747a689c5195d6b5fd86bf`，显式合包文件为 `dce5c57e39cd089bfe26e02b135e0dc09f2903d37b75d2bf65044b69232abe03`。
