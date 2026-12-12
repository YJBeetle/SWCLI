# 圆心 X/Y 驱动尺寸原生验证

此实验入口仅生成一件前视基准面零件，不接受现成文件，也未注册 CLI、SDK、MCP 或 daemon 操作。该样件已完成 [Windows x64 原生验证](next-native-2026-12-12.md)。正向范围是单配置、第一象限、一个完整圆。零偏移、跨象限、已有任意草图、从历史模型发现后写入及批量移动均不在本次范围。

## 在专用 Windows 会话验证

使用经过核对的同一提交脚本和已安装 wheel，记录完整提交、脚本与 wheel 摘要、Python 环境及 SOLIDWORKS 版本。确认没有既有 CAD，只在独占会话、受外层限时监督时执行一次。脚本复用已有 through-all 的独占宿主入口，另持有校验过进程创建时间、映像路径和同一文件身份的句柄取得退出码。脚本自身不负责在 COM 调用挂起时终止进程。示例采用 Windows-2025 托管安装路径，须预建环境变量 SWCLI_SMOKE_ROOT 指向的父目录，输出子目录必须全新。脚本核对 worker 与 CAD 的实际会话相同，不限定具体编号。

```powershell
$sw = 'C:\Program Files\SOLIDWORKS'
python -I scripts/ci/verify-circle-position.py --write-generated-part `
  --cad-image "$sw\SLDWORKS.exe" --swconst "$sw\swconst.tlb" `
  --output-dir "$env:SWCLI_SMOKE_ROOT\circle-position"
```

1. 创建 40 × 30 × 10 mm 板，在 (4, 5) mm 处创建 Ø6 圆，先标直径，再从原点到圆心分别标水平与竖直驱动尺寸。核对精确草图、两点的局部身份、配置、驱动状态和关闭编辑后的完整尺寸链。若第二个尺寸失败，保留第一个的记录，放弃后续切孔和保存。SOLIDWORKS 不保证这些调用可事务回滚。
2. 贯穿切除后，分别将 X 改为 8 mm，再将 Y 改为 7 mm。各次仅写当前配置，核验另一轴、直径、真实几何、尺寸与草图归属、重建诊断和贯穿定义。三次实体检查均要求单实体，并比较解析体积、表面积和质心。孔面积为 A = 9π mm²，剩余实体的预期质心为 (−Ax/(1200−A), −Ay/(1200−A), 5) mm。只比体积无法识别孔未移动或镜像。
3. 一次保存，关闭后核空目录，在同一专用 CAD 进程重新打开原文件并实测只读、非仅查看。通过唯一切除的直接父草图重新发现三项驱动尺寸，重新验证 (8, 7) mm 和实体几何，不沿用旧句柄。确认文档未改脏、更新戳和配置不变、关闭后文件 SHA-256 不变。
4. 保留输出中的 `identity.json`、`admission.json`、`native-call.jsonl`、`trace.jsonl`、`report.json`、`exit.json`、原生 SLDPRT 与外层监督回执。成功要求业务全程完成、清理错误为空、CAD 自然数值退出 0、脚本和外层退出均为 0。缺失回执、仅有成功保存或只有进程消失都不足以通过。私有脚本验证即使成功也不代表公开入口已验收。

## 便携复核

在已装项目依赖的仓库根目录运行 `PYTHONPATH=src:tests python -m unittest test_circle_position`。覆盖模拟写入顺序、失败停止、状态漂移和重开条件。原点特征返回的原生点、点选择读回、尺寸类型与重建后 COM 身份仍需在目标版本上核实。
