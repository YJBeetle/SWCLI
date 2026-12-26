# 双圆柱装配的虚拟运动扫描

v0.5.0 提供只读操作 `assembly.scan-cylinders`。见[三种客户端的同件实测](scope-050.md#最终版本的跨客户端复核)。复用 [X24](pose-eccentric.md) 移动前、偏心移动后的装配和同一源零件，分别以 resolved、只读、未修改状态打开零件和装配，保持装配活动。两实例无配合，固定件和浮动件均引用同一半径 4 mm、高 10 mm 的圆柱。移动前的初始质心为 (0,0,0) 和 (0,0,30) mm。

## 装配预检

开发版可先用 `document list` 取得当前活动装配的文档 ID 和更新戳，再调用以下命令。示例中的变量由调用方填入。

```sh
swcli assembly scan-preflight --document "$doc_id" --if-update-stamp "$stamp" --json
```

SDK 对应 `client.assembly.scan_preflight(document_id=doc_id, expected_update_stamp=stamp)`。可在可写装配中查看 `assembly` 下的配置、修改和只读状态，以及独立的 `selection_count`、`needs_rebuild`。预检不切换文档、不清选区、不重建。前后比较选区数量，未验证所选对象的身份。

最多检查 64 个顶层实例。两次读取组件清单并核对源文档身份。对已解析且活动配置与引用配置一致的单实体无曲面体零件，用 `GetFaceCount` 读取 `source_face_count`。轻化或压缩、未加载、非零件、配置不符或实体范围不支持时返回对应状态，不补零。开发版对每个已解析、已加载的顶层零件实例独立调用 `GetBodies3`。即使配置不同或源件有多个实体，仍会报告实例实体数。单实体返回原始整数标志 `component_body_info`，标志为 0 或 1 时提供 `component_face_count`。见[源件与实例的读取条件](assembly-pairs.md#分开读取源件和实例的面数)。源件的 `status` 和组件的 `component_status` 分别判断是否超过 2048 面，缺少读数时不可按零处理。装配环境中的加工可能改变实际几何，配合、姿态及扫描所需的其他条件仍由扫描操作检查。

### 装配级切除对照

在 SOLIDWORKS 2025 SP5 中，用两个半径 4 mm、高 10 mm 的独立圆柱制样。两个源件均以只读方式打开。首轮在装配草图创建圆时未获得对象，未执行切除或保存。因文档仍打开，监督程序强制结束该轮自有 CAD，CAD 和任务均退出 1。第二轮在新副本上临时启用草图直接创建模式，建圆后恢复并核对原值。通过原生 COM 创建半径 1 mm 的装配贯穿切除，不传播到零件。公开 SDK 保存装配。制样使用 `7cc51dd4`，仅为私有观察。

| 对象 | 切除前后面数 | 切除前后体积（mm³） | 实例标志 |
| --- | --- | --- | --- |
| 固定实例 | 3 → 4 | 502.654825 → 471.238898 | 1 → 0 |
| 浮动实例 | 3 → 3 | 502.654825 → 502.654825 | 1 → 1 |
| 两个源件各自 | 3 → 3 | 502.654825 → 502.654825 | 不适用 |

独立进程在 `ad352192` 以公开 SDK 只读重开。固定件源体仍为 3 面，实例返回 `component_body_info=0` 和 `unsupported_bodies`，省略实例面数。4 面来自制样的原生测量。对照实例仍报告 3 面。快照扫描拒绝并指出 `anchor-1` 与标志 0，未给出交叠结果。标志 0 本身不能确定是哪一种加工。前后预检、文档清单和文件摘要一致。第二轮制样与读取均正常退出 0。读取归档 SHA-256 为 `c4ab560d67bc0fd2e344516ae6c1bdfd995b3bbf0a0a0a0bf81adc556268674e`。

同版复核[非活动配置样件](assembly-pairs.md#按实例引用配置扫描)，源件状态为 `configuration_mismatch`，仍能读出实例标志 1 和 3 面。显式绑定两件后，180° 交叠体积仍为 301.592895 mm³。

`e0b7bc90` 将预检加入 CLI、SDK、MCP 共用的回执校验。三组样件的 8 份原生预检回执已离线重放。三入口拒绝跨文档、过期更新戳、标志与计数矛盾的回执由模拟测试覆盖。使用同版本客户端和守护进程，旧版严格校验可能拒绝新增字段。

### 加工后实例的快照扫描

复用上述装配切除样件，在独立只读进程中经原生 API 反复读取固定实例。实体与各对应面的双向身份都为 1，不同面之间为 0。局部临时副本和按实例变换放置的副本均有 4 面、体积 471.238898 mm³，质心 Z 从 5 mm 移到 15 mm。未切除的源件有 3 面，体积 502.654825 mm³。

在另一进程使用开发提交 `26a8d264` 的公开 SDK，省略实体标志及误填 `[1,0]` 均拒绝，无样本。显式传 `[0,1]` 后，浮动件绕通过 (15,0,0) mm 的 Z 向轴旋转 0°、180°、360°，观测交叠为 0、471.238898、0 mm³。中间姿态符合环形截面积乘以高度，即 π × (4² − 1²) × 10 mm³。若误用源件会多计 31.415927 mm³。预检、文档清单与三份文件摘要前后一致，归档 SHA-256 为 `f1cf9814869158c2004700c30ad358cde690eede5742f33e90c796f5f0e15e94`。

独立重开后保持 180°，用 `moving_translation_schedule_mm` 将移动副本分别沿 Z 平移 12、5、2、−4、−11 mm，轴向重叠长度为 0、5、8、6、0 mm。实测 0、235.619449、376.991118、282.743339、0 mm³，符合 15π mm² 乘以重叠长度。归档 SHA-256 为 `0e08f0ec7ea418e6b1b7fc92683273da4cfa8984654b32d34868588addf76693`。三轮 CAD 和任务均正常退出 0。该组覆盖固定件加工、移动件未加工。

#### 移动件加工与双件加工

开发提交 `ca6cf412` 在采样前和采样结束后双向核对两个组件的实体身份。如果两个组件返回同一实体，拒绝返回扫描结果。首次读取和复核时的重复实体均由模拟测试覆盖，实机未观察到此异常。

在 SOLIDWORKS 2025 SP5 中分别新建两份合成装配，源件均为半径 4 mm、高 10 mm 的实心圆柱。第一份仅对移动件切半径 1 mm 的贯穿孔。第二份在同一次装配切除中对固定件和移动件分别切半径 1 和 1.5 mm 的贯穿孔。制样使用私有原生调用，扫描使用公开 SDK 在新进程只读重开。两份源件仍各有 3 面，加工后的实例各有 4 面。

沿用上面的 180° 旋转，再按表中位移移动临时副本。表中体积单位为 mm³，位移单位为 mm，Y 位移始终为零。

| X | Z | 仅移动件加工 `[1,0]` | 双件加工 `[0,0]` |
|---:|---:|---:|---:|
| 9 | 0 | 0 | 0 |
| 6 | 0 | 72.529881 | 72.529881 |
| 3.5 | 0 | 207.187623 | 159.740716 |
| 1 | 0 | 391.447722 | 344.063082 |
| 0 | 0 | 471.238898 | 431.968990 |
| 2 | 2 | 250.337240 | 197.768155 |

独立核算时，令 A(a,b) 为圆心距等于 X 位移的两圆盘交面积，f 和 m 分别为固定件与移动件孔半径，无孔取零。截面积为 A(4,4) − A(4,m) − A(f,4) + A(f,m)，乘以 10 − |Z| 得交叠体积。12 个读数与核算值的绝对差均小于 0.00001 mm³。该阈值只用于这两份样件。两组首次交叠索引均为 1，峰值索引均为 4，只反映离散采样。

两轮制样及两轮读取均正常退出 0。读取前后预检、文档清单及文件摘要一致。SDK 读取归档 SHA-256 依次为 `385914fb67550f1653298e00090b442b8e3458e01cf2d2b7189c738c3f4cd232`、`42acb12e518176d912519a3c4f4d680221de76ecd47ceee12d54cd3424588e53`。

另用真实 CLI 子进程和 MCP stdio 服务在同一只读会话复核双加工组，六个姿态的结果与 SDK 一致。将装配更新戳从实测 147 改传 148，两端均返回 `DocumentUpdateConflict`，未返回样本。CLI 成功和拒绝分别退出 0、1，MCP 进程及验证任务正常退出 0。文件摘要不变，归档 SHA-256 为 `e5e6014d58df9eec21b109d4431aa4ba13f8219173355dccffe1a57c9dc3278a`。

### 三组件实测

`3045918c` 的公开 SDK 在 SOLIDWORKS 2025 SP5 上打开两个只读零件副本和一个可写装配副本。默认配置，更新戳 146，未修改，选区数和待重建值均为 0。`anchor-1` 为 62 面，`driver-1` 和 `driver-2` 分别为 42 面。读取前后文档清单一致，关闭后三份副本与源文件摘要一致。任务退出 0，证据包 SHA-256 为 `6d7dec6d715597da606e606eff58405431db811c55f149f6d5452f7097f4f73a`。

`cf9857bf` 用独立 SDK 进程复核相同的合成件。源件与装配实例的面数分别为 62/62、42/42、42/42，两个同源实例各自读取。文档清单和三个文件摘要不变，CAD、工作进程和任务自然退出 0。证据包 SHA-256 为 `74dcbdbb3f30c10475a900b3bf2ab6ac38acfb9e919605693753bf9b96d3140c`。

非空选区、待重建、源件与实例面数不同及超限场景由模拟测试覆盖。CLI 和 MCP 验证了请求转发。本次没有执行干涉扫描。

## 公开入口

先以同一会话打开源零件，再打开装配。使用本次打开得到的两个文档 ID 和当前更新戳替换下例中的值。仅接受活动装配，不自动切换文档。省略组件参数时仍要求移动前的姿态，固定件为 `cylinder-1`，浮动件为 `cylinder-2`。两文档均须只读且无修改，不传租约。

```sh
swcli assembly scan-cylinders --document d-abc123 --if-update-stamp 144 --part-document d-def456 --part-update-stamp 132 --angles-deg '[126,127,165,198,199]' --transition-divisions 10 --json
```

```python
report = client.assembly.scan_cylinders(
    document_id=assembly_id, expected_update_stamp=assembly_stamp,
    part_document_id=part_id, part_update_stamp=part_stamp,
    angles_deg=[126., 127., 165., 198., 199.], transition_divisions=10,
).require_result()
if report["peak_index"] is not None:
    print(report["samples"][report["peak_index"]])
```

MCP 使用 `execute`，操作名为 `assembly.scan-cylinders`。`document_id` 和 `expected_update_stamp` 放在请求上下文，其余 SDK 参数放在 `parameters`。未指定组件、轴或相位时，结果中的 `profile` 为 `x24-virtual-x-pivot-0-2-17-mm`。失败时不返回部分采样或交叠结论。

## 按组件名使用实际姿态

在 CLI 同时提供 `--fixed-component` 和 `--moving-component`，SDK 和 MCP 分别使用 `fixed_component`、`moving_component`。按顶层实例的完整名称精确匹配，顺序由固定和浮动角色决定。不得使用零件文件名代替组件名。默认两个组件须来自同一份已打开的 X24 圆柱零件及同一配置。双源用法见下文。两个组件均须已解析，装配仅包含这一对无配合的顶层实例。不接受镜像或缩放。

```sh
swcli assembly scan-cylinders --document d-abc123 --if-update-stamp 145 --part-document d-def456 --part-update-stamp 142 --fixed-component cylinder-1 --moving-component cylinder-2 --angles-deg '[-90,90]' --rotation-axis '[1,0,0]' --pivot-mm '[0,17,23]' --measure-gap --json
```

命名模式返回 `profile=x24-named-cylinder-pair`，`placements` 按固定件、浮动件列出名称、配置、原始组件持久引用的 SHA-256 和实际 `Transform2` 数组。前九项是局部基向量在装配中的方向，第 10 至 12 项平移以米为单位。扫描轴心和最近点仍以毫米表示。先按原始姿态放置副本，再绕装配坐标轴旋转浮动件。校验间隙时逆向撤销虚拟旋转，再分别将最近点转换到两个零件局部坐标系。摘要只用于记录，实际身份通过原生引用解析核对。

## 自定义轴和初相位

`--rotation-axis` 和 `--pivot-mm` 必须成对提供，分别是装配坐标系中的单位方向向量和轴上一点（每个分量 ±1000 mm 以内）。默认绕经过 (0,2,17) mm 的正 X 轴旋转。可单独设置 `--phase-deg`（±360°，默认 0）。SDK 与 MCP 对应 `rotation_axis`、`pivot_mm`、`phase_deg`。未指定组件而提供其中任一选项时，返回 `x24-virtual-assembly-axis` 和三项实际参数。每个副本相对原姿态按右手规则旋转“采样角度 + 初相位”。采样表、进入和退出区间始终使用未加相位的输入角度。

例如在上例中改用 `--angles-deg '[111,112,150,165,183,184]' --rotation-axis '[0,1,0]' --pivot-mm '[-2,0,17]' --phase-deg 15`。这相当于将基准轴和轴心绕装配 Z 轴转 90°，再把扫描角度整体提前 15°。

## 双轴虚拟联动

按名称选择两组件后，可让装配中固定件的临时副本作为从动件，浮动件副本作为主动件。原装配的固定状态、姿态和配合不变。两个轴和轴心均在装配坐标系中给出。需要同时传入 `follower_axis`、`follower_pivot_mm` 和有符号 `follower_ratio`，比例绝对值为 0.001 至 100。可独立设置 `follower_phase_deg`（默认 0，范围 ±360°）。

对每个输入角 θ，包括自动补点，主动角为 θ + `phase_deg`，从动角为 θ × `follower_ratio` + `follower_phase_deg`。两侧相位独立。返回的 `follower_angles_deg` 与 `samples` 逐项对齐，不折算到单圈。未传从动参数时固定件副本保持原姿态。

```sh
swcli assembly scan-cylinders --document d-abc123 --if-update-stamp 144 --part-document d-def456 --part-update-stamp 142 --fixed-component cylinder-1 --moving-component cylinder-2 --angles-deg '[0,270,540,1080]' --rotation-axis '[1,0,0]' --pivot-mm '[0,2,17]' --follower-axis '[0,1,0]' --follower-pivot-mm '[6,0,17]' --follower-ratio -0.6666666666666666 --transition-divisions 2 --measure-gap --json
```

## 可选的逐点实体间隙

CLI 加 `--measure-gap`，SDK 传 `measure_gap=True`，MCP 在参数中传 `"measure_gap": true`。示例如下。

```sh
swcli assembly scan-cylinders --document d-abc123 --if-update-stamp 144 --part-document d-def456 --part-update-stamp 142 --angles-deg '[0,45,180]' --rotation-axis '[0,1,0]' --pivot-mm '[-6,0,15]' --measure-gap --json
```

`gaps` 与 `samples` 逐项对齐，包含补点。`min_gap_index` 指向按扫描顺序首次达到最小间隙的样本。未请求时不调用距离接口，也不返回这两个字段。

- 有交叠体积时，两个实体集合的间隙为 0，`points_mm` 为空。穿透深度和周向侧隙不能由这个 0 推算。
- 未检出交叠时，调用装配文档的 `ClosestDistance` 测量两个临时实体，返回 `gap_mm` 与两个最近点。点坐标以装配原点为基准，单位 mm，固定件在前。验证点间距离、有限圆柱表面归属及正间隙时两侧支撑平面，校验容差为 0.000001 mm。缺少点或测量不一致时整次失败。
- 加密仍以交叠状态变化为依据。即使所有采样间隙均为正，也不能据此认定全程无碰撞。

## 宿主计算

在拥有文档的工作线程调用 `windows_assembly_motion.scan_cylinders(app, document, part, angles_deg, stamp=..., part_stamp=...)`，传入打开时的两个更新戳。按请求顺序给出 1 至 361 个严格递增或递减的角度，范围 ±3600°。每个角度重新复制两个实体，用各自的组件矩阵放置，再绕指定轴旋转浮动件副本。只向临时实体应用变换。用原生 CheckInterferenceBetweenTwoBodies 返回的交集实体体积求和。

输出每个角度的交叠体积（mm³）及交集块数。首次检出和最大交叠的索引从 0 开始，按输入顺序取首次，无交叠时均为空。任一点异常立即停止，最终复核活动文档、配置、更新戳、组件矩阵和原始持久引用、源实体和面身份、体积与质心。验证驱动另核关闭前无修改、关闭后文件摘要不变。

## 交叠区间与局部加密

可传入整数参数 `transition_divisions`（1 至 32，默认 1）。先完成基础扫描，再将相邻两点中只有一处检出交集的区间等分一次。重复使用已测端点，最多新增 128 个角度。加测前若超过预算或无法用浮点数区分各角度，整次请求报错。基础测量或加测任一点失败均不输出部分结论。

`samples` 按请求方向排列，`added_sample_count` 为加测点数。每个 `hit_runs` 项描述一组连续检出交叠的采样点。首末和峰值索引均指向合并后的数组，峰值相同时取最先遇到的点。`entry_deg` 给出从零到正的相邻两点，`exit_deg` 给出从正到零的两点，降序扫描时角度也按降序排列。扫描起点或终点已处于交叠中时，对应边界返回空值。不会跨越首尾拼接，不会对两个零体积点之间的漏检作保证。

## SOLIDWORKS 2025 SP5 实测

| 扫描 | 首个正体积采样 | 最大交叠采样 | 正体积点数 |
| --- | --- | --- | --- |
| 0° 至 360°，步长 15° | 135° | 165°，287.135797 mm³ | 5 / 25 |
| 360° 至 0°，步长 −1° | 198° | 165°，287.135797 mm³ | 72 / 361 |

两个独立进程的 25 个共有采样点逐项相等。整数角度在 127° 至 198° 均有交叠。180° 时浮动件质心为 (0,4,4) mm，两圆柱轴线相距 4 mm，轴向交集高 6 mm。圆相交面积乘高度得到 `6 × (32 × acos(0.5) − 2 × √48)`，理论 117.92349106644068 mm³，实测 117.92349106644063 mm³。

第三个独立进程以 0.1° 步长复核 126° 至 127°、198° 至 199° 两段，共 22 点。126.9° 未检出，127° 检出 0.000304506 mm³，198.9° 仍检出 0.0000064933 mm³，199° 未检出。三轮 CAD 与任务退出码均为 0。

仅覆盖离散虚拟运动。零体积不能区分相切和分离，采样峰值和过渡区间不能代替连续极值及精确接触角。未验证真实配合驱动、传动件或连续运动的最小间隙。

## 三轮记录的离线回放

三轮 408 条观测中，重复角度的交集块数和体积全部相同，去重后得到 379 点。用这些读数回放 0° 至 360° 的整数角扫描，设 `transition_divisions=10`，只在 126° 至 127°、198° 至 199° 内各新增 9 点。正向结果为一组 81 个正体积点，进入区间 [126.9, 127]°、退出区间 [198.9, 199]°。反向进入区间 [199, 198.9]°、退出区间 [127, 126.9]°。两次回放的采样峰值均在 165°。此处验证了选点和汇总算法。

## 单次宿主调用复核

在新的 SOLIDWORKS 进程内只给出 [126, 127, 165, 198, 199]°，设置 `transition_divisions=10`。宿主追加 18 点，23 个采样体积逐项与前三轮原始读数相等，进入和退出区间与正向回放一致。原组件姿态及文件摘要不变，关闭后打开文档数为零，CAD 和任务退出码均为 0。

**漏检对照**。回放 126° 和 199° 两个点时均未检出交叠，自动加密不会触发。加入 165° 后检出 287.135797 mm³。另有合成窄区间测试。调用方仍需根据几何和角速度设置基础采样密度。

## 公开操作验证范围

SOLIDWORKS 2025 SP5 新进程通过 CLI 参数解析器和驻留工作线程的操作分派入口验证。故意传入比实际值大 1 的零件更新戳，操作拒绝且没有采样。使用当前戳后，5 个基础点及 18 个补点通过，装配戳保持 144，文件摘要未变，关闭后文档数为 0，CAD 和任务均退出 0。此轮在进程内调用，未经过独立 CLI 子进程或网络传输。另用本地回环 TCP 服务回放原生成功回执。CLI 子进程、SDK 和 MCP stdio 分别发送一次相同的扫描参数与双文档上下文，读回完整结果逐项一致。回放不代表三入口分别连接真实 CAD 做过端到端验证。

## 轴与相位对照

Windows 的 CLI 解析和宿主操作分派实测上述 Y 轴示例。6 个基础点加 18 个补点，对应原始 X 轴读数的最大体积差为 9.47 × 10⁻⁸ mm³。进入区间 [111.9, 112]°，退出区间 [183.9, 184]°。150° 输入对应 165° 实际旋转，交叠体积为 287.135797 mm³。文件摘要不变，CAD 与任务退出 0。该对照只验证同一对圆柱的虚拟旋转。

## 间隙实测

在 Windows 宿主用上述 Y 轴、轴心 (−6,0,15) mm 示例，0°、45°、180° 分别返回 20、10.823922 和 4 mm。起点为端面间距 30 − 10 = 20 mm，终点为平行轴距 12 mm 减去两倍半径，最小值索引为 2。另一组轴心 (−2,0,17) mm、相位 15°、输入 [150,184]°、两等分，在 150° 和补点 167° 均有交叠，184° 的间隙为 0.015780702 mm，最小值索引为 0。两次操作在同一只读会话完成，文件摘要不变，CAD 和任务退出 0。 另用第二组原生回执进行本地 TCP 回放，CLI 子进程、SDK 和 MCP stdio 均完整读回间隙和最近点。

## 已有姿态实测

在偏心移动并保存的装配上，交换固定与浮动角色、指定不存在的组件、遗漏组件参数三项均被拒绝，未返回采样。按名称指定后，浮动件的初始质心为 (1,12,23) mm，局部 Z 轴指向装配负 Y 方向。执行上述 ±90° 扫描，两轴平行后的径向净距为 √290 − 8 mm，轴向净距分别为 18 和 8 mm。两者按勾股定理计算的距离与实测 20.137771 和 12.063574 mm 一致。

另一次进程打开移动前的装配，命名和默认模式的三个角度、体积、间隙及最近点逐项相等。两次 CAD 和任务均退出 0，文件摘要不变。CLI、SDK、MCP stdio 已本地回放偏心移动件的原生回执。中文自定义名称及枚举顺序颠倒有模拟测试，原生两轮均使用原有组件名。

## 相交轴 20/30 比例对照

在原始装配上按上述命令参数运行 Windows 宿主分派。两条轴相交于 (6,2,17) mm。按 −2/3 比例驱动两个临时圆柱，采样 405° 和 810° 是自动补点。

| 输入角 (°) | 从动角 (°) | 交叠体积 (mm³) | 实体间隙 (mm) |
| ---: | ---: | ---: | ---: |
| 0 | 0 | 0 | 20 |
| 270 | −180 | 0 | 11.955035 |
| 405 | −270 | 0 | 2.179539 |
| 540 | −360 | 117.923491 | 0 |
| 810 | −540 | 0 | 13.025583 |
| 1080 | −720 | 0 | 20 |

540° 时从动副本回到初始姿态，主动副本等效于单轴的 180°，体积与圆相交公式一致。1080° 时两者分别转完三圈和反向两圈，间隙回到 20 mm。源文件摘要不变，CAD 和任务退出 0。CLI、SDK 和 MCP stdio 已通过本地回执回放。这里只验证传动比和临时实体计算，尚未使用实际齿面或配合求解，六个采样点也不能证明全程极值。


## 两个独立的源文件

先以同一会话只读打开两个零件，最后只读打开装配并保持活动。三个文档须已解析、无修改。沿用上述扫描参数，将 `--part-document` 和 `--part-update-stamp` 绑定固定组件，另传下列四项。示例中的 ID 和戳需替换为打开文档时返回的值。

```text
--fixed-component anchor-1 --moving-component driver-1
--moving-part-document d-abc123 --moving-part-update-stamp 142
```

SDK 与 MCP 使用 `moving_part_document_id` 和 `moving_part_update_stamp`。每个组件分别匹配源文件路径、原生文档身份、当前配置和更新戳。两件各自创建临时副本，扫描后再次核对源实体、组件引用及姿态。省略第二来源仍执行同源检查。

在 Windows SOLIDWORKS 2025 SP5 上分别建模并保存两个半径 4 mm、高 10 mm 的圆柱，使用独立进程重开两个零件与装配。按上表的相交轴和 −2/3 比例复测六点。540° 交叠 117.923491 mm³，起点与 1080° 间隙均为 20 mm。过期的浮动件戳、交换来源、缺少第二来源均被拒绝，未返回采样结果。三个文件的 SHA-256 保持不变，制样和扫描任务及 CAD 均退出 0。

原生验证覆盖 CLI 参数解析和宿主操作分派。CLI 子进程、SDK、MCP stdio 另用真实回执做本地传输回放。不同配置名仅有模拟测试。此例未验证异形零件、齿面或配合求解。

## 偏心双实体

开发版 `assembly.scan-solids` 在内存中旋转两个实体的临时副本。带配合或干净可写文档可显式启用[当前姿态快照](assembly-pairs.md#当前姿态快照)。常规模式下以同一会话依次打开固定件、浮动件、装配，三个文档均须只读、已解析且无修改，装配保持活动。默认接受两个无配合顶层组件，分别来自两个不同的外部零件。也可在 2 至 64 个顶层实例中[指定两件扫描](assembly-pairs.md#指定两件扫描)。三组件装配要额外核验第三件时须用 `peer_component` 指明未参与计算的另一个浮动实例，详见[双侧对照](assembly-pairs.md)。通常每件一个正常实体、无曲面体，源体和组件体各最多 2048 面。快照可[按实例实体标志扫描](assembly-pairs.md#按实例实体标志扫描)。默认要求组件引用配置与各自零件的当前配置一致。快照可显式[按实例引用配置扫描](assembly-pairs.md#按实例引用配置扫描)。

用实际的文档 ID、更新戳和实例名替换示例值。旋转轴和轴心为装配坐标，轴心单位为毫米。

```sh
swcli assembly scan-solids --document d-abc123 --if-update-stamp 144 \
  --part-document d-abc124 --part-update-stamp 142 \
  --moving-part-document d-abc125 --moving-part-update-stamp 142 \
  --fixed-component anchor-1 --moving-component driver-1 \
  --rotation-axis '[0,0,1]' --pivot-mm '[6.5,0,0]' --angles-deg '[0,90,180,270,360]' \
  --follower-axis '[0,0,1]' --follower-pivot-mm '[0,0,0]' --follower-ratio -1 --json
```

SDK 调用 `client.assembly.scan_solids`。MCP 用 `execute` 指定 `assembly.scan-solids`。主动角为输入角加 `phase_deg`，从动角为输入角乘 `follower_ratio` 再加 `follower_phase_deg`。省略从动参数时固定件副本保持原姿态。返回的 `source_volumes_mm3` 按固定件、浮动件排序，每个采样点的交叠体积不得超过较小实体体积（允许浮点舍入）。不支持 `measure_gap`，也不驱动真实配合。

在 SOLIDWORKS 2025 SP5 上分别创建 10×6×8 和 6×4×6 mm 长方体，装配质心位于 (0,0,0) 和 (9.5,0,0) mm。独立进程只读打开，源体积为 480 和 144 mm³。四组结果如下。

| 主动初相位 | 输入角度（度） | 交叠体积（mm³） |
| --- | --- | --- |
| 0° | 0、90、180、270、360 | 0、0、108、0、0 |
| 180° | 0、180、360 | 108、0、108 |
| 0° | 360、270、180、90、0 | 0、0、108、0、0 |
| 0° | 0、360 | 0、0 |

零初相位时输入 180°，浮动件中心移至 x=3.5 mm，交集尺寸 4.5×4×6 mm，与实测一致。仅测两个端点会漏掉中途干涉。仅使用 transition_divisions 时只细分已见的状态转变，无法排除这种漏检。文件摘要不变，制样和扫描两轮 CAD 与任务均退出 0。Windows 实测覆盖 CLI 参数解析及宿主操作分派，CLI 子进程、SDK、MCP stdio 使用原始回执在本地回放。未验证真实齿面。


### 大件输入核验

开发版 `036da458` 将 `assembly.scan-solids` 的输入上限改为每个源体和组件体各 2048 面。先用 `assembly.scan-preflight` 检查两项计数。超过上限会在读取超限实体的面数组前拒绝。可选的干涉面明细仍限每侧每姿态 128 项，整次请求 4096 项。实体引用和圆柱扫描的范围不变。

从 `0c359eba` 起，参与 `scan-solids` 计算的两件按各自源体与实例体的面数独立选择核验方式。16 面以内保留逐对核验，加工体仍须验证面链。17 面起要求 `GetFaces` 与从 `GetFirstFace` 开始的 `GetNextFace` 链逐项双向匹配，且恰好在报告数量处结束。稳定的后继链遇到重复面就会成环，无法按时结束。非活动配置只核对组件体。活动配置在扫描前后均检查源体和组件体的面归属及两种枚举，另对源体及每个源面双向复核身份。若枚举次序不同，即使面数相同也会拒绝。该核验不建立源面与干涉面之间的持久映射。

17 至 128 面的输入现在也可能因枚举顺序不符被拒绝。装配引用快照等其他入口沿用原检查规则。

模拟覆盖 16、17、64、65、128、129、435、463、745、762、1001、1055 和 2048 面以及 2049 面提前拒绝。两个各有 n 面的大件在双轮核验中共执行 20n 次面间身份比较，另有归属检查。此计数不含可选的逐姿态最近点测量。

在 Windows x64 SOLIDWORKS 2025 SP5 上复用[台阶零件](entity-counts.md#大零件独立重开)。独立进程通过公开 SDK 只读打开两个零件及装配，沿装配 Z 轴旋转浮动副本，分别采样 0°、180°、360°。固定件 1055 面，体积 241826.348303 mm³。6 面方块初始中心在 X=80 mm，轴经过 (40,0,0) mm。交叠体积依次为 0、144、0 mm³，单次扫描耗时 16.83 秒。两个端点均无交叠，单看端点会漏掉中间姿态。

第二组将方块换成 435 面台阶件，初始中心 (140,0,−12) mm，轴经过 (70,0,0) mm。实测交叠体积为 0、47746.215283、0 mm³，中间姿态等于移动件体积，与按各层正 61 边形面积乘厚度求和的预期一致。扫描耗时 23.60 秒。两组耗时均为单次 SDK 调用，未含打开和预检。前后预检的源体及组件面数、选区、文档状态和更新戳一致，原件与测试文件 SHA-256 均未改变。四个制样及读取任务均正常退出，未强制结束进程。

两次读取使用同一构建 `92d6ded4771eeb8413181938e0c462a3dcf7b91219f0c802e341855429e776f6`，原始读取归档 SHA-256 分别为 `ffe17c57ce8716de3a9350b53a7dd930b033e746992a144c1beb1c7d87756bbf` 和 `d312f1b483a53e6833f44de36a95de45772c726e80080e693eb22ea546675471`。实测范围限上述双件、无配合、公开 SDK 离散扫描。这两轮未测 CLI/MCP 大件扫描。后续上限实测见[2048 面上限与超限拒绝](#2048-面上限与超限拒绝)。

### 扫描核验开销

在同一 Windows x64 工作区的 SOLIDWORKS 2025 SP5 中，用公开 SDK 只读打开合成件，按请求计时，不计启动、打开和预检。每种组合各跑一次。私有计时版本在工作进程中记录函数时间和相关模块的 `IsSame` 调用，包含面归属等身份检查。该数值不代表全部 COM 调用。各阶段嵌套，不能把子项再加到总时间中。

62 面与 42 面的两个相交轴旋转件按 0°、9°、18° 扫描，启用距离观察。轴向偏移 1.79 mm。两次计时都复核姿态、体积、交叠分块及中间姿态的正距离见证。

| 私有计时基线 | 前后两轮组件读取与核验 | 末态面身份复核 | 扫描内部 IsSame 次数 | SDK 总时间 |
|---|---:|---:|---:|---:|
| `ca6cf412` | 3.381 s | 1.502 s | 11805 | 6.080 s |
| `0c359eba` | 1.668 s | 0.047 s | 1527 | 2.771 s |

对照归档 SHA-256 依次为 `61c9d9c9237aa9db6977c4e19f836f5f0ef7696cba05618e857f4e800249bad4`、`84ce9f60d351e34a4916ef5d4b190d3d0208bf161723d9f01cccacd83d4983dd`。两个各 128 面的普通扫描在模拟测试中，单计面与面的比较从 65280 次降至 2560 次。不同件型、宿主负载及距离查询均会影响时间。

1055 面和 435 面的台阶件之前已走线性核验。用 `ca6cf412` 私有计时，三姿态 SDK 共 21.143 s，其中两轮组件读取与核验 19.311 s、末态面身份复核 0.519 s、三次求交及结果读取合计 0.154 s。扫描内部记录 20931 次 `IsSame`。两个零件各取首页 64 面，无论返回所有平面还是筛选圆锥面零命中，页内读取都记录 258 次 `IsSame`。筛选仍要遍历这 64 个候选面。归档 SHA-256 为 `10158e019d0f29869914e9aa6cc14a28bb0f2fecaa3fbc1f8bf24c8b4064ceec`。

另用未插入计时代码的 `0c359eba` 候选包实测。监督进程约每 0.1 秒读取一次工作集。表中内存值是扫描期间各进程的最大采样值，含进程基线，未必捕获瞬时峰值。

| 两件面数 | SDK 扫描 | SOLIDWORKS 工作集 | 工作进程工作集 |
|---|---:|---:|---:|
| 62 / 42 | 2.684 s | 383.92 MiB | 60.94 MiB |
| 1055 / 435 | 24.002 s | 422.36 MiB | 66.88 MiB |

1055 面件的计数、64 面首页和同页圆锥筛选分别为 0.310、1.325、0.596 s，435 面件分别为 0.048、0.773、0.619 s。均为打开后的首次按序读取，不用于推断不同面数下的稳定倍率。两组扫描前后预检和文件摘要一致，任务正常退出 0。归档 SHA-256 依次为 `fcc345ca1e1e41ac32745f6b75b9563c4c235ad076984da9f2ac171539e5d4ef`、`f20012430910a354513140affe78f98d7bbddfc14fc3391ed9f89f017419bc95`。

### 大面扫描的原生对象读取

从 `43202690` 起，参与求交且超过 16 面的源体和组件体通过 `IBody2` 的 `GetFaces`、`GetFirstFace` 直接取原生分派对象，避免为每个面重复构造动态包装。对返回面逐个核对 `GetBody` 和 `GetNextFace` 对应的方法编号，再按 SOLIDWORKS 2025 类型库签名调用。编号不匹配或调用异常即停止。仍检查面数、归属、完整链、双向身份和末态。未跨请求缓存对象，未改变 2048 面上限或干涉面明细数量限制。

同一 1055/435 面装配按 0°、180°、360° 重测。以下三轮均有私有计时代码。单项为累计调用时间，方法编号解析、接口查询等额外时间只计入总耗时。每轮均有 8 次 `GetFaces`、5960 次 `GetBody`、5960 次 `GetNextFace` 和 20931 次受计数的 `IsSame`。

| 读取方式 | GetFaces | GetBody | GetNextFace | SDK 总时间 |
|---|---:|---:|---:|---:|
| 原动态包装 | 4.076 s | 6.610 s | 6.359 s | 23.750 s |
| 每面重新查询接口 | 0.126 s | 3.350 s | 1.439 s | 22.509 s |
| 按返回面核对方法编号 | 0.127 s | 1.324 s | 1.327 s | 12.011 s |

三次计时归档 SHA-256 依次为 `e40601bc51ea3f13403b4fe39e02f0eaa9b8ce1a6a45303386ff19fe122601d8`、`d789f6a35258dcfb14e6d991af513d35941f21925bb11e8e81d209eec5ac5243`、`7e6d9c33b6c876f55733ede6ee769f2e422ac79a7553ecfd1d27fa55ed8fb497`。

未插入计时代码的候选构建 SHA-256 为 `60f6037c83297ed99c384af9b3b93984a736c64f6561f2f0e78f0e78243e7170`。公开 SDK 只读扫描大件用时 10.753 s，交叠为 0、47746.215283、0 mm³。62/42 面件启用距离查询用时 1.906 s，重叠分块数为 1、0、1，中间姿态距离见证为 0.125428 mm。两个独立任务均正常退出 0，前后预检和文件摘要一致。归档 SHA-256 依次为 `78b5ad034f318a7f5f2d73b56b4ad88877092ca1c0225851925d8170c7d1e0b0`、`1f08a7f0036811b1cb0a9a6ce08c37ef3a1fcf9f86972880ae05c0bbf84dc1a4`。各耗时为单次实测，不能推算所有装配的提速比例。

### 面数边界实测

用公开 SDK 从空白零件创建六个同轴正多边形台阶体，保存为三份独立装配。开发提交 `470db4fc` 在另一进程只读重开。每组固定件中心位于原点附近，移动件初始中心在 X=140 mm 附近。绕通过 (70,0,0) mm 的 Z 向轴旋转移动副本。0° 和 360° 时均无交叠，180° 时移动件完全进入固定件，分块数为 1。独立按每层正多边形面积乘层厚求和，与移动件体积及中间姿态交叠体积的差均小于 0.00001 mm³。

| 固定件面数 | 移动件面数 | 180° 交叠 mm³ | 三姿态 SDK 用时 |
|---:|---:|---:|---:|
| 64 | 65 | 15054.658405 | 1.612 s |
| 128 | 129 | 27935.800503 | 2.426 s |
| 463 | 762 | 74463.901007 | 9.336 s |

每件的源体及装配实例面数一致。预检、更新戳、文档清单和九份输入文件摘要未变。制样与重开均正常退出 0，归档 SHA-256 分别为 `ea407a85437c2b4370c53841a22d784c82a40cabda9c4a08e25f0db262e77616`、`aa4837532cb7fefd0fadc0afc310227499a4f83e3618bbd26aa633189ac21553`。这些样件只覆盖平面构成的双组件装配和三个离散姿态，不能推断复杂曲面或连续无干涉。

### 2048 面上限与超限拒绝

开发版 `470db4fc` 在 Windows x64 SOLIDWORKS 2025 SP5 上用公开 SDK 创建两组装配。固定件为 32 层同轴正多边形台阶体，每层厚 3 mm，外接半径从 96 mm 逐层减 2 mm。前 31 层均为 63 边，末层分别为 62 和 63 边。移动件为半径 4 mm、高 10 mm 的圆柱，中心位于 (180,0,0) mm。保存后另启进程只读重开，绕经过 (90,0,0) mm 的 Z 向轴采样。

| 源体与组件体实测面数 | 两项预检状态 | `assembly.scan-solids` 结果 |
|---:|---|---|
| 2048 | `within_limit` | 0°、180°、360° 交叠为 0、502.654825、0 mm³，单次请求 15.703 s |
| 2049 | `over_limit` | `AssemblyTargetObservationError`，`source face count exceeds limit (actual=2049, limit=2048)`，无姿态和采样结果 |

2048 面组中间姿态单块交叠与圆柱体积 160π mm³ 一致。两组扫描前后的预检、文档清单、更新戳和文件摘要一致。制样与独立重开均正常退出 0，归档 SHA-256 分别为 `6ffade25163e0099fa713ebceed826152593167aae1f0c9ccf6ac5977c358537`、`1eaab6e4c47b99532b0c84926ffa530e4c18e6ef480757bc5ee7702d58f87b0d`。本组只有固定件达到上限，下两组分别检查双件上限和实例单独超限。

### 两个 2048 面实例

用上轮 2048 面台阶件的两个独立文件副本制样。两份零件内容相同，文档 ID 不同，插入中心沿 X 相距 240 mm，沿 Z 错开 93.5 mm。另启进程通过公开 SDK 只读重开，两份源体和两个装配实例均为 2048 面。绕经过 (120,0,0) mm 的 Z 向轴旋转移动件临时副本，0°、180°、360° 交叠为 0、9063.669967、0 mm³。180° 时仅末层与首层相交，重叠厚度 2.5 mm。以外接半径 34 mm 的正 62 边形面积乘厚度，独立计算与实测相差小于 0.00001 mm³。

`470db4fc` 构建单次三姿态请求耗时 34.402 s，前后预检、文档清单及文件摘要不变。制样和扫描均退出 0，归档 SHA-256 分别为 `cd9ad2d31647c4d3a4b10c1e9a3408855acb94053d1a91837c6b9cbc697ed5c7`、`6ebc427ce0f7dace36e33f3500bae7cfb5698fafe61030660fe8558d8a1e15e0`。

### 仅装配实例超限

在原 2048 面与 3 面圆柱装配的独立副本中，通过私有原生 COM 创建半径 1 mm 的双向贯穿切除，不传播到零件。以公开 SDK 另存装配。保存后原生枚举和计数一致，固定源件保持 2048 面，装配实例从 2048 增至 2049 面，体积减少 96π mm³，圆柱仍为 3 面。制样未验证公开创建装配切除。

从 `187f3d4f` 起，预检对原始标志 0 的单个用户体也读取面数。用 `afa906e4` 的公开 SDK 在另一进程只读重开。固定件同一行返回 `source_face_count=2048`、`status=within_limit`、`component_body_info=0`、`component_face_count=2049` 和 `component_status=over_limit`。显式绑定 `instance_body_info=[0,1]` 进行指定两件快照扫描，返回 `AssemblyTargetObservationError` 和 `component face count exceeds limit (actual=2049, limit=2048)`，无采样结果。前后预检、文档清单与文件摘要一致。

制样与独立重开均正常退出 0，归档 SHA-256 为 `96f071be0a6cd3b23dfb3793f081c19af6599cea50232367cde17a8432dd0c21`、`67b38cc8351fb549a0797f9533b7a0e104896bc490810fc1952af1aafa83605d`。

作为限额内对照，同一 SDK 复用前述 3 面源件与 4 面加工实例。新版预检返回实例 4 面、标志 0 和 `within_limit`。快照未绑定标志或标志顺序颠倒均拒绝。正确绑定后交叠依次为 0、471.238898、0 mm³。任务正常退出 0，归档 SHA-256 为 `920d8d0849dd27dfc14a8020ee554bc321f6330388023cb50dedcd3ad7cf5de0`。

### 放样阵列与台阶件

沿用 `470db4fc` 的构建（SHA-256 `0aed6858b86163f81e5cb1f8fefaf28d6443e0dde7c8afcd972d76585e97f8a1`），在 Windows x64 SOLIDWORKS 2025 SP5 通过公开 SDK 将 435 面台阶件与 23 面放样阵列件组成装配，再由独立进程只读重开。移动件有两个平面、一个圆柱面和 20 个未分类面。沿轴向中截面每 18° 取一点，半径 3.2 mm 的 20 个点分别命中 20 个不同的未分类面，最大距离小于 10⁻¹² mm。改用半径 2.95 mm，最近距离均为 0.15 mm。此处依据原放样建模记录与采样核对形状，未由未分类标记推断曲面类型。

绕经过 (70,0,0) mm 的 Z 向轴旋转移动件临时副本，0°、180°、360° 交叠依次为 0、2280.721295、0 mm³。中间姿态单块交叠与移动件原体积一致。三姿态请求用时 4.977 s。制样与重开归档 SHA-256 分别为 `77bfc98f2cc2a23a4e39cbf2dff9ba5f7ca99e8561f3851f013ccb8fdf1e66aa`、`36a959cf8ce692fae603720a351fb3aab4334a938f81d55cbfda402fcb37e48f`。

同一装配另启进程只读重开，将轴移到 (85,0,0) mm。0°、179°、180°、181°、360° 的交叠依次为 0、1342.438858、1346.878256、1342.441734、0 mm³，耗时 6.112 s。中间三点均为部分交叠，核对了体积介于零和移动件体积之间、首个命中与采样峰值索引。数值来自原生求交，未独立计算部分交叠的精确体积。两轮扫描前后预检、文档清单与文件摘要不变，任务均退出 0。部分交叠归档 SHA-256 为 `cd128f21fd05c150087d01795c55ec528092ab91c2407678b8826843c55c5e67`。

### 连续姿态的距离见证

`6724372f` 在单次扫描内按固定件与移动件分别复用同一份面清单的最近点接口。每个需要距离的姿态仍重新测量全部候选面。绑定或测量异常会清空绑定并保留未知状态和失败原因。请求结束后释放，不跨文档、请求或重建复用。结果只表示采样点上的距离见证。

同一组 62/42 面旋转件沿用 1.79 mm 偏移，主动件 0° 到 90° 每 9° 采样，从动件每步反转 6°。公开 SDK 从 `43202690` 的 2.992 s 到 `470db4fc` 的 2.709 s，各测一次。两次均为六个交叠姿态和五个正距离见证。11 个姿态的距离观察和组件位置一致，交叠体积最大绝对差小于 2 × 10⁻²⁰ mm³。源文件摘要和前后预检一致，任务均正常退出。归档 SHA-256 分别为 `bd8e9d256a30a613e9c26b9aa7e43c14340356f92bf1e2dcfdbd60015af60c4f`、`095f2f37fba4252f23397e78e08102b864bc3e3f796f3e33bd142a60e3b4a283`。

### 128 面边界

此前仅 `assembly.scan-solids` 将每件上限提高至 128 面。复用组件观察时已枚举的源面，开始和结束各一次，仍逐对检查实体归属、重复面及前后身份。两个 128 面源件的模拟测试记录 65,280 次面间身份比较，与角度数无关。其他拓扑操作的上限不变。

开发提交 `4d0d6ef6` 对源体和组件体先读取各自的面数，超限时跳过该体的面数组读取。模拟首个源体有 129、435、463、745、762 和 1001 面时，均未请求面数组或采样。有效数量仍需完整枚举并复核身份。上述大模型数量只用于模拟回归。

装配编辑状态检查分别报告 `selection_count` 与 `needs_rebuild`，只列出未满足的条件。随后检查文档时，拒绝消息包含修改、只读和仅查看标志。检查遇错即停，不会清空选区或重建。未到达的阶段没有实测结果。

首个制样方案用 62 边形贯穿切除，被既有轮廓预检拒绝。改用新件将高 8 mm 的正 64 边形柱与高 10 mm 的正 61 边形柱从同一基准面合并，原生读回一个 128 面实体。另建 6×4×6 mm 长方体。独立进程只读打开两件及装配，以装配 Y 方向、轴上点 (21,0,−0.5) mm 旋转浮动副本。0°、180°、360° 交叠体积依次为 0、144、0 mm³。源体积与两段棱柱的解析值相符。操作分派到结果核验用时约 11.32 秒，不含启动与打开文件。文件摘要不变，制样和扫描的 CAD 与任务均自然退出 0。尚未在两件同时达到上限或真实齿面上实测。

### 单轴旋转与外部取样

在上述偏心长方体装配中，仅移动件绕装配 Z 轴方向、经过 (6.5, 0, 0) mm 的轴转动。调用端自行选择角度，未传齿数、传动比或从动轴。以下示例假定三个文档已按上文只读打开，变量保存各自的文档信息。

```python
result = client.assembly.scan_solids(
    document_id=assembly["document_id"], expected_update_stamp=assembly["update_stamp"],
    part_document_id=fixed["document_id"], part_update_stamp=fixed["update_stamp"],
    moving_part_document_id=moving["document_id"], moving_part_update_stamp=moving["update_stamp"],
    fixed_component="anchor-1", moving_component="driver-1",
    rotation_axis=[0, 0, 1], pivot_mm=[6.5, 0, 0], angles_deg=[48.515625, 49.21875],
).require_result()
```

Windows 公开 SDK 实测由外部脚本分十次各传一个角度。48.515625° 未检出交叠，49.21875° 交叠约 0.001261 mm³，90° 为 9 mm³，180° 为 108 mm³。十次与独立矩形裁剪面积乘轴向交叠长度的差均小于 1e-10 mm³。关闭后三个文件摘要不变。未求解配合或测量最小距离。两个观测点不能排除其他区间的干涉。

### 旋转后平移移动件

`assembly.scan-solids` 的装配轴模式可传 `moving_translation_mm`。它是装配坐标系下的 XYZ 向量，每轴范围为 −1000 至 1000 mm。每个角度都从原始姿态重新复制实体，先按装配轴和轴心旋转，再平移同一个向量。仅平移时传 `angles_deg=[0]`，保持初相位为零。固定件仍可按独立轴和有符号速比联动。该选项不与局部齿轮输入混用，也不适用于圆柱间隙操作。

沿用上节两个长方体与三个只读文档。以下 SDK 示例使用原生临时实体变换和求交。

```python
result = client.assembly.scan_solids(
    document_id=assembly["document_id"], expected_update_stamp=assembly["update_stamp"],
    part_document_id=fixed["document_id"], part_update_stamp=fixed["update_stamp"],
    moving_part_document_id=moving["document_id"], moving_part_update_stamp=moving["update_stamp"],
    fixed_component="anchor-1", moving_component="driver-1",
    rotation_axis=[0, 0, 1], pivot_mm=[6.5, 0, 0], angles_deg=[0, 90, 180],
    moving_translation_mm=[-4, 2, 2],
).require_result()
```

CLI 在单轴命令中加入 `--moving-translation-mm '[-4,2,2]'`。MCP 在 `execute` 的 `parameters` 内传同名数组 `moving_translation_mm`。省略时按原行为执行。显式传入零向量时回执仍须包含该向量。

Windows 公开 SDK 实测如下，CLI 与 MCP 本轮验证参数传递、回执和拒绝路径。三份只读文件关闭后摘要不变。未改变实际组件姿态或驱动配合。

| XYZ 平移量 (mm) | 角度 (°) | SOLIDWORKS 交叠体积 (mm³) |
| --- | --- | --- |
| −4, 2, 2 | 0 / 90 / 180 | 37.5 / 20 / 90 |
| 4, −2, −2 | 0 | 0 |
| −9.5, 0, 0 | 0 | 144 |

五个结果与长方体交集尺寸计算值之差均小于 1e-7 mm³。最后一项是小实体完全落在大实体内。零体积不能区分分离和相切。

### 原生点对距离

`assembly.scan-solids` 默认只测交叠。CLI 可增加 `--observe-distance`，SDK 可传 `observe_distance=True`，MCP 的 `execute` 可在 `parameters` 传 `"observe_distance": true`。装配轴、平移与局部齿轮模式均适用。逐姿态测距会增加 COM 调用，关闭时不返回 `distance_observations`。

```python
report = client.assembly.scan_solids(
    document_id=assembly["document_id"], expected_update_stamp=assembly["update_stamp"],
    part_document_id=fixed["document_id"], part_update_stamp=fixed["update_stamp"],
    moving_part_document_id=moving["document_id"], moving_part_update_stamp=moving["update_stamp"],
    fixed_component="anchor-1", moving_component="driver-1",
    rotation_axis=[0, 0, 1], pivot_mm=[6.5, 0, 0], angles_deg=[0, 90, 180],
    observe_distance=True,
).require_result()
for row in report["distance_observations"]:
    print(row["angle_deg"], row["state"], row["distance_mm"], row["points_mm"])
    if row["state"] == "unknown":
        print(row["stage"], row["error"])
```

数组与 `samples` 一一对应，包括加密点。先求交，有体积时返回 `overlap` 并跳过测距。其余姿态通过 SOLIDWORKS 的 ClosestDistance 读取距离和两点，顺序为固定件、移动件，单位为装配坐标系毫米。反变换后在各自源实体上逐面检查两端点归属和反向距离，容差 1e−6 mm。通过时按原生距离是否为零返回 `zero_witness` 或 `positive_witness`。测距失败或点对不一致返回 `unknown` 和失败阶段。交叠和未知均使用 null 距离与空点集。求交失败或文档状态漂移仍使操作失败。非凸体上无法据此证明全局最小距离。

Windows 公开 SDK 实测两组装配，均正常关闭且源文件摘要不变。

- 偏心长方体在 0° 的两点为 (5, 0, 0) 和 (6.5, 0, 0) mm，距离 1.5 mm。平移 (4, −2, −2) mm 后距离 5.5 mm。未平移时 90° 和 180° 都报告交叠。
- [双轴齿形件](gear-gap.md) 从动轴偏置 1.79 mm，−9° 和 9° 分别测得 0.125428253 mm，0° 报告交叠。不能用两端测点推断中途无碰撞。

CLI 和 MCP 本轮覆盖离线请求转发、回执校验与失败对照。

## 普通旋转件中点补测

`assembly.scan-solids` 可直接配合装配坐标系的轴和轴心使用 `--adaptive-depth 2`。SDK 与 MCP 传入 `adaptive_depth=2`，无需齿数。深度范围 1 到 12，`transition_divisions` 省略或为 1。先对两端均无交叠的相邻基础采样区间各测一次中点，再对已观察到交叠状态变化的区间按指定深度二分。最多追加 128 点。两端和中点都没有交叠时，仍可能漏掉更短的干涉区间，`continuous_clearance_verified` 保持 false。

在上述偏心双实体上，公开 SDK 使用 Z 轴、轴心 (6.5, 0, 0) mm、`angles_deg=[0, 360]`、`adaptive_depth=2` 和 `observe_distance=True`。Windows 原生结果如下。

| 角度 | 交叠体积 mm³ | 原生点对距离 mm |
| --- | ---: | ---: |
| 0°、360° | 0 | 1.5 |
| 45°、315° | 0 | 0.08578644 |
| 90°、270° | 9 | 未测 |
| 180° | 108 | 未测 |

两份零件和装配只读打开，关闭后文件摘要不变，CAD、工作进程和任务均自然退出 0。CLI 和 MCP 本轮使用模拟传输核对参数及结果。

## 沿从动轴偏移

在 `assembly.scan-solids` 的装配轴模式下，指定 `follower_axis`、`follower_pivot_mm` 和有符号速比 `follower_ratio` 后，可以用 `follower_offset_mm` 调整从动件的轴向安装位置。范围为 −1000 至 1000 mm。正值沿装配坐标系的从动轴单位向量，负值反向。每个姿态从原始位置计算，偏移不累积，也不改变源组件的真实位置。单轴模式下即使传入零偏移也会被拒绝。

沿用偏心双实体的文档、更新戳和组件绑定，主动轴沿 Z，轴心为 (6.5, 0, 0) mm。SDK 示例中的 `binding` 仅包含这些绑定及主动轴参数。

```python
result = client.assembly.scan_solids(
    **binding, angles_deg=[0, 180], observe_distance=True,
    follower_axis=[0, 0, 1], follower_pivot_mm=[0, 0, 0],
    follower_ratio=-1, follower_offset_mm=-4, moving_translation_mm=[0, 0, 2],
).require_result()
```

CLI 在双轴参数后加 `--follower-offset-mm -4 --moving-translation-mm '[0,0,2]'`。MCP 的 `execute` 使用与 SDK 同名的参数。偏移作用于 `fixed_component` 的临时副本，XYZ 平移作用于 `moving_component` 的临时副本。

公开 SDK 在 Windows 实测的从动角依次为 0° 和 −180°。两件原始体积为 480 和 144 mm³。

| 从动轴偏移 mm | 主动件 Z 平移 mm | 输入 0° 点对距离 mm | 输入 180° 实测 |
| ---: | ---: | ---: | --- |
| +4 | 0 | 1.5 | 交叠 54 mm³ |
| −4 | +2 | 1.5 | 交叠 18 mm³ |
| +8 | 0 | 1.802776 | 分离，点对距离 1 mm |

180° 时两件在 XY 平面交叠 4.5 × 4 mm。前两组 Z 方向交叠分别为 3 和 1 mm，第三组相隔 1 mm。三组均与解析值一致。装配和两份零件只读打开，关闭后文件摘要未变，CAD、工作进程和任务均自然退出 0。CLI、MCP 已验证模拟传输，未单独启动原生实例。

## 逐点指定从动角

当两个组件没有固定速比时，向 `assembly.scan-solids` 提供两列等长角度。第 i 个从动角是从动件相对装配原始姿态的旋转量，不累加。它可以重复、换向，也可在主动件运动时保持不变。主动角仍按 `angles_deg` 加 `phase_deg` 计算。

沿用上节的 `binding`，用公开 SDK 同时测量五个姿态。

```python
result = client.assembly.scan_solids(
    **binding, angles_deg=[0, 90, 180, 270, 360],
    follower_axis=[0, 0, 1], follower_pivot_mm=[0, 0, 0],
    follower_schedule_deg=[0, 0, 90, 90, 0], observe_distance=True,
).require_result()
for sample, angle in zip(result["samples"], result["follower_angles_deg"]):
    print(sample["angle_deg"], angle, sample["overlap_mm3"])
```

CLI 使用 `--follower-schedule-deg '[0,0,90,90,0]'` 替换 `--follower-ratio`。MCP 使用同名下划线参数。输入角允许停留或反向，共 1 至 361 个点，两列各项均须在 ±3600° 以内。可组合轴向偏移和主动件平移。不得同时指定速比、从动初相位、局部齿轮或自适应深度。`transition_divisions` 只能省略或设为 1。需要更密的采样时，由调用方同时补充两列角度。

在 Windows 公开 SDK 上运行上述偏心双实体，再将两列角度同时倒序回放。对应姿态的结果在 1e−6 mm³ 和 1e−6 mm 内一致。

| 主动角 | 从动角 | 交叠体积 mm³ | 分离时点对距离 mm |
| ---: | ---: | ---: | ---: |
| 0° | 0° | 0 | 1.5 |
| 90° | 0° | 9 | — |
| 180° | 90° | 60 | — |
| 270° | 90° | 0 | 1.5 |
| 360° | 0° | 0 | 1.5 |

180° 时交集尺寸为 2.5 × 4 × 6 mm。没有插值、求解配合或移动真实组件。三个文件摘要不变，CAD、工作进程和任务自然退出 0。CLI 和 MCP 通过模拟传输验证，三种入口都会拒绝与请求不一致的从动角回执。

## 逐点指定主动件平移

在 `assembly.scan-solids` 装配轴模式下，用 `moving_translation_schedule_mm` 为每个输入角指定一个 XYZ 向量。先从原始装配姿态旋转主动件副本，再沿装配坐标系平移。每行独立生效，数值不累加。每个坐标分量的范围为 −1000 至 1000 mm。

沿用上节的装配绑定、主动角和从动角，在每个姿态加上不同的平移。

```python
result = client.assembly.scan_solids(
    **binding, angles_deg=[0, 90, 180, 270, 360],
    follower_axis=[0, 0, 1], follower_pivot_mm=[0, 0, 0],
    follower_schedule_deg=[0, 0, 90, 90, 0],
    moving_translation_schedule_mm=[
        [1, 0, 0], [-1, -1, 0], [0, 0, 4], [-2, 2, 0], [0, 0, 0],
    ],
    observe_distance=True,
).require_result()
```

CLI 使用 `--moving-translation-schedule-mm '[[1,0,0],[-1,-1,0],[0,0,4],[-2,2,0],[0,0,0]]'`。MCP 的 `execute` 使用与 SDK 相同的参数名。平移行数必须与 `angles_deg` 的长度一致。不可同时传 `moving_translation_mm`、局部齿轮或 `adaptive_depth`，`transition_divisions` 只能省略或为 1。调用方需要更密的采样时应提供完整姿态。固定主动角下可以[一次测量多个位置](#直线往返与主动件停留)。

在 Windows 公开 SDK 上将三列输入同时倒序重放，正反两次均得到下列结果，交叠体积与解析值误差小于 1e−6 mm³，分离点对距离误差小于 1e−6 mm。

| 主动角 | 从动角 | 平移 XYZ（mm） | 实测 |
| ---: | ---: | --- | --- |
| 0° | 0° | (1, 0, 0) | 分离 2.5 mm |
| 90° | 0° | (−1, −1, 0) | 交叠 36 mm³ |
| 180° | 90° | (0, 0, 4) | 交叠 30 mm³ |
| 270° | 90° | (−2, 2, 0) | 交叠 18 mm³ |
| 360° | 0° | (0, 0, 0) | 分离 1.5 mm |

三个文件只读打开，关闭后摘要不变。CAD、工作进程与任务均自然退出 0。CLI 与 MCP 使用模拟传输，三个入口均拒绝与请求顺序不同的平移回执。结果仅适用于所给姿态。

## 直线往返与主动件停留

提供 `moving_translation_schedule_mm` 或 `follower_schedule_deg` 时，`assembly.scan-solids` 按输入顺序逐行取样。主动角可以重复或反向。未提供这两种列表时，角度仍须严格单调。扫描不会在两行之间插值。

沿用偏心长方体装配的 `binding`。保持主动角为零，从原始位置沿装配 X 轴前进和返回，最后越过起点 1 mm。

```python
result = client.assembly.scan_solids(
    **binding, angles_deg=[0] * 5, observe_distance=True,
    moving_translation_schedule_mm=[[x, 0, 0] for x in (0, -3, -5, -3, 1)],
).require_result()
for row in result["samples"]:
    i = row["sample_index"]
    print(i, result["moving_translation_schedule_mm"][i], row["overlap_mm3"],
          result["distance_observations"][i]["distance_mm"])
```

CLI 对应 `--angles-deg '[0,0,0,0,0]' --moving-translation-schedule-mm '[[0,0,0],[-3,0,0],[-5,0,0],[-3,0,0],[1,0,0]]' --observe-distance`。MCP 的 `execute` 使用与 SDK 相同的参数名。

逐点模式的 `samples` 和可选的 `distance_observations` 都带从零开始的 `sample_index`。用 `hit_runs` 的 `first_index`、`last_index` 和 `peak_index` 定位姿态。纯平移时相邻角度可以同为 0°，因此不能仅用角度识别位置。

Windows 公开 SDK 在两份只读零件和装配上实测两组输入。

- 直线往返的交叠体积依次为 0、36、84、36、0 mm³，首尾点对距离分别为 1.5 和 2.5 mm。命中行 1 至 3，峰值行 2。两次回到 −3 mm 时读数相同。
- 主动角为 [0, 180, 180, 90, 0]，从动角为 [0, 0, 90, 90, 0]，不加平移。主动件停在 180° 时，从动件单独转动使交叠从 108 降至 60 mm³。其余三个姿态均分离，点对距离为 1.5 mm。

两轮共用只读宿主，文件摘要未变，CAD、工作进程及任务自然退出 0。CLI、MCP 通过模拟传输验证。测试还覆盖同角度下交换、缺失和截断结果行。

## 干涉分块与质心

在 `assembly.scan-solids` 添加 `--interference-details`，SDK 和 MCP 传 `interference_details=True`（JSON 用 `true`）。默认关闭。沿用上节的装配绑定，下面的请求同时覆盖分离、部分交叠与完全包含。

```python
result = client.assembly.scan_solids(
    **binding, angles_deg=[0] * 5, interference_details=True,
    moving_translation_schedule_mm=[[x, 0, 0] for x in (0, -3, -5, -9.5, -3)],
).require_result()
for sample in result["samples"]:
    detail = sample["interference"]
    print(sample["sample_index"], detail["fixed_face_count"], detail["moving_face_count"])
    for piece in detail["pieces"]:
        print(piece["volume_mm3"], piece["centroid_mm"])
```

每个采样姿态只调用一次 `CheckInterferenceBetweenTwoBodies`。返回的交集临时实体逐块读取质量属性，质心使用装配坐标系，单位 mm。分块数量与 `piece_count` 对应，体积和等于 `overlap_mm3`。分块顺序不提供跨姿态身份。两个面计数是该姿态两侧原生干涉面数组的长度，空返回按 0 计。它们不能定位源面，也不能分配到某个交集分块。

Windows 公开 SDK 只读实测如下。长方体质心的 Y、Z 均在 1e−6 mm 内为零。

| X 平移 mm | 固定侧 / 移动侧面数 | 交叠体积 mm³ | 交集质心 X mm |
| ---: | ---: | ---: | ---: |
| 0 | 0 / 0 | 0 | 无分块 |
| −3 | 1 / 4 | 36 | 4.25 |
| −5 | 1 / 4 | 84 | 3.25 |
| −9.5 | 0 / 0 | 144 | 0 |
| −3 | 1 / 4 | 36 | 4.25 |

**完全包含时两侧面数都可能为零。** 判断体积交叠应读取分块和体积。若原生报告命中但没有交集实体，仍按矛盾结果拒绝。

在[相交轴合成件](gear-motion.md)上，输入 9°、从动初相位 3°，两侧面数 7 和 8，五个分块合计 1.904093397215593 mm³，与此前同姿态总量相同。最小分块约 0.0000068693 mm³，未按显示精度过滤。两套装配和源文件摘要均未改变，CAD、工作进程和任务自然退出 0。CLI 和 MCP 使用模拟传输验证。

## 干涉面的面积与坐标

在上节基础上同时传入 `--interference-details --interference-faces`。SDK 使用下面的参数，MCP 的两个布尔值均用 `true`。

```python
result = client.assembly.scan_solids(
    **binding, angles_deg=[180], interference_details=True, interference_faces=True,
).require_result()
for sample in result["samples"]:
    for side in ("fixed_faces", "moving_faces"):
        for face in sample["interference"][side]:
            print(side, face["area_mm2"], face["assembly_point_mm"], face["part_point_mm"])
```

每项是 SOLIDWORKS 返回的整个临时面的面积和面上一个取样点。以面包围盒中心为查询起点，取 `IFace2.GetClosestPointOn` 的 XYZ，再逆向撤销平移、旋转和组件安装变换。取样点可以落在交叠区之外，面积也不能当成接触面积。每侧每姿态最多 128 项，整次扫描最多 4096 项，超限应拆分请求。仅请求分块时跳过逐面查询。

可按两侧对应的零件文档和更新戳将 `part_point_mm` 交给 `entity.closest-points` 复核。检查距离及 `tied_faces`，边界处可能有多个等距候选。数组顺序和最近面的索引都不能作为持久引用。独立诊断中，即使用 `Copy2(True)`，两个长方体的源面、复制面、变换后的面及干涉面读取的 `GetFaceId` 都为 0。

Windows SDK 实测沿用上节的长方体。平移 −3 mm 时固定侧一个面为 48 mm²，装配点 (5, 0, 0) mm 在零件中为 (5, 0, 4) mm。移动侧四个面分别为 24、24、36、36 mm²。首次断言漏算两个组件的 Z 安装偏移，任务退出 1，按原始变换重放五个姿态通过。另一次绕 (6.5, 0, 0) mm 的 Z 轴旋转 180°，交叠 108 mm³，逐面核对逆变换通过，任务退出 0。两轮文件摘要不变。CLI 和 MCP 使用模拟传输验证。

在上节相交轴非凸样件上，公开 SDK 用相同输入取得 5 个分块。随后对两个源零件分别调用 `entity.closest-points`，固定侧 7 点、移动侧 8 点的 `tied_faces` 均为 1，最大距离小于 3×10⁻¹⁵ mm。该数值仅反映此次坐标往返，不能作为通用精度指标。文件摘要不变，CAD、工作进程和任务自然退出 0。
