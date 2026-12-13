# 双孔板原生改深候选验收

本入口用已安装的候选 wheel 和原有 Windows 独占宿主执行真实写入。便携测试只验证模拟行为。通过原生验收前，不据此声明已经支持任意双孔板改深。

## 目标和限制

只允许同一工作进程、会话和租约中由 `feature.two-hole-plate` 刚创建、未保存的前视面零件。板宽 40 mm、高 20 mm，中心在原点，沿 +Z 盲拉伸 1 mm。孔心依次为 (12, 0) 和 (−12, 0) mm，半径均为 3 mm。每个新生成件仅能从 1 mm 改至 5 mm 或 10 mm 一次。两个值分别用新零件验证，禁止串联修改。

CLI 使用创建回执中的原拉伸 ID、精确文档 ID、原租约和创建后的更新戳。

```text
swcli --session SESSION feature set-depth FEATURE_ID --depth-mm 10 --document DOC_ID --lease LEASE_ID --if-update-stamp STAMP --json
```

SDK 调用 `client.feature.set_depth(feature_id=..., depth_mm=10, document_id=..., lease_id=..., expected_update_stamp=...)`。MCP 使用 `execute` 的 `feature.set-depth` 和相同参数与上下文。三条路径均使用原请求和结果格式。此操作不保存文件。开始暂存改深后即消耗该次编辑资格，失败也不自动重试或回滚。保存过的零件、重开件和任意同形零件均不取得写入资格。

## 独占执行和证据

在已准备好的 Windows x64 33.5.0 验收环境中，确认无现有 CAD，使用新目录并启用 MCP stdio 依赖。

```powershell
python -IB scripts/ci/verify-public-plate-edit.py --depth-mm 5 --output "$env:RUNNER_TEMP\public-plate-edit-5"
python -IB scripts/ci/verify-public-plate-edit.py --depth-mm 10 --output "$env:RUNNER_TEMP\public-plate-edit"
```

沿用 `verify-cli-batch.py` 的 `run_host`、持柄核验和清场。三个入口分别创建空白件与双孔板，CLI 先验证过期戳和 9 mm 请求拒绝。各件分别改深、保存为新文件、关图并核目录为空，在同一宿主用新文档及特征、草图 ID 实际只读解析重开。此项不证明跨进程重开。三次测量均校验一个实体、四线两圆、六平面与两孔壁。若厚度为 d，截面积 A = 800 − 18π，体积 A·d，表面积 2A + (120 + 12π)·d，质心 (0, 0, d/2)，采用毫米单位。

保留 `plate-<route>-*` 各阶段、`<route>-edit.json`、`daemon.stderr` 和 `report.json`。原生日志应绑定三个创建请求共 21 次创建调用及三个改深请求共 12 次写入调用，包括每次唯一的 SetDepth、配置范围设置、ModifyDefinition 和 EditRebuild3。另核实际只读状态、重开后健康及源摘要不变，独立判定 CAD 与守护进程正常退出、无强制清理和外层退出 0。
