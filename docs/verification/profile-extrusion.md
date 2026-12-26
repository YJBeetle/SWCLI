# 从一张草图中选择一个材料区拉伸

`feature.extrude-profile` 默认在活动零件上创建首个单向盲凸台，也能在[已有单一实体上增料或切除](#已有实体增料与切除)。草图可以有多个分开的外环，只选指定外环及其全部内圆。旧的 `feature.extrude` 保持整张草图的语义。先在正在运行的 daemon 上查询 `swcli capabilities --operation feature.extrude-profile --json`，缺少此操作时不要切换为整张草图拉伸。

## 选择步骤

1. 准备可写、单配置的零件。首个凸台要求尚无实体或其他体。用 `sketch list` 或[多外环创建](disjoint-loops.md)返回的草图 ID。要求未吸收的二维草图，首个凸台的坐标系须与前视、上视或右视的标准原点坐标系一致。退出编辑和命令，清空选择，回退条位于末尾。
2. 在同一会话、同一文档和更新戳下读取材料区。将段的 `references.contour` 与材料区的 `outer_contour_id`、`hole_contour_ids` 对照，按成员几何确认目标。禁止按数组顺序猜测。原始 `se-` 引用只用来辨认成员。拉伸传入的是整组的 `sp-` 引用，不能剔除其中某个孔。
3. 持该文档的写租约提交一次。默认沿草图正法向，`--reverse` 反向。核对返回的 `document.update_stamp`、`feature.feature_id` 和 `geometry_verification`，需要持久化时再显式保存。

```sh
swcli --session modeler sketch inspect "$SKETCH" --material-profiles \
  --document "$DOC" --if-update-stamp "$STAMP" --json
# PROFILE 来自确认过成员归属的 material_profiles 项。
swcli --session modeler feature extrude-profile "$SKETCH" --profile-id "$PROFILE" \
  --depth-mm 5.5 --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" --json
```

SDK 用 `client.feature.extrude_profile(sketch_id=sketch, profile_id=profile, depth_mm=5.5, document_id=doc, expected_update_stamp=stamp, lease_id=lease)`。MCP 用 `execute`，操作名为 `feature.extrude-profile`。将 `sketch_id`、`profile_id`、`depth_mm` 和可选的 `reverse` 放入 `parameters`，文档 ID、预期更新戳和租约随请求传入。

## 写入和失败

- 宿主重新枚举整张草图，核对原生闭环和所有内圆的归属。快照同时绑定会话、文档、草图、更新戳、变换及完整成员。重开或编辑后重新查询。无法匹配时返回 `ProfileReferenceStale`。文档、草图 ID 或更新戳错误可能更早被拒绝。
- 采用[直接轮廓选择](region-binding.md)，按标记 4 逐项追加并核对完整选择与原生对象身份。没有整张草图、坐标点选或再次写入的回退路径。选区核对通过后只调用一次 `FeatureExtrusion3` 或 `FeatureCut4`。
- 写入前再次核实轮廓，防止选择变化而文档戳未变。清理时仅接受本轮仍可确认的轮廓，或由 SOLIDWORKS 自动选中的唯一新凸台。后者必须标记为 0、类型为 22，并通过两种选择读取方式与本次调用返回的特征双向比对。其他选择保留并报告清理错误。详见[带等径约束的实测](mixed-contours.md#只联动一个外环内的圆孔)。
- 重建后检查特征树、实际定义、草图归属及唯一实体。要求两端的外环和每个孔分别与目标匹配，每个边界段各有一个共同侧壁，再核对体积及表面积。裁剪弧在 [IEdge.Evaluate2](https://help.solidworks.com/2025/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IEdge~Evaluate2.html) 的边参数域核对端点和弧中点。原生合并或拆分边、额外面或无法验证的身份会导致拒绝。
- 超时、断线、`mutation.may_have_changed=true` 或清理出错时，先重新读取文档、选择状态和成品。写后失败可能已留下特征，不能自动重试。不会自动保存或回滚。

## Windows x64 原生专项

在清理选区前，开发版会在检查活动文档与草图后，重新读取轮廓身份和顺序，或确认当前仍只选中了本次创建的凸台。同数量替换、选区重排、选择另一个凸台均有离线拒绝测试。正常写入及清理见[按区孔径联动复验](mixed-contours.md#自动选中与改选保护)。

在 SOLIDWORKS 2025 SP5 上用自建草图的不同副本验证。保留首错，以下宿主对照均未保存。

| 提交 | 实测范围 | 结果 |
| --- | --- | --- |
| `74df51a1` | [三个客户端的只读查询](../../scripts/ci/verify_material_profiles.py) | 独立双孔外环与矩形，净面积分别为 716.238928 和 216 mm²，边界总长分别为 142.831853 和 60 mm。相同会话的材料区 ID 一致，更新戳保持 140，文件摘要不变 |
| `9ecfc226` | 直接宿主创建 | 选取一个外环及两个孔，返回 5.5 mm 盲凸台，重建成功。底层曲线求值与边端点不符，整轮失败。CAD 退出 0，任务退出 1 |
| `fb6e0a8b` | 独立新副本的边与曲线对照 | 同样的正向 5.5 mm 请求。两个半圆的边端点与边求值吻合，底层曲线按相同区间求值偏离端点约 14.14 mm。四条整圆边的两种求值均吻合。成品 1 个实体、8 个面、2 个孔，体积 3939.314105 mm³，表面积 2218.053048 mm²。CAD 与任务退出 0 |

[前视两阶段脚本](../../scripts/ci/verify_profile_boss.py)和[上视、右视脚本](../../scripts/ci/verify_profile_planes.py)分别检查保存重开和不同方向创建。调用方提供隔离实例、独立副本和原始记录。

### 公开操作实测

`b0460418` 的同一份 wheel 在六个独立实例上完成下表。前视两次写入分别从同一个只含草图的文件复制。只改所选区域、方向和深度，另一块区域不生成材料。各轮 SOLIDWORKS、daemon 和任务均正常退出，未强制终止。

| 入口和所选区域 | 方向与深度 | 面数 / 贯穿孔数 | 体积 mm³ | 表面积 mm² | 持久化 |
| --- | --- | --- | --- | --- | --- |
| SDK 前视，带半圆端的双孔外环 | +Z 5.5 mm | 8 / 2 | 3939.314105 | 2218.053048 | 保存后独立只读重开 |
| SDK 前视，相邻矩形 | −Z 3.25 mm | 6 / 0 | 702 | 627 | 保存后独立只读重开 |
| CLI 上视，带孔矩形 | +Y 4 mm | 7 / 1 | 333.734518 | 377.132741 | 未保存 |
| MCP 标准流右视，半圆 | −X 3.25 mm | 4 / 0 | 183.783170 | 213.358392 | 未保存 |

两次前视的错误材料区引用均返回 `ProfileReferenceStale`，未选取或写入。使用新查询的有效引用创建后，独立实例只读重开保存件副本，重新识别被吸收的草图和两个材料区。两组材料区 ID 均未复用，特征、端面、孔、体积和面积与各自写入结果一致，文件摘要不变。上视、右视的相邻三角形都未拉伸。此处未覆盖非标准支撑坐标系、合并到已有实体或一次选取多个材料区。

## 按点选区的批处理

在 Windows x64、SOLIDWORKS 2025 SP5 上以 `2547102c` 的本地构建包运行[公开 SDK 专项](../../scripts/ci/verify_profile_diameters.py)。写入阶段使用 `run_stage(..., batch_profile=True)`，在同一草图中准备矩形两孔区和三角形单孔区。改径已在计划外完成。

- 第一份[两步计划](../design/batch-references.md#select-one-material-profile-by-a-point)指定孔心 (4, 5) mm。检查成功，拉伸为 `not_executed`，再次核对原草图和更新戳未变。
- 第二份计划指定 (10, 6) mm。检查后在戳 144 用当前分区引用拉伸 6 mm，完成时戳为 146。结果为单实体、8 面、2 个直径 5 mm 的孔，体积 1780.380551 mm³。相邻区的圆仍为直径 4.5 mm。
- 调用方显式另存。独立进程以完整解析、只读方式打开副本，复核草图、原驱动、孔位及实体几何。原件与副本 SHA-256 均为 `9499779ebe555a93aaaabf474d6b5cc53e4d6de71a1d3e3f2d2f97b71d7c026c`。两阶段均正常退出，无强制清理。

本轮原生证据限 SDK。CLI 在本地以模拟回执验证调度，MCP 仅支持离线检查。计划没有自动改径、保存或重开。

## 改径后重新选区

在 Windows x64、SOLIDWORKS 2025 SP5 上用 `0ef35261` 的本地构建包运行[公开 SDK 专项](../../scripts/ci/verify_profile_diameters.py)，写入阶段指定 `run_stage(..., batch_edit=True)`。样件已在计划外建立等径关系和驱动尺寸。以下坐标均为草图局部坐标，单位 mm。

- 点 (6.25, 5) 距孔心 (4, 5) 为 2.25。直径从 4 增至 5 会覆盖该点。[四步计划](../design/batch-references.md#edit-linked-holes-before-extrusion)仅发出首次检查，其余三步均为 `not_executed`。复查草图未变，更新戳仍为 142。
- 改选 (10, 6) 后，孔心 (4, 5) 和 (16, 8) 对应的孔从直径 4 联动改至 5，相邻三角区孔径仍为 4.5。重新检查后以新材料区引用拉伸 6，更新戳 142 → 144 → 146。
- 调用方另存后，独立进程完整解析并只读重开副本。孔位和孔径一致，单实体、8 面、2 孔，体积 1780.380551 mm³，面积 1237.955743 mm²。原件与副本 SHA-256 均为 `c63cc70073818b8be318602e50dcef6d661e99e39613b8848fdde2d59196092d`，核验前后不变。两阶段进程均正常退出。

实机执行限 SDK。保存、重开和测量都在计划外完成。MCP 只检查计划。

## 计划内显式保存

在 Windows x64、SOLIDWORKS 2025 SP5 上用 `ce470177` 的本地构建包执行[公开 SDK 专项](../../scripts/ci/verify_profile_diameters.py)。写入阶段以 `batch_edit=True, batch_save=True` 创建独立测试件，先在计划外另存空白零件并创建带联动孔的草图，再在四步计划末尾追加 [`document.save`](../design/batch-references.md#save-a-profile-plan)。

- 点 (6.25, 5) mm 会被扩孔覆盖。只执行首次检查，后四步均未发出，草图和磁盘文件摘要未变。
- 点 (10, 6) mm 的五步均成功。改径、复查、拉伸后用戳 146 保存，错误和警告均为 0，保存后戳 146，修改标志为假。
- 写入进程关闭测试件后，另一个进程以完整解析、只读方式打开同字节副本。两孔直径均为 5 mm，相邻草图孔径 4.5 mm。单实体、8 面、2 孔，体积 1780.380551 mm³。原件和副本 SHA-256 均为 `311ac90053daae8ab3c76691afafc4114115395ca9aa9a9b0b343b0f0023618e`。两阶段均正常退出。

重开由验证脚本独立调度。该轮未执行 CLI 或 MCP 实机写入。

## 跨四象限六孔支架

Windows x64、SOLIDWORKS 2025 SP5，沿用 `ce470177` 产品包，使用 `74b00685` 的[验收脚本](../../scripts/ci/verify_profile_diameters.py)。写入阶段传入 `layout=BRACKET, batch_edit=True, batch_save=True`，独立读取阶段传入 `layout=BRACKET` 和写入回执 `previous`。建件、另存空白件、创建草图和初始等径关系都用公开 SDK，在计划外执行。

外框以原点为中心，40 × 28 mm。六个孔心依次为 (−16, −9)、(−3, −8)、(12, −7)、(−13, 7)、(2, 9)、(15, 6) mm。另一个三角区带一个直径 4.5 mm 的孔。

- 选点 (−13.75, −9) mm 会被扩孔覆盖。首次检查后其余四步均未发出，草图、戳及文件摘要不变。
- 选原点后，六孔从直径 4 联动改为 5 mm，复查后用新引用拉伸 6 mm 并保存。更新戳 142 → 144 → 146，保存错误与警告均为 0。后三个从动孔的回执顺序与输入不同，按段引用逐一核对孔心。相邻区孔径不变。
- 独立进程完整解析并只读重开副本，复核原驱动、五个等径关系、六个孔轴、孔径、所有平面及圆柱面。单实体 12 面，体积 6013.141653 mm³，表面积 3385.867229 mm²。原件和副本 SHA-256 均为 `4e858d488d146df0bf72910d7d43da81550b62a597674c2974c4b164f33799e6`。两阶段均正常退出。

本轮限公开 SDK。六孔随首个凸台生成，未对已有实体执行切除。后续开发版的局部切除单独验收，见下。

## 只读复核完整面数上限

在 Windows x64、SOLIDWORKS 2025 SP5 上，以 `4d0d6ef6` 的本地构建包通过公开 SDK 完整解析、只读打开上述六孔支架副本。在同一文档、同一更新戳下执行两次 `entity.list(kind="face")`。

| 输入 | 结果 |
| --- | --- |
| `max_faces=10` | `EntityObservationUnavailable`，消息含 `actual=12, limit=10`，未返回部分列表 |
| `max_faces=12` | 返回全部 12 个面，观察状态未变 |

文档更新戳保持 146，修改标志为假，源件与副本的 SHA-256 均未改变。进程正常退出。该验证覆盖单实体完整列表的计数限制，未验证分页或超大装配。

## 计划内独立只读重开

开发版 `f86ea70f` 在 Windows x64 SOLIDWORKS 2025 SP5 以公开 SDK 运行
[六孔支架](#跨四象限六孔支架)。[运行入口](../../scripts/ci/verify_profile_diameters.py)
传入 `layout=BRACKET, batch_edit=True, batch_save=True` 和第二个空闲宿主的
`batch_reader`、`batch_reader_pid`。首次双实例准备未能证明进程独立，在建模前停止。
新样件改用明确绑定 PID 的独立宿主。被增大孔覆盖的选点只完成第一次检查，
其余五步未执行，文件摘要不变。正确选点完成检查、改径、复查、拉伸、保存、
只读重开。两个 PID 不同，核对单实体、12 面、6 个 Ø5 mm 孔的中心、深 6 mm、
体积 6013.141652942299 mm³、面积 3385.8672286269302 mm²，关闭读取文档后
文件 SHA-256 仍为 `47e723f1c4aa2d76074449a6bd333e5efa8b8064676b3bff82c27821996ccdb9`。
两套进程和任务自然退出 0，无强制回收。原始记录 SHA-256 为
`bb4e7d900b5e297610acca69d64e0043c964f15e424f81ffd5bc0591910ee92a`。
CLI 与 MCP 此次只验离线检查。MCP 未提供批量执行。

## 已有实体增料与切除

在同一张草图上先用 `sketch.inspect` 取当前材料区。给 `feature.extrude-profile` 加 `--material add`（并入实体）或 `--material cut`（切除）。只接受一个原生实体和一个可辨认的平面支承。默认草图位于支承面上。指定 `--support-distance-mm` 时，盲深从草图面计量，净厚度为盲深减去该距离。先在草图坐标系里核对方向，按需传 `--reverse`。

写入前抽查轮廓投影的端点、中点及圆上四点，复核支承与实体。采样无法证明整片投影在面内。写后核对端面、侧面、单实体、面积和带符号的体积变化。多目标、相交侧壁、穿透或合并后少面等情况超出验证范围。核验失败仍可能已修改，检查回执后重新读取。

- [单件双区域](../../scripts/ci/verify_profile_material.py)在 100 × 60 × 10 mm 料块上切深 3 mm，保留 6 个 Ø3 mm 圆柱岛。用另一外环反向增高 4 mm，保留 Ø4.5 mm 孔。两段各自将保存与独立只读核验放进同一计划。公开 SDK 在 Windows 33.5.0 实测 23 面、56767.234502 mm³，再到 29 面、57663.617251 mm³。核对七处轴线和直径，两个实例正常退出。首轮脚本误从保存后快照取文档 ID，切除重开成功后脚本失败，写进程被监督终止。修正后使用新件，完整记录摘要为 `30a59c748a213a8a9db5d14b4bbf7e3411356cee32a5fc782571696a7c7456f7`。
- [不同支承](../../scripts/ci/verify_profile_support.py)在实体面上添加 12 × 8 × 3 mm 凸台，在相距 2 mm 的基准面向内切 5 mm，实际去除 8 × 10 × 3 mm。公开 SDK 保存并在新进程只读重开，均为 16 面、134448 mm³。凸台顶面与槽底分别在 Y = 31、25 mm，文件 SHA-256 为 `932cdff8e2a2d9357fb55a133e681120b0ee6d3a4d4cb2a949fd77ebb91444c0`。仅就这两组新增组合报告 SDK 实机结果。
