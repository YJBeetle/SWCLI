# GLB 内嵌缓冲区短缺

SOLIDWORKS 的 `SaveAs3` 可能返回成功，但写出的 GLB 缺少网格数据。[历史自建圆柱和方块](../evidence/glb-part-repack-native-20261130.md)均出现过这种情况。

默认 `document.export` 仍只调用一次原生导出。若 GLB 的单个内嵌缓冲区声明长度在校验上限内，且 BIN 块缺失或实际字节数不足，结果保留 `ExportVerificationFailed`、原生保存回执和原有的 `error.verification`，并在 `error.glb_buffer` 报告 `declared_bytes` 和 `available_bytes`。无 BIN 块时后者为 0。目标路径不会收到损坏产物，原文件保留。

只有当前零件具有磁盘上存在的绝对 `.SLDPRT` 路径，导出前后均未修改、无需重建，且文档描述和可读更新戳一致时，短缺消息才提示显式合包。若复核源状态抛错，保留短缺首错，并附上 `error.source_check_error`。装配、未保存零件或其他格式损坏不提供该建议。

可在核对目标文档后指定新路径发起独立请求。CLI 示例为 `swcli document export packed.glb --glb-mode gltf-repack`。SDK 和 MCP 的 `document.export` 使用 `glb_mode="gltf-repack"`。这会重新导出原生 glTF 和 BIN 并校验，沿用原有合包格式限制。SWCLI 不会自动改用此选项。

## 验证边界

离线用例模拟缺失、空和偏短的 BIN 块，并覆盖源状态变化、读回异常、过量填充和其他截断。新提示尚待 Windows 实测。最小复核可用重新打开的干净自建零件，预置一个有已知摘要的测试目标，以 `--strict --overwrite` 导出默认 GLB。若出现短缺，核对原生调用仅一次、错误中字节数及建议、旧目标摘要和源状态。若原生文件有效，按正常成功处理并记录本次未复现短缺。显式合包验证使用另一新路径，独立记录结果。
