# BOM 本地字面值编辑公开 Windows 验收

2026-12-01，使用 [GitHub Actions 46522605862](https://github.com/YJBeetle/SWCLI/actions/runs/46522605862) 精确提交 `f00990ff80476faf915af509d852bcc04d695132` 的原始 wheel。artifact ID 为 `15428830729`，ZIP SHA-256 为 `325412f48f208c1b5fa20c847a5836b9ccdb577ceb2c33df32f94668d8464faf`，wheel SHA-256 为 `b7fa851a74bea7da1c2071e3b680a750a3b74c4ff91bf1934da93d7b22ed5d59`。168 个包文件在提交、wheel 和 Windows 安装目录逐字节一致。

Windows Console 1 启动前 CAD 和 daemon 相关进程及测试端口监听均为 0。使用独占隐藏 SOLIDWORKS 33.5.0 简中宿主 PID 9868、端点 `127.0.0.1:18499` 和新目录 `C:\swcli-bom-public-f00990f\case-01`。原生五列 BOM 模板 SHA-256 为 `a09af296a88d39427d0b2a9d52db1d7b81b9eed698084b9e923df1d08f811375`，GB A4 图纸模板 SHA-256 为 `8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783`。两模板验收前后摘要一致。

- 通过公开 CLI 验证四个保护列、过期文本、过期戳和错误租约均拒绝，独立枚举显示未变化。相同目标值请求成功返回 `changed=false` 且未写入。
- 正例请求 `94d70423-fc25-47b6-8939-9b8472332a17` 在第 1 行、第 4 列（零起始）将空值改成 `Local proof`。Trace 中写入前有原始 `Text2` 和 `DisplayedText2` 读取；全部编辑请求合计仅有该正例的一对 `Text2.put` begin/end。
- `SaveAs3` 返回 `True/0/0`，实际另存 44,964 字节的 `bom-result.SLDDRW`。关闭后以新文档 ID `d-5a6c5q` 实际只读重开，完整 BOM 与写后读回一致。关闭后的图纸摘要与保存后相同，生成的两个源文件在验收前后也一致。
- 门禁、daemon stop 退出码均为 0，文档清单为空，进程和受检监听端口均为 0。Windows 正常关机，`Pause idle` 恢复为 `on`。

原件保留在集成工作树 `.task-evidence/bom-public-native-20261201/`。[原件摘要](drawing-bom-cell-edit-public-native-20261201.sha256)覆盖门禁回执、逐调用 trace、退出回执及三份原生文档。公开 Windows 原生通过绑定到 `f00990ff`；集成候选基于远端 `86576ee248dc3e793f9de5e4fd630227fe70d77a`。
