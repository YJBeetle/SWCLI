# 分离外环与选中区域的原生身份观察

[只读探针](../../scripts/ci/verify_region_binding.py)用于验证一条候选路径。从已知草图的原生段和轮廓能否找出唯一带孔区域，且选择后取回的仍是同一区域。它没有公开操作，也不验证拉伸。离线模拟和真实 SOLIDWORKS 回执分开记录。

## 输入与运行

监督器提供空闲、隐藏、独占的 SOLIDWORKS 进程，在其 STA 中调用 `run_stage(app, path, expected_sha, record)`。导入路径包含与探针配套的 [verify_loops_sdk.py](../../scripts/ci/verify_loops_sdk.py)、[verify_hub_sdk.py](../../scripts/ci/verify_hub_sdk.py) 和同一版 SWCLI。监督器负责准备一次性副本，记录进程身份、版本、真实退出和清场情况。探针不自行创建或接管进程。

- `path` 是上述 SDK 创建并独立重开的合成件的本地绝对路径副本。使用一个前视 D 形外环、两个圆孔和一个分离四边形。输入不得是用户文档、唯一原件、链接或共享目录文件。
- `expected_sha` 由调用者从已核实的创建回执传入，不能用待测副本自行生成预期值。`record(**event)` 应逐条持久化原始 JSON 事件，避免进程异常时丢失已观测的矩阵。
- 打开前核文件身份和摘要，要求宿主无文档。以 resolved、只读模式打开，核对错误、警告、实际模式、路径、活动文档双向身份、配置、修改状态、更新戳、选择和草图编辑状态。核对无实体、恰有一张未吸收的前视草图及完整有向圆弧和直线、圆孔几何。

## 证据与判定

1. 在同一草图上保留原生段及草图内键。用 [ISketchContour](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchContour_members.html) 的 `GetSketchSegments`、`IsClosed`、`Sketch` 验证四个原生闭轮廓和成员归属，再读 `GetEdgesCount` 和 `GetEdges`。事件中的 `d`、`quad`、`hole0`、`hole1` 仅是本样件局部角色。
2. 从 [ISketchRegion](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchRegion_members.html) 的 `GetFirstLoop` 遍历 `GetNext`，逐环记录 `IsOuter`、`GetEdgeCount` 和 [GetEdges](https://help.solidworks.com/2024/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ILoop2~GetEdges.html)。`edge_source` 区分空数组、空返回、计数矛盾与异常。`geometry` 是辅助的原生参数读数，不能代替身份或证明扫向。
3. 每份 `matrix` 保留原始行列索引。`region[i]/contours` 的行是区域内各环的边，列是各轮廓的边。每格依次是行对列、列对行的 `IsSame`。仅接受严格整数对 `[1,1]` 或 `[0,0]`，每行恰有一个一致匹配，每个环完整消耗一个轮廓，同一区域内不可重复用边。要求 D 形带两内环，四边形无内环。两圆孔可以各有一个单独的圆盘区域，不能将圆盘用作带孔材料区域。
4. 仅当该样件有唯一一外两内区域时，观察一次 [ISketchRegion.Select2](https://help.solidworks.com/2024/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.ISketchRegion~Select2.html)。初始选择必须为空。记下原有 `EnableContourSelection`，启用后设置 `Mark=4`。该标记取自[官方区域选择示例](https://help.solidworks.com/2025/english/api/sldworksapi/enable_contour_selection_example_vbnet.htm)，示例使用坐标选择。直接按区域对象选择并保留全部孔仍须实测。轮廓边为空或身份比较不可用时，这次选择只能补充诊断，既有失败保留。
5. 核对选择总数、标记 4 的数量均为 1，选择标记为 4、[区域类型为 95](https://help.solidworks.com/2025/English/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swSelectType_e.html)。按 `GetSelectedObject6(1,-1)` 和 `GetSelectedObject6(1,4)` 分别取回，记录与各原区域的双向比较。两次都须独立匹配完整轮廓矩阵 `selected[k]/contours` 和原候选各环矩阵 `selected[k]/original`。区域代理双向返回 2 表示不支持，不能用作身份肯定。显式矛盾、非对称或任一边身份不明均失败。
6. 仅清理由本次选择产生的选择，恢复选项，复核状态。在仍绑定原活动文档且干净时以 `discard=False` 关闭，核宿主为空、文件身份与摘要不变。异常时各清场步骤分开尝试，拒绝关闭身份不明或已修改的文档。无重建、特征写入、保存、文件属性更改或自动重试。

每次失败以 `region_failure` 记录阶段和错误，最终 `region_binding.failures` 按发生顺序保留首错和清场错误，失败后抛出首错。成功只表明本样件在本次只读打开中建立了边与区域的绑定，`binding_verified=true` 且 `native_verified=false`。不推断其他样件、跨会话引用、写入后的定义或未选区域的实体结果。

## 便携复核

从仓库根运行 `PYTHONPATH=src:.:tests python -m unittest test_verify_region_binding test_verify_loops_sdk test_windows_sketch_loops test_sketch_loops test_windows_edge_geometry`。模拟覆盖乱序枚举、可选圆盘、双向身份不支持、空边、重复或错环、错误标记、文档切换、记录异常及清理失败。真实原生结果以监督器留存的原件为准。

## 2026-12-20 UTC · 区域选择成功，边身份未证

以 `5d261aae` 探针运行 `region0801`。私有原始 ZIP 的 SHA-256 为 `acba6d21b59e844605ff4b7b6a93093e21a38303d519118da2d1ff328ac3dfd4`，CRC 通过。包内零件与打开前、关闭后的 SHA-256 均为 `2b3bcfdc1441000ade3090e17328d4f1b3c4750e351b1d75d870325cdea21da7`。原件留在监督器归档中，仓库只记录摘要和观察。

副本实际以 resolved、只读、非 view-only 打开。唯一前视草图的四个闭合轮廓均能读取边，原生段归属可核对。四个区域依次有 1、1、6、4 条环边。仅第三个区域有一外两内三个环。首错是 `region[0].binding` 找不到唯一匹配边。对第三个区域的直接选择仍返回 true，两种索引下均选中 1 项、标记 4、类型 95。

| 原始矩阵 | 双向比较格数 | 每格原值 |
| --- | ---: | --- |
| 四个区域各环边对十条轮廓边 | 120 | `[0,0]` |
| 全部及标记 4 两次取回的六条边对十条轮廓边 | 120 | `[0,0]` |
| 两次取回的六条边对原候选的六条边 | 72 | `[0,0]` |
| 两次取回的区域对象对原四个区域对象 | 8 | `[2,2]` |

共 312 格边身份均未匹配，区域代理的 8 格直比均不支持。不能根据选中数量、几何相同或一外两内结构断言是同一对象。清理后选择为 0，轮廓选择开关恢复为 false，配置保持默认，更新戳始终 140，修改标记始终 false。副本正常关闭，宿主剩余文档 0，CAD 退出 0，任务退出 1，`binding_verified=false`。此轮未创建拉伸，未证明孔保留或未选区域为空。
