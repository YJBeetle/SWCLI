# 圆心 X/Y 驱动尺寸原生验证

[Windows 公开入口验收](public-modeling-sheets-2026-12-12.md)已验证 CLI 创建、SDK 和 MCP 分轴修改，以及三端只读重开识别。[早期原生验证](next-native-2026-12-12.md)使用私有脚本直接调用适配器。

## 公开调用顺序

使用 daemon 独占的隐藏 SOLIDWORKS 2025 SP5（33.5.0）。只打开一个活动、单配置、非仅查看的零件，退出草图编辑并清空选择。创建与移动只允许在同一未保存的可写零件中完成。下面的 ID 均替换为实际返回值，各 `STAMP` 取对应操作的 `document.update_stamp`。如已持有写租约，写操作带上相应租约。任何一步失败即停止，保留可能已发生的修改。

```powershell
swcli document create --type part --json
swcli sketch rectangle --plane front --width-mm 40 --height-mm 30 --document DOC_ID --json
swcli feature extrude RECT_ID --depth-mm 10 --document DOC_ID --json
swcli sketch circle --plane front --radius-mm 3 --center-x-mm 4 --center-y-mm 5 --document DOC_ID --json
swcli sketch dimension-diameter SKETCH_ID --diameter-mm 6 --document DOC_ID --json
swcli sketch dimension-circle-position SKETCH_ID --diameter-id DIAMETER_ID --document DOC_ID --if-update-stamp DIAMETER_STAMP --json
swcli feature cut-extrude SKETCH_ID --through-all --document DOC_ID --json
swcli document rebuild --document DOC_ID --json
swcli dimension set-circle-position SKETCH_ID --axis x --value-mm 8 --document DOC_ID --if-update-stamp REBUILD_STAMP --json
swcli dimension set-circle-position SKETCH_ID --axis y --value-mm 7 --document DOC_ID --if-update-stamp X_STAMP --json
swcli document save-as NEW_PATH.SLDPRT --document DOC_ID --if-update-stamp Y_STAMP --json
swcli document close --document DOC_ID --json
swcli document open NEW_PATH.SLDPRT --read-only --json
swcli sketch list --document NEW_DOC_ID --if-update-stamp OPEN_STAMP --json
swcli sketch inspect CANDIDATE_ID --document NEW_DOC_ID --if-update-stamp OPEN_STAMP --json
swcli dimension discover-circle-position NEW_SKETCH_ID --document NEW_DOC_ID --if-update-stamp OPEN_STAMP --json
```

`RECT_ID` 是矩形草图 ID，`SKETCH_ID` 是未吸收圆草图 ID，`DIAMETER_ID` 取自该草图的 `dimension.dimension_id`。保存目标须为全新路径。重开后逐一检查候选草图，只将唯一已吸收、单段完整圆的 ID 用作 `NEW_SKETCH_ID`。沿用新文档的 ID 与更新戳。

| MCP `execute` 的 operation | Python SDK 方法 | 业务参数 |
| --- | --- | --- |
| `sketch.dimension-circle-position` | `client.sketch.dimension_circle_position` | `sketch_id`, `diameter_id` |
| `dimension.set-circle-position` | `client.dimension.set_circle_position` | `sketch_id`, `axis`（`x` 或 `y`）, `value_mm` |
| `dimension.discover-circle-position` | `client.dimension.discover_circle_position` | `sketch_id` |

三者均要求 `document_id` 和 `expected_update_stamp`。MCP 业务参数放在 `parameters` 中。创建操作给已有 Ø6 驱动直径的圆加上两个偏移尺寸。移动操作要求原绑定存活、圆草图已由正向贯穿切除吸收且重建完成。偏移量为绝对毫米值，X、Y 均须大于 0.000002 mm，X 小于 16.999999 mm，Y 小于 11.999999 mm。拒绝无变化、零偏移、跨象限和触边。重新发现只读已保存且干净的零件，不建立移动绑定。

公开验收用例见 [public_circle.py](../../scripts/ci/gate_support/public_circle.py)。核对 CLI 创建、SDK 改 X、MCP 改 Y 后的 `dimensions`、`geometry_mm`、`metrics`，并要求只读重开后三端观察一致。过期戳、X = 17 mm 和重开后写入均须在修改前拒绝。本轮原生验收已核对板和孔草图的前视坐标变换、切除父草图身份、实体质心及关闭后的文件摘要。

## 私有脚本在专用 Windows 会话验证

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

在已装项目依赖的仓库根目录运行 `PYTHONPATH=.:src:tests python -m unittest test_circle_position test_public_circle_position`。覆盖模拟写入顺序、失败停止、状态漂移、重开条件及公开请求与返回契约。模拟板件和实体测量无法证明真实 SOLIDWORKS 运行结果。
