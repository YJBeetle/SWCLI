# 公开 BOM 本地字面值单元格编辑

`drawing.bom.edit` 支持原生 Windows SOLIDWORKS 33.5.0 中单页 A4 图纸上一个未拆分的零件级 BOM。先用 `drawing bom list` 取得 BOM 特征名称、零起始行列和显示文本。编辑同时核对 `Text2` 原始值、显示值、文档更新戳和写租约。目标须为带组件的数据行、可见且未合并的单元格、未绑定属性的用户定义列。字面值限制在 128 字符内，允许 Unicode 字母数字、下划线、空格及常用标点 `.,:()/+-`。同值请求保留写前检查，跳过 setter。

```powershell
swcli --session bom-check drawing bom edit --document d-ab12cd --if-update-stamp 42 --lease l-ab12cd34ef56 --table-name '材料明细表1' --row 1 --column 4 --expected-text= --replacement 'Local proof' --json
```

SDK 方法为 `client.drawing.bom.edit(...)`，MCP 使用 `execute` 并指定操作 `drawing.bom.edit`。成功回执包括 `changed` 与读回表格，保存由调用方显式执行。失败回执的 `mutation.may_have_changed` 为真时，setter 已跨入调用边界，调用方应重新枚举现场。首错和可取得的现场表格均保留。

## 私有证据与公开 Windows 门禁

私有候选 `971d2e96914ad78d63f1c22e5bd800b5176a5128` 在 Windows SOLIDWORKS 33.5.0 上拒绝四个受保护列。第五列 `LOCAL NOTE` 经真实模板导出、重新插入并再次确认可编辑、可见、未合并、无属性绑定。仅一次 `Text2` 写入，原始及显示矩阵仅目标值变化。独立 `SaveAs3` 返回 `True/0/0`，实际只读重开读回一致。原 seed、装配、零件、图纸模板摘要相同。原件存于私有本地证据目录 `.task-evidence/bom-local-cell-native-20261201/`。 [原件与输入摘要](../verification/drawing-bom-local-cell-20261201-manifest.json)

下一轮在独占 Windows 席位使用安装的候选 wheel 运行 `scripts/ci/verify-drawing-bom.py`。增加 `--local-cell-edit`，将 `--bom-template` 指向摘要为 `a09af296a88d39427d0b2a9d52db1d7b81b9eed698084b9e923df1d08f811375` 的私有原件 `bom-local.sldbomtbt`。门禁创建新测试件，验证四列拒写、租约与戳拒绝、过期文本、单格成功、同值零写、独立保存与实际只读重开。
