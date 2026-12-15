# K20：矩形三内孔四环轮廓候选

## 状态与整合范围

2026-12-15，候选 2a053a2c 在 Windows ARM64 客体与 AMD64 进程上通过 SDK 初始化、创建、检查、保存与独立只读重开。实测 7 段、4 闭环、1 材料区、9 面、3 贯穿孔，体积 11560.177028497428 mm³。两宿主正常退出，保存件与副本 SHA-256 均为 9b09b747da6cb5872c8328123b5ea1cc5de295119e47689999147f817c893d1d。CLI 与 MCP 尚未实测。

返回值恒标注 `qualification: candidate-unqualified`。运行时检查成功也不自动把候选升级为已核准能力。

实现优先隔离于 `three_hole_plate.py`、`hosts/windows_three_hole_*.py`、`daemon/three_hole_operations.py`。
公共文件仅新增两个目录项、两个处理器、CLI 参数与结果校验分支；SDK 由原生成器生成；MCP 沿用通用 execute/catalog。
既有双孔操作、双孔一次性改深绑定与工作流不改。整合者可独立评审这些接线。

## 固定支持域

- 操作 `feature.three-hole-plate`：front 主基准面，矩形 `(-20,-15)` 至 `(20,15)` mm。
- 三个整圆为 `(-10,-5), r=3`、`(6,-3), r=2`、`(0,8), r=1` mm。请求顺序任意；不按 COM 数组顺序分配角色。
- 恰好四直线、三整圆、四闭合轮廓，正向 10 mm blind boss，一实体、九面。
- 仅 native Windows SOLIDWORKS 2025 SP5 / revision `33.5.0`；单配置、活动、空白、未保存、可写 part；无当前命令、选择、编辑、设计表、已有 body。
- 写入必须显式 document ID、非负整数 expected update stamp 和 writer lease；创建草图前及凸台前重查。
- 不接受两孔、四孔、切线、相交、包含、构造线、圆弧、偏移框、倒转、25 mm 或任意尺寸域。
- **不是 Cut、SimpleHole 或 Hole Wizard，也不是通用多轮廓 API。** 不注册双孔 plate-depth binding；不新增 `feature.set-depth` 三孔授权。

只读入口 `feature.three-hole-plate-inspect` 使用同一严格几何检查，仅接受明确 feature/document ID，更新戳可选。
允许 resolved read-only 重开，但不激活文档、不选轮廓、不使用 AccessSelections、不修复、不重建、不保存。
检查前后 update stamp、modified、configuration、editing 和 foreground identity 一致。

## 三种公开入口

先按现有文档创建 part、获取 ID/更新戳和 writer lease。下面的占位符必须替换为同会话真实上下文。

```text
swcli --session <SESSION> feature three-hole-plate --plane front --lower-left-mm '{"x":-20,"y":-15}' --upper-right-mm '{"x":20,"y":15}' --holes '[{"center_mm":{"x":-10,"y":-5},"radius_mm":3},{"center_mm":{"x":6,"y":-3},"radius_mm":2},{"center_mm":{"x":0,"y":8},"radius_mm":1}]' --depth-mm 10 --document <DOCUMENT> --if-update-stamp <STAMP> --lease <LEASE> --json
swcli --session <SESSION> feature three-hole-plate-inspect <FEATURE> --document <DOCUMENT> --if-update-stamp <CURRENT_STAMP> --json
```

Python SDK 对应 `Client.feature.three_hole_plate(...)` 与 `Client.feature.three_hole_plate_inspect(...)`，具名参数和上下文与 CLI 一致。
MCP tools/call 调用通用 `execute`，operation 分别为上述两个完整名称，parameters 中仅放操作参数，document_id / expected_update_stamp / lease_id 放上下文层。
MCP 不另开隐式 CAD 会话；当前显式附加机制不变。

成功写入返回精确 `sketch_id`、`feature_id`、dimensions、metrics、update_stamp、document，以及 segment_count=7、closed_contours=4、material_region_count=1、face_count=9、through_hole_count=3、end_face_inner_loops=3、topology_verified=true。
任何后验失败保持 `ok=false`；暴露可注册的部分句柄与 `modification_may_have_happened`，不自动重试、另造 boss 或回滚。注册/状态观察错误不能覆盖首个原生错误。

## 几何与证据边界

1. 检查每段的草图归属、原生身份、非构造类型与精确坐标；每轮廓闭合，段到环为双射；一个环含四条框边，其余各含一个整圆。
2. 读取完整 sketch region 数组与 loop 链。唯一材料 region 必须为一个矩形 outer loop 加三个圆 inner loop；最多容忍各孔盘各一次，不接受其他 region、循环链、共享边或跨草图对象。
3. 原生曲线先 GetCurve，再 GetCurveParams3；不把底层 circle 当完整 edge。按下文 Sense 文档保留原始参数，以区间中点实际求值为锚点，核对 LineParams 根点共线性，在单位方向上投影两个端点，校验原边参数跨度，反向圆弧在底层曲线上的区间为 [-UMax, -UMin]，正向边保持原区间。Evaluate2 和 GetLength3 使用同一区间，核对端点、整圆周长与 packed status。 无法独立对应端点即拒绝。
4. 端面各一个外环、三个内环；每个 rim 是单条完整圆 edge，精确邻接对应端面与孔壁。三柱面分别校核轴、半径、侧面积、内向 sense；边界必须含上下两条 rim，仅允许一条完整 10 mm seam 且两侧为同一孔壁。缺失、分裂、额外面、额外 body 均拒绝。
5. 物性只作交叉约束，绝不以孔数/体积单独证明四环或贯穿。独立理论值：
   - A = 1200 − 14π mm²；P = 140 + 12π mm；V = 12000 − 140π mm³；S = 3800 + 92π mm²。
   - 质心为 (66π/A, 49π/A, 5) mm。
6. GetSketchRegions 在新建/吸收草图上的返回、循环边界方向、圆柱 sense、seam 和 raw trim 参数仍需真实平台校准。当前实现以这些严格观测作为接受条件，不代表这些观测已在真实 K20 上出现。若返回不匹配，**应保留首错和原件给 Codex 复核，不放宽为计数兜底。**

官方 API 依据（文档说明不是原生验收）：
- [GetCurveParams3](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IEdge~GetCurveParams3.html)：应先读取底层 Curve。
- [Evaluate2](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ICurve~Evaluate2.html)：零阶返回坐标加 packed status，低 long=1 为成功。
- [GetLength3](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ICurve~GetLength3.html)：按给定参数区间读实际曲线长度。
- [Sketch region owner](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISketchRegion~Sketch.html)。
- [CurveParamData Sense](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ICurveParamData~Sense.html)。

## 本地检查与 Windows 专项

便携检查：

```text
PYTHONPATH=src:tests python -B -m unittest test_three_hole_plate test_three_hole_gate test_two_hole_plate test_plate_depths test_multi_loop_geometry
python -B scripts/dev/generate-sdk.py --check
python -B scripts/ci/verify-sdk-types.py
PYTHONPATH=src:tests python -B -m unittest discover -s tests
```

负控包含非法输入、三种入口同 wire、错误证明字段、圈/段归属混乱、未闭合、切线/包含、缺材料 region、循环 loop 链、部分圆弧、错误曲线 status、错误孔壁 sense、缺 rim/错误邻接、额外 body、部分创建、首错与句柄保留、前置零写入。均为 synthetic doubles / 协议测试，不是 CAD 验收。

`verify-three-hole-plate.py` 是**尚未执行**的 Windows 专项入口；不挂入工作流。由 Codex 在核对 SHA、安装该候选 wheel、确认独占环境后统一运行：

```text
python -I scripts/ci/verify-three-hole-plate.py --run-native --output <RUNNER_TEMP的新直接子目录> --product-sha <完整候选SHA> --wheel <对应wheel绝对路径>
```

- 检查 wheel SHA-256 与已安装 swcli 各产品文件；SHA 参数仅为调用者声明，Codex 仍需独立绑定提交与 wheel。
- writer 宿主分别通过 CLI / SDK / MCP 建三个样件；保留过期/非法/重复负控、三路请求/回执、一次性 4+3+1 原生调用 trace、native trace 与首错。
- writer 退出后再启动全新 reader 宿主；resolved read-only 重开，重新枚举精确 feature/sketch 句柄，三路重新核验，不使用旧句柄；检查状态与文件 SHA-256 不变。
- 固定宿主 harness 保存 daemon/CAD PID/进程身份、真实退出码、forced 标志、cleanup errors、native_after；任一强制退出或残留不能记为通过。
- 需保留 summary / writer / reader 三个同级目录及 SLDPRT、reports、stderr、raw transport 回执。报告不包含全部 COM 对象原始快照；若校准失败，Codex 应按首错补采原始 loop / region / interval 资料，不能用合成 fixture 替代。
- 原生门禁即使成功也只标记 candidate_gate_passed；独立复核、整合、清理由 Codex 负责。本轮不派发、不操作 VM/SSH/CAD、不合 main、不发布、不清理。

## 2026-12-15 区域去重

实测第一对草图区域 IsSame 返回 2。仅对同一次 GetSketchRegions 返回的存活对象，在此返回值下比较双方规范 IUnknown，要求双向布尔结果一致，拒绝重复或身份不可读。仍逐一核验草图归属、材料区和各圆盘的边界。该比较不可跨进程复用，其他对象的检查不变。
