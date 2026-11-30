# Windows 工程图 BOM 验收

2026-11-30，原生 Windows SOLIDWORKS 2025 SP5.0（33.5.0，简中）、Python 3.14.7。原始候选 `a76ad07828c5fe82493c00a88247ff09952edc92` 使用 GitHub Actions [46427845678](https://github.com/YJBeetle/SWCLI/actions/runs/46427845678) 的 `swcli-dist` 原件，原始 wheel 的 156 个包文件与提交及 Windows 安装逐字节一致。修复候选 `dd8a55c38fdd2aaea5920daa7597d316d6df6e44` 使用单独安装的最小修复 wheel，156 个包文件与该提交一致，且相比原始 wheel 仅 BOM 宿主模块的包文件改变。

| 场次 | 端点 | 结果 |
| --- | --- | --- |
| 01 | `127.0.0.1:18495` | 请求 `1a4d71bc-4c01-4915-9bc1-3831ef9f22aa` 在插入后读回收到 `com_error -2147352565`（无效索引）。回执保留 `attempted=true`、`may_have_changed=true`、`annotation_returned=true`、`source_unchanged=true`；图纸已置脏并按测试流程关闭。 |
| 02、03 | `127.0.0.1:18496`、`127.0.0.1:18497` | 独立新图复现。03 的 trace 显示 `InsertBomTable4` 和 `GetTableAnnotations` 已成功，错误发生于接口绑定准备阶段，尚未调用 `QueryInterface.ITableAnnotation` 或任何列 getter。 |
| 04 | `127.0.0.1:18498` | 修复后同一独占宿主 PID 7764 全程运行。单次插入、独立读取、另存、关闭及实际只读重开均通过，清理错误为空。 |

04 使用独立零件和装配，图纸通过前视图 `工程图视图1` 引用配置 `默认`。BOM 有四列，原生类型分别为 202、201、0、203，第三列绑定 `Description`。一条数据行包含组件 `bom-source-1`、零件文件路径、配置 `默认` 和数量 1。另存的 `bom-result.SLDDRW` 为 43,009 字节；使用新文档 ID 只读重开后内容一致，且文件关闭后的 SHA-256 不变。两份源文件的前后 SHA-256 一致。过期更新戳、错误租约、错误配置、缺少模板及重复插入均按预期被拒绝。

GB A4 `gb.drwdot` SHA-256 为 `8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783`，英文 `bom-standard.sldbomtbt` SHA-256 为 `288cba9dabda066383c44d8c86b56fa528c5ae84dd34f81c4396d459e444c5ff`。

本机 `sldworks.tlb` 的 `ITableAnnotation` IID 为 `{C108723C-AC56-4C08-9591-7980B0A5AAB2}`。修复只对 BOM 返回的注解对象执行显式接口查询，绑定由 BOM 宿主模块持有。General 字体校验继续使用通过 `IView` 取得的通用表格指针及其自身 `Text2` 读取；文档表格默认值操作继续调用 preferences API。两者均无 BOM 绑定调用。04 的插入、独立读回及只读重开各完成一次该接口查询。该场次也证实四列属性 getter 均返回成功。

集成基线为 `f8e4eaee6e8096be2657cadcf99914cda313cade`。集成候选中 BOM 原生模块与验收入口保持实测字节，Windows 原生证据对应上述修复候选；集成基线的常规回归由 Actions 执行。

[原件清单](drawing-bom-native-20261130-manifest.json) 包含首错、各场门禁 JSON、逐调用 trace、两份 wheel 和原生图纸及源文件的摘要。归档保留在本工作树的 `.task-evidence/drawing-bom-native-20261130/originals.tar.gz`。
