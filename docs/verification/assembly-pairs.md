# 同一装配的双侧干涉对照

同一固定件与两侧的两个浮动实例可以给出不同的干涉结论。在下方试件转过 4° 时，负 Z 一侧测到 0.174343 mm 的正距离点对，正 Z 一侧却有 0.005464 mm³ 的交叠。只量一侧会漏掉另一侧的干涉。

## 当前姿态快照

已有配合或文档可写时，给下方[指定两件扫描](#指定两件扫描)示例增加 `snapshot_pose=True`，保留 `selected_pair_only=True`。CLI 同时传 `--selected-pair-only --snapshot-pose`，MCP 的 `execute` 使用对应的两个布尔字段。成功回执中两者均为真。默认和仅选对模式都不自动进入快照模式。

使用场景是“从当前安装位置开始，按调用方给出的角度或位移移动副本”。宿主读取当前 `Transform2`，复制 `GetBodies3` 返回的组件体，按实例姿态放置一次，再对临时体施加每个采样变换。固定与浮动目标仍须来自两个不同的外部单实体零件。正常实例引用活动配置时，源体和组件体的面数、体积和质心须一致。加工后的实例需[显式指定实体标志](#按实例实体标志扫描)。

装配须处于活动状态且没有正在编辑的组件。快照允许[保留普通选区](#保留普通选区)。装配和两份来源须已保存、已解析、未修改、无需重建且不在草图编辑中，可以只读或可写。每个姿态复核文档状态、组件引用配置及变换，末尾复核两套实体及面身份。扫描不激活文档、不重建、不改选择、不保存。它不检查配合健康、不求解配合，临时姿态可能违反真实约束。

### 多配置零件

快照要求装配只有一个配置。每个源零件可以有 1 至 256 个配置，默认要求实例引用其源零件的当前活动配置。先用 `assembly.scan-preflight` 比较每个目标的 `referenced_configuration` 和 `source.configuration`。两者不同时默认停止，扫描不会代为切换配置。普通扫描和仅指定两件的扫描仍要求单配置。

多配置时核对名称清单、活动配置名称及其原生 ID，并按名称反查该 ID。面枚举后、每次采样前和结束时复核状态。256 是实现上限，离线测试覆盖了上限和超限。原生实测覆盖双配置。

在 SOLIDWORKS 2025 SP5 上，用两个半径 4 mm、轴距 30 mm 的合成圆柱验证开发提交 `174f0930`。制样用原生 COM 在移动件副本添加 `Short6`，将深度从默认的 10 mm 改为 6 mm。保存后在独立进程只读打开，用公开 SDK 围绕两轴中点旋转移动件。普通扫描拒绝双配置，快照在 0°、180°、360° 分别得到 0、301.592895、0 mm³。中间值等于短圆柱的体积，默认配置体积为 502.654825 mm³。扫描前后预检、文档状态及三个文件的 SHA-256 一致。CLI 和 MCP 未在此样件上实跑。

反向检查使用同一批文件，在独立进程中只读打开移动件的默认配置，装配仍引用 `Short6`。该版本（`174f0930`）的预检对该实例返回 `configuration_mismatch`，同时省略源件和实例的面数。快照拒绝并报告实例名、引用配置及活动配置，未产生采样结果，前后文档、预检及文件摘要不变。首轮测试脚本误读缺省的面数字段，在发出扫描请求前退出。修正脚本后完成上述检查。

### 分开读取源件和实例的面数

从开发提交 `ad352192` 起，`assembly.scan-preflight` 对已解析、已加载的顶层零件分别报告源件与装配实例的状态。先比较 `source.configuration` 与 `referenced_configuration`，再按下表读取 `components[]` 中的字段。缺省的计数不能当作零。

| 检查对象 | 读取条件 | 如何判断 |
| --- | --- | --- |
| 源件活动配置 | 与实例引用配置相同 | 读取 `solid_count` 和 `sheet_count`。有且仅有一个实体且没有曲面体时，`source_face_count` 给出面数，`status` 表示是否超限。 |
| 源件活动配置 | 与实例引用配置不同 | `status=configuration_mismatch`，省略上述三个源件计数。仍可查看实例一栏。 |
| 装配实例 | 不要求配置名称相同 | `component_solid_count` 给出实体数。只有单实体时才返回 `GetBodies3` 的原始整数标志 `component_body_info`。标志为 1 时报告 `component_face_count`。标志不为 1 或实体数不为 1 时，返回 `component_status=unsupported_bodies` 并省略实例面数。 |

源件和实例各自按 `face_limit`（当前为 2048）判定 `within_limit` 或 `over_limit`。同一行可以同时出现 `status=configuration_mismatch` 和 `component_status=within_limit`。这表示已读到装配实例的面数，扫描时仍须明确指定引用配置。预检不切换源件配置，也不保证两套面的拓扑相同。

### 按实例实体标志扫描

开发提交 `26a8d264` 支持按装配中实际加载的单实体执行快照扫描。先按实例名查看 `assembly.scan-preflight` 的 `component_solid_count` 和 `component_body_info`。标志 1 表示正常体，0 表示 SOLIDWORKS 用户体，单凭标志无法判断具体特征。预检的 `unsupported_bodies` 针对默认扫描。仅当每件恰好一个实体、两个标志都已取得且均为 0 或 1 时，才可按固定件、移动件顺序指定。不要按预检的字母排序填值。

例如固定件经过装配切除，移动件未加工，在下方指定两件的命令中保留 `--selected-pair-only`，追加 `--snapshot-pose --instance-body-info '[0,1]'`。SDK 或 MCP 在请求中加入以下字段。

```json
{
  "selected_pair_only": true,
  "snapshot_pose": true,
  "instance_body_info": [0, 1]
}
```

默认仍要求两个正常体。声明的标志必须与扫描前后实测值逐项相符，成功时回显。快照扫描还要求两个组件的实例体可确认互异。标志 0 时独立核对实例单实体、无曲面体、面归属与完整面链，最多 2048 面。源件和加工后实例的面数与质量允许不同。回执 `source_volumes_mm3` 按实际扫描的实例体积解释。配置名称不符时仍须另传 `instance_configurations`。详见[装配切除实测](assembly-motion.md#加工后实例的快照扫描)。

### 按实例引用配置扫描

要在源件活动配置与装配引用不同时测量已加载的组件，先核对预检中的 `referenced_configuration`，再按固定件、移动件的顺序明确传入两个引用名。沿用下方指定两件的参数，CLI 追加 `--snapshot-pose --instance-configurations '["默认","Short6"]'`，保留 `--selected-pair-only`。SDK 与 MCP 在同一请求中传入以下字段。

```json
{
  "selected_pair_only": true,
  "snapshot_pose": true,
  "instance_configurations": ["默认", "Short6"]
}
```

这两个名称用于核对现有引用，不能用来切换配置。预检返回 `configuration_mismatch` 时，可先查看[实例面数与实体标志](#分开读取源件和实例的面数)。扫描时宿主会再次核对实例几何。对于非活动配置，宿主只从该装配实例取一个实体，默认要求标志为 1，拒绝额外曲面体，检查最多 2048 面及面归属，并在扫描结束复核实体和面身份。每次采样前核对两件的引用名和原生配置 ID。回执 `placements[].configuration` 为实际引用，`source_volumes_mm3` 为参与计算的实例体积。结果只描述已加载的实例几何，不能据此判断非活动配置重新生成后的状态。

开发提交 `de7b1cea` 复用上述只读文件，两个源件均打开在默认配置。直接原生观察中，移动源件体积为 502.654825 mm³，装配实例两次均为 301.592895 mm³。独立进程的公开 SDK 在省略配置和误填两个“默认”时均拒绝且不返回样本。指定正确配置后，0°、180°、360° 交叠量为 0、301.592895、0 mm³。预检、文档状态和三个文件摘要前后一致，两个进程正常退出。CLI 和 MCP 仅做离线传输验证。

## 保留普通选区

开发版 `a7955f44` 在 `selected_pair_only=true` 和 `snapshot_pose=true` 同时启用时，允许装配中保留最多 32 个标记为 0 的组件或面。选区不指定扫描目标，仍按请求中的实例名称和源文档绑定。边、顶点、带标记的对象及无法确认归属的选择会被拒绝。其他扫描模式仍要求空选区。

扫描启动时独立读取两次，随后在各采样姿态开始前及末态复核选区数量、顺序、类型、标记和所选对象及所属组件的双向原生身份。检测到变化时返回失败，不清空、重选或覆盖用户的选择。检查仅覆盖读取时刻，无法发现两次读取之间短暂发生又恢复的变化。

Windows x64 SOLIDWORKS 2025 SP5 实测复用下方 5 mm 距离配合装配。首轮测试程序无法按 PID 连接隐藏实例，在打开文件前退出，未执行扫描。改用独立可见实例后，测试程序通过原生 API 依次选中 `anchor-1` 组件、`driver-1` 的一个面，再由公开 SDK 发起快照扫描。两项标记均为 0，扫描前后全选区和零标记计数均为 2，顺序及类型 20、2 不变。两个对象及各自所属实例对初始对象的双向 `IsSame` 均为 1。交叠体积为 0、251.327412、0 mm³，与空选区对照一致。

测试程序在核验扫描结果和选区后才移除自己设置的选择。配合、姿态、文档状态和文件摘要不变。首轮任务退出 1，第二轮退出 0，两轮 CAD 和工作进程均正常退出 0。成功归档 SHA-256 为 `d1f02059b3e89c37500200baca85de05cd021037769a931b2a06a8802d097df2`。32 项边界、并发选区变化和非法原生回值由模拟测试覆盖。

### 带配合实测

`cf15b67e` 在 Windows x64 SOLIDWORKS 2025 SP5 上通过公开 SDK 创建两个独立的半径 4 mm、高 10 mm 圆柱，建立 5 mm 底面距离配合，保存后在独立进程只读重开。绕穿过 (15,5,0) mm 的 Z 向轴旋转浮动副本，0°、180°、360° 的交叠体积为 0、251.327412、0 mm³。中间姿态两轴重合，重合高度 5 mm，符合 80π mm³。前后配合清单、目标面、组件姿态、预检、文档状态及文件摘要不变。读取归档 SHA-256 为 `ca93e83f354247ba4890aca30494ee4b1549cb135d69f5226feafc6c53b91633`。

### 可写文档实测

同一构建将下方四组件装配与两个零件以可写方式打开，预检确认三份文档均为可写、未修改。选择 1055 面固定件和 `driver-1`，三个姿态测得 0、144、0 mm³，与此前只读源体扫描一致。调用耗时 14.77 秒。文档清单、预检和文件摘要保持不变。读取归档 SHA-256 为 `2e1db87906034c6c12f2baefe665e9b59404bc29007d1b8166662e70febbab4a`。

另在独立进程以可写方式打开带距离配合的双圆柱和两个来源，交叠体积仍为 0、251.327412、0 mm³，回执姿态与制样记录一致。前后预检、文档清单和文件摘要一致。该轮未调用只读配合清单接口。读取归档 SHA-256 为 `7425f79435f5c75ae74823e69eef187453b4f3fe165bf919a955085168459afa`。

三次扫描均使用构建 SHA-256 `648045f472d1b71b913e0f63ff9d9040bb43a72b249e0d38eaba348d46bf3f29`。制样和读取任务均自然退出 0。实机覆盖公开 SDK，CLI、MCP 仅验证参数和模拟回执。未验证非正常加工体、混合约束机构或用户共享会话中的并发操作。

### 同心与距离配合同时存在

在 Windows SOLIDWORKS 2025 SP5 上，公开 SDK 的快照扫描读取了同时具有同心配合和 5 mm 底面距离配合的双圆柱装配。测试程序使用 `7cc51dd4` 和上方距离配合样件的独立副本，通过原生 COM 添加一个不锁定旋转的同心配合，重建后核对两项配合并通过 SDK 保存。此步骤只用于制样，未验证公开接口创建组合配合。

独立进程使用 `ad352192` 以可写、已解析方式重开装配和两个源件。三份文档均未修改。两个实例的 `component_body_info` 均为 1，源件与实例各有 3 个面。扫描回执的两组 `Transform2` 与保存后记录的矩阵一致。旋转部分均为单位阵，固定件与浮动件的局部原点分别位于装配坐标 (0, 0, −5) 和 (0, 0, −10) mm。

开启 `selected_pair_only=True` 和 `snapshot_pose=True`，将浮动件的临时副本绕穿过 (15, 0, 0) mm 的 Z 向轴旋转。0° 时两圆柱同轴，半径为 4 mm，轴向重叠 5 mm，实测交叠体积 251.327412 mm³，符合 80π mm³。90° 和 180° 均为 0 mm³。这两个临时姿态偏离同心约束，不能据此推断真实机构可以到达这些位置。

扫描前后预检、文档清单及三个文件的 SHA-256 均一致，装配更新戳保持 146，两个源件均保持 142。读取阶段未重新枚举配合，也没有驱动配合求解。此样件仅实测公开 SDK。两阶段 CAD、工作进程和任务均正常退出 0。制样与读取归档 SHA-256 分别为 `08cf6246172a8270e9e48b0375942938792f1e24007610c30697d7013cad20ad` 和 `d316290b506d7c728a2349080bbe02a8b48fc55d7d45f340d5123c1efbf47425`。

## 指定两件扫描

不启用快照时，开发版 `assembly.scan-solids` 支持 `selected_pair_only=true`。在 2 至 64 个无配合的顶层实例中，按完整名称指定一个固定实例和一个浮动实例。二者须来自不同的外部零件。先用 `assembly.scan-preflight` 查看名称及计数，再绑定装配与两份源件的文档 ID 和更新戳。三份文档均须已保存、已解析、干净且只读，装配处于活动状态，选区为空且无需重建。

```python
result = client.assembly.scan_solids(
    document_id=assembly["document_id"], expected_update_stamp=assembly["update_stamp"],
    part_document_id=anchor["document_id"], part_update_stamp=anchor["update_stamp"],
    moving_part_document_id=driver["document_id"], moving_part_update_stamp=driver["update_stamp"],
    fixed_component="anchor-1", moving_component="driver-2", selected_pair_only=True,
    rotation_axis=[0., 0., 1.], pivot_mm=[40., 0., 0.], angles_deg=[0., 180., 360.],
).require_result()
```

CLI 添加 `--selected-pair-only`，MCP 的 `execute` 使用同名 JSON 字段。省略时保留默认双件检查。该选项与 `peer_component` 互斥。成功时回显 `selected_pair_only=true`，`placements` 只列两件。需要额外核对第三件的引用及姿态时使用下方三件模式。

扫描读取完整顶层名称表并检查所选实例身份唯一，只对两件核验来源、姿态、实体和面清单。以两份源零件实体的临时副本施加实例变换，额外对照组件体的体积和质心。面数、体积及质心一致不能证明装配加工后的几何完全相同。结果仅描述这两个源件在指定离散姿态的交叠，不包括其他实例、配合求解或连续碰撞检测。

### 同源不同实例实测

`4bcf27a5` 在 Windows x64 SOLIDWORKS 2025 SP5 上使用公开 SDK。新建一个 1055 面固定件和三个同源方块实例，中心 X 分别为 0、80、160、240 mm。独立进程只读打开两份源件及四组件装配。默认请求拒绝且无采样结果。使用上方参数绕穿过 (40,0,0) mm 的 Z 向轴旋转，仅更换浮动实例名称。

| 目标 | 0°、180°、360° 的交叠体积（mm³） | 单次调用耗时 |
| --- | --- | --- |
| driver-1 | 0、144、0 | 19.15 秒 |
| driver-2 | 0、0、0 | 15.50 秒 |

逐轮复核预检、文档清单与更新戳，结束后复核源件和装配摘要。两阶段均自然退出 0。读取归档 SHA-256 为 `05974c8a6b6fd8082e5fa2034e690e41035c00af03f6e78442e901616c697424`。64 件上限、CLI 与 MCP 为模拟测试，未作相应实机验证。

## 公开调用

`assembly.scan-solids` 默认要求无配合的两件装配。要额外核验同一装配中的第三件，两个浮动实例须使用同一个已解析零件和配置。三个实例名必须不同。两份源零件及装配在同一会话只读打开，装配保持活动。三个文档均须已保存、已解析、无修改，不能有选择或活动编辑。其他限制见[实体扫描](assembly-motion.md)。

- `fixed_component` 与 `moving_component` 参加这一次计算。`peer_component` 指定不参与计算的另一浮动实例。仅核查三件的身份、来源、状态、引用与原始姿态，临时实体计算只针对所选两件。不会检查两个浮动实例之间的干涉。
- 回执的 `placements` 仍为固定件和受测浮动件两行。另附 `peer_placement`，记录第三件的配置、组件引用摘要和原始姿态。交换两次请求的浮动角色后，应将两份回执按实例名比较，核对装配、来源和组件状态一致。
- CLI 的对应选项为 `--peer-component`，MCP 的 `execute` 使用相同点号操作。既可使用装配轴和通用角度、平移输入，也可选用成对局部轴和传动比。这里采用合成齿形件说明第二种输入。

```python
# assembly, fixed, moving 分别是打开回执中的 document。
binding = dict(
    document_id=assembly["document_id"],
    expected_update_stamp=assembly["update_stamp"],
    part_document_id=fixed["document_id"],
    part_update_stamp=fixed["update_stamp"],
    moving_part_document_id=moving["document_id"],
    moving_part_update_stamp=moving["update_stamp"],
    fixed_component="anchor-1",
    driver_gear=dict(teeth=20, axis=[0, 0, 1], pivot_mm=[0, 0, 0], phase_deg=0),
    follower_gear=dict(teeth=30, axis=[1, 0, 0], pivot_mm=[0, 0, 0], phase_deg=0),
    follower_offset_mm=1.7,
)
sides = []
for current, other in (("driver-1", "driver-2"), ("driver-2", "driver-1")):
    response = client.assembly.scan_solids(
        **binding, moving_component=current, peer_component=other,
        angles_deg=list(range(19)), observe_distance=True, interference_details=True,
    )
    sides.append(response.require_result())
```

## Windows 2025 SP5 公开 SDK 实测

复用[直边轮廓试件](../../scripts/ci/toothed_pair.py)。两零件的轮廓均由正半径齿尖和齿根交替形成，拉伸厚 2 mm。用公开 SDK 新建装配，按顺序插入以下三个组件，保存后在独立 SOLIDWORKS 实例中重新打开。实测原始旋转均为单位阵，配置均为默认。

| 实例 | 请求近似中心 mm | 读回局部原点在装配中的坐标 mm | 轴 |
| --- | --- | --- | --- |
| anchor-1 | 10.2, 0, 0 | 9.2, 0, 0 | +X |
| driver-1 | 0, 0, 15.2 | 0, 0, 14.2 | +Z |
| driver-2 | 0, 0, −15.2 | 0, 0, −16.2 | +Z |

两边使用同一角度基准，零相位，两局部轴相交。从动件临时副本沿轴偏移 1.7 mm，沿 X 范围变为 [10.9, 12.9] mm。两个主动件沿 Z 分别占 [14.2, 16.2] 和 [−16.2, −14.2] mm。输入 0° 至 18°，间隔 1°，从动旋转为输入角的 −2/3。每一侧均以独立的截面积积分复核 19 行。

| 受测实例 | 检出交叠的行数 | 正距离点对行数 | 体积最大绝对差 mm³ |
| --- | ---: | ---: | ---: |
| driver-1 | 16 | 3 | 3.21 × 10⁻¹⁵ |
| driver-2 | 12 | 7 | 2.71 × 10⁻¹⁵ |

4°、5°、13°、14° 处结论不同。两次固定件的姿态及引用相同，两件受测记录与对方的第三件记录逐项相等。遗漏第三实例或使用不存在的名字，实际均返回 `AssemblyTargetObservationError`，无采样结果。装配更新戳保持 146，文件摘要均未变。创建与扫描两阶段的 CAD、worker 和任务均自然退出 0。

原始归档 SHA-256 分别为 `f312847ec9bbd5d0ed99d01ed5d501453e626145f3c7348911d0821fc13d3511` 和 `efce71236d8ec4f9ab8bb15250e07b95a144741b8846f7ef8b06029dedad125a`。装配文件 SHA-256 为 `4f2fc4972b0feaa4ecb9c1a71351209226bed71e3b0b9a170a1591d2d6638663`。

每条正距离来自原生点对。交叠体积与距离单位不同，不能相互换算，也不能直接推断周向侧隙、法向穿透深度或连续无碰撞。真实配合需另行求解。

## 双侧整周期

使用[同一版源码](https://github.com/YJBeetle/SWCLI/tree/cd3d2264b81926f0f425dc938646be2cad3e6dfe)和上述三个只读文件。在每侧调用 [SDK 周期扫描](gear-cycle.md)，再用原始分段回执[导出 CSV](gear-cycle-csv.md)。输入转过 1080°，从动件反转 720°。每个齿距分成四步，每步 4.5°。两侧分别执行四段，每段 61 行，核对相邻段接缝后各留 241 行，保留起点和终点。

| 两侧在同一输入角的结果 | 姿态数 |
| --- | ---: |
| 两侧均有交叠 | 61 |
| driver-1 交叠，driver-2 有正距离点对 | 120 |
| driver-1 有正距离点对，driver-2 交叠 | 0 |
| 两侧均有正距离点对 | 60 |

两个实例的交叠体积逐行与独立截面积分比较，最大绝对差分别小于 7.04 × 10⁻¹⁵ 和 7.79 × 10⁻¹⁵ mm³。两侧采到的最短正距离点对均为 0.0354283 mm，对应输入角 747°，从动角 −498°。存在交叠的角度不参加正距离统计。原始回执、去重后的 CSV 和点对坐标相互核对。互换受测实例后，两次固定件记录相同，受测实例与对方的第三实例姿态和引用相同。三个文件摘要不变。

另用[真实 CLI 子进程与 MCP 标准输入输出](../../scripts/ci/verify_scan_transports.py)检查 `driver-2`，指定 `driver-1` 为 `peer_component`。输入 0°、4°、9°，开关测距各一次。两入口的交叠和测距结果一致，关闭测距后交叠结果不变。过期更新戳均拒绝，CLI 返回 1，MCP 返回错误结果，均未返回测量点。两次专项的 CAD、worker 和任务自然退出 0。

原始归档 SHA-256 分别为 `8732bb9c1b4bce6abc09e6f84939ad0dc773c30459d263518c21c01d22a7e637`（SDK 整周期）和 `8aee972f6a0f182fdac9d1cbbb8c499f9987a78a3f404f5d7222a208b51088f9`（CLI、MCP 抽查）。整周期的每侧 241 行仅在 SDK 实跑。
