# OpenSCAD 双孔板的 Windows x64 验收

本入口沿用板厚验收的专用宿主、安装的 wheel、独占隐藏 SOLIDWORKS、进程身份校验及退出检查。仅在准备好的 Windows x64 验收环境中，使用全新的 RUNNER_TEMP 直接子目录运行。会创建、保存、关闭并重新打开测试零件。

~~~powershell
python -IB scripts/ci/verify-scad-plate.py --output "$env:RUNNER_TEMP\scad-plate"
~~~

验收从[固定样件](../dev/scad-plate.scad)读取源字节。两个隔离 Python 子进程先后运行 [scad-plate.py](../dev/scad-plate.py) 和 [plan-plate.py](../dev/plan-plate.py)，第二个子进程直接读取第一个子进程的标准输出。保留以下原件。

- `plate.scad`、`scad-output.json`、`scad-plan.json` 和 `scad-hashes.json` 记录原始输入、两个输出以及输入、脚本和输出的 SHA-256。每个子进程分别记录命令、退出码和标准错误。
- CLI 样件必须为 40 × 20 × 1 mm、半径 3 mm、中心 X = ±12 mm 且 Y = 0 的双孔板。`plate-cli-stale.intent.json` 和 `plate-cli-create-plate.intent.json` 使用计划生成的原始参数顺序，并追加本轮文档、租约和更新戳。前一次须拒绝过期戳，后一次须获得匹配的特征回执。SDK 的 50 mm 样件、MCP 的 1 mm 样件及原有拒绝测试保持不变。
- `scad-audit.json` 记录两个请求 ID、退出码、命令和回执摘要，以及 CLI 零件摘要。同步复查输入、转换、计划和两次调用。`report.json` 的 `business.scad_audit_sha256` 将这份记录与三组保存及只读重开结果关联。还须独立核对实际原生调用、CAD 和 daemon 自然退出 0、无残留和外层退出 0。

转换器按公称半径输出解析圆孔。计划仅作估算，验收依赖实际测量、草图、特征定义和实体面。便携测试只在两个脚本均就绪时运行，使用真实转换、计划子进程和 CLI 参数解析，模拟 CAD 宿主及回执，不代表 Windows 验收结果。
