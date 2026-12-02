# 修订表实例的 Windows 原生证据

范围为 SWCLI 私有校准、SOLIDWORKS 2025 SP5（33.5.0）、单张 GB A4 图纸、一个修订表及一条 A 行。

- `2f343062` 插入修订表及 A 行，首次另存成功。已有实例的说明单元格经 `Text2` 改写可读回，文档保存标记仍为 false，门禁停在原首错。
- `293a9e54` 复用已保存 A 图的新副本。旧值冲突与同值请求无 setter；实际改写后显式 `SetSaveFlag`，全表和原始单元格重读一致，另存 `true/0/0`。
- `ac448a06` 在独立自有进程中只读打开固定另存件，实际只读、非 view-only、非 Detailing、打开错误和警告均为 0。该图只有 sheet pseudo-view，因此公开分类保持 `actual=unknown`、`matches_request=null`。独立读回 A 行和完整说明，文件摘要一致。
- 带四个模型视图的详图 B 对照中，仅另存的图纸正常导出 PDF；插入修订表及 A 行后，表和四个模型视图均持久化，同路径的 PDF 导出返回 `false/1/0`。指定页模式 3 已读回 `Sheet1`。可写打开同样返回 `false/1/0`，活动文档及四个引用均核对为预期原生对象。两份部分 PDF 经 Poppler 150 DPI 渲染像素相同，缺少修订表和部分详图线条。
- 表级 `ITableAnnotation.SaveAsPDF` 的装机签名为 `FileName: VT_BSTR → VT_BOOL`。在独立自有会话实际 resolved 只读打开固定图纸后，注解可见性为 1，原生显示文本包含表头、修订 A 和日期 `2026/12/2`，说明单元格在此样件中按设计为空。该调用一次返回 true，生成 16,345 字节、含 EOF 的 PDF（SHA-256 `1cc445bf3b7cab4a72351a64c14eb30f866f6ca243a6c30dd0a1d6e51c0f438c`）。
- 表级产物仍显示缺表的部分整页。表头、A 行和日期均未渲染，其 Poppler 150 DPI PNG 与指定页整页失败件完全相同（SHA-256 `cf8c43a6a261a7726fa26cb716dc1492ebe655e77169c4edaf7793b3888a3f46`）。输出内容未通过。绘图内存状态由干净变为待保存，磁盘图纸 SHA-256 保持 `f224907eebe13757e5f0104d603f0cb2ad737f0e5a51b76a7ed66e178aa51f72`。worker、CAD 和外层均实际退出 1，状态门禁保留失败。
- 在已激活的 Windows 11 AMD64 工作站中，独立自有 CAD 实际 resolved 只读打开已保存的下缘图纸与引用零件。显式对 Microsoft Print to PDF 调用一次 `PrintOut4`，输出 A4 横向单页。中文表头、A 行与日期、四个视图、详图符号和分隔线均经渲染复核，表与视图无重叠。
- 虚拟队列前后均空闲，默认队列、策略、Spooler 和文件摘要一致。采样未看到瞬时打印作业，原始回执保留 `no_job_seen`。CAD 持有句柄记录自然退出 0，worker 和外层实际退出 0。旧图纸写入回执中的 CAD 退出 1 仍作为保存件来源保留。
- 本次通过的是 `scripts/ci/run-revision-print-readonly.py` 的私有虚拟打印入口。使用冻结的现有保存件与明确队列，并在宿主用 `scripts/ci/audit-revision-print-readonly.py` 核对 PDF 和真实退出记录。通用 `SaveAs3` 的缺表结果及其门禁仍保留。

| 原件目录 | ZIP SHA-256 |
| --- | --- |
| `revision-table-2f34306-run1/original.zip` | `90e7512da47a858e7975fd5d8147831c53ed896813ce025559a299f488584b60` |
| `revision-table-293a9e54-run1/original.zip` | `c50b599754f84d0615a0941185fa9842560872ebb9cf0a071fae4cf14f472c4d` |
| `revision-table-readback-ac448a0-run1/original.zip` | `4f25345cab4e45d74ed15649f83989a6ba207eaef10d84cde4bcf4603729e6e8` |
| `detail-save-only-run1/reader.zip` | `e4d2ce026950cf24eb64bbb2b87cc4973e2a88398857de7b9de9a04a9c3dc213` |
| `revision-specified-sheet-run1/original.zip` | `f13dc2c1605f1c0f131ff495332f4768fdae21c275467fbbfe36afbf288f3b4d` |
| `revision-writable-pdf-run1/original.zip` | `aed7dd1c668c3a5b6020161edcf2ab26b51223f1679209e5e5fbae7b38e71700` |
| `revision-table-pdf-run1/original.zip` | `9fb6fa411fc74523198f388685034aeff9021e0ad9348811ca69755a1457cc0f` |
| `workstation-revision-print-3e69c470-run1/original.zip` | `3f49222aa988fbe07a39fef433a87602f40076c4c8e26ff54acb97fdbfc55023` |
