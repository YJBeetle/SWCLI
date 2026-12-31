# 多边等半径圆角

开发中的公开操作为 `feature.fillet-edges`，CLI 使用 `feature fillet-edges`，SDK 使用 `client.feature.fillet_edges`，MCP 使用 `execute`。三种模式都必须显式指定当前活动零件的文档 ID、更新戳和租约。原 `feature.fillet` 和 `feature.set-fillet-radius` 的合同保持不变。

| 模式 | 必要参数 | 可选参数 |
| --- | --- | --- |
| create | `add_entity_ids`、`radius_mm`、`tangent_propagation` | 无 |
| inspect | `feature_id` | `expected` 可核验已有定义和全部持久引用 |
| edit | `feature_id`、`expected` | 至少一项改变，可增边、删边、改半径或切换传播 |

在已有模型中先用 `feature list --fillets` 定位特征，调用 inspect 取回 `after`。这会临时进入选择访问并改变更新戳。以返回的文档戳重新列边，生成需要增加的边 ID。移除边时使用定义里原边的持久引用，不能用已经被圆角消耗的旧短 ID。首次创建或编辑后的 `after` 也可作为下次的 `expected`。以下示例中的 ctx 已包含文档 ID、租约和预期更新戳。

```python
snapshot = client.feature.fillet_edges(mode="inspect", feature_id=fillet_id, **ctx).require_result()
ctx["expected_update_stamp"] = snapshot["document"]["update_stamp"]
edges = client.entity.list(kind="edge", document_id=ctx["document_id"],
                           expected_update_stamp=ctx["expected_update_stamp"]).require_result()
# 由调用方从新枚举中明确选择 add_id，并从原定义中指定 remove_ref。
changed = client.feature.fillet_edges(
    mode="edit", feature_id=fillet_id, expected=snapshot["after"],
    add_entity_ids=[add_id], remove_references=[remove_ref],
    tangent_propagation=True, radius_mm=0.65, **ctx,
).require_result()
```

CLI 的 `--add-edge` 和 `--remove-reference` 可重复，`--expected` 接收完整的 after JSON。创建时须明确选择 `--tangent-propagation` 或 `--no-tangent-propagation`。运行后用新戳重新枚举，确认结果后另行保存。

## 准入与证据

- 面向 Windows SOLIDWORKS 33.5.0 单配置、单实体零件，初始选择为空。写操作要求可写。拒绝多半径、非圆截面、非对称、部分边、面、环或特征选择等定义。半径须为大于 0.000002 mm、数值可分辨的有限值。最终必须有 1 至 64 条不同的显式边。创建和加边仍受完整实体边枚举上限 64 约束。无固定长方体尺寸或竖边要求。
- 用当前登记边核对原生身份、所属实体、相邻面及持久引用。回退时新增边须能在该阶段唯一解析。对原特征和所有原边逐个解析并双向比较，拒绝漏项、歧义和重复。原生定义的边数组可重排。返回顺序为保留原边再按请求追加新边。传播参数表示 SOLIDWORKS 的切线传播开关，显式输入边列表不枚举隐式传播链。
- 对已核对的定义只提交一次，提交后重建、检查特征、重新访问定义，核对全部输入边、半径、传播值及单实体体积。保留选择访问、设置、提交、释放结果和失败信息。若提交状态未知，不重复提交或猜测释放归属，调用方应先检查现场。未自动保存或回滚。
- 早期单边及双边证据见[限定圆角编辑](fillet-radius-edit.md)。`scripts/ci/verify_fillet_130.py` 的 `run("write", endpoint, base, record)` 在隔离空宿主上创建 36×26×12 mm 零件，在三条水平边创建 R1.15，移除一条、加入另一条，开启传播并改 R0.65。保存后把 `fillet-130.SLDPRT` 与 `fillet-130.json` 一并复制到新目录，换独立空宿主执行 `run("read", endpoint, base, record)`。校验摘要、定义、三个圆柱的位置及体积。该样件检查传播开关，实际传播范围由另一件独立验证。

### 独立传播链对照

同一脚本的 `tangent-write` 在另一新件的四条平行边上创建等半径圆角，接着仅选择正 X 端面的一条直边创建 R0.65 圆角并开启传播。要求一个显式种子、沿相切链四处目标圆柱的位置及方向均正确，并按圆角矩形内缩截面积分核对体积。将 `fillet-tangent-130.SLDPRT` 与 `fillet-tangent-130.json` 复制到新目录，换独立宿主运行 `tangent-read`。名称仅用于筛选待验特征，仍须核验原持久引用和全部原生身份。若原生返回展开后的边数组，将保留定义不符的首错。

### 提交后选区

首次 Windows SDK 试跑在三条水平边上成功创建 R1.15 并核对几何。增删边与改径请求的 `ModifyDefinition` 返回成功，更新戳 148 → 153，但重建前的空选区检查拒绝，未保存。旧回执没有选区类型和对象，不能据此推断提交后定义或传播是否正确。

修复后在确认初始选区为空且提交明确成功后，仅允许额外出现一个无标记的实体特征。两轮都须按全选区和标记 0 取回同一圆角并双向核实身份，期间重查持久引用、租约和文档状态。仅对该项调用一次 `DeSelect2`，复核空选区后再重建。未知项和额外选择保留，失败不重试。可在验收宿主启用 `SWCLI_TRACE_NATIVE_CALLS=1`，保存工作进程标准错误中的 `fillet-commit-selection` 原生数值。

### Windows 公开 SDK 实测

2026-12-27（UTC+8），简体中文 SOLIDWORKS 33.5.0，隔离的 Windows 宿主。四个部署包中本操作的契约、daemon 处理模块、宿主实现、原生追踪和验收脚本与 `bbad9b9c` 对应文件逐字节一致。以下结果只覆盖 SDK 与这两件自建零件。CLI 和 MCP 仅有便携转发测试，回执中的 `native_acceptance` 仍为 false。

#### 三条水平边的原位编辑

零件为 36 × 26 × 12 mm。每条目标边平行于 X 轴，从 X = −18 到 18 mm。下表用 (Y, Z) 标识位置，原生操作仍使用当次实体 ID 和持久引用。

| 阶段 | 显式边位置（mm） | 半径（mm） | 切线传播 | 更新戳 | 体积（mm³） |
| --- | --- | --- | --- | --- | --- |
| 创建 | (−13, 0)、(13, 0)、(13, 12) | 1.15 | 关 | 144 → 148 | 11201.348419678054 |
| 原位编辑 | (13, 0)、(13, 12)、(−13, 12) | 0.65 | 开 | 148 → 155 | 11222.207718195827 |
| 独立只读重开核验 | 与编辑后相同 | 0.65 | 开 | 155 → 157 | 11222.207718195827 |

编辑时移除原第一条边，保留两条，追加第四条。对同一圆角的 `Edges`、`DefaultRadius` 和 `PropagateToTangentFaces` 各设置一次，`ModifyDefinition` 一次。新轮在提交后两次读到唯一选中项，类型 22、标记 0。两轮按全选区和标记 0 分别双向核对本次圆角，八次 `IsSame` 均为 1。`DeSelect2` 一次返回 1，选区计数归零，随后重建并重新访问、释放定义。编辑后和重开时均核对更新后的三条输入边引用、目标圆角引用、六个平面的数量、三个目标圆柱的位置、方向和半径以及实体体积。此处选区原值仅来自修复后的新件，不能补作首次失败的现场值。

#### 单种子切线传播

另一件先在四条平行 X 的边上创建 R1.15、关闭传播，体积为 11191.13122623741 mm³。第二个圆角只调用一次 `Edge.Select4`，选择 X = 18、Y = 13、Z 从 10.85 到 1.15 mm 的直边，创建 R0.65 并开启传播。重建和重开后，第二个圆角定义均只含一个显式种子。核验了第二个圆角和该边的持久引用，未对第一个圆角逐条复验持久引用。

两次面枚举均有 18 面，其中六个平面、八个圆柱面、四个未分类面。四个 R0.65 圆柱的轴线均在 X = 17.35 mm，两条沿 Y，Z 分别为 0.65 和 11.35 mm，另两条沿 Z，Y 分别为 ±12.35 mm。体积均为 11184.502086044202 mm³，与端部内缩截面积分结果相符。由此确认此圆角矩形端部从一条种子传播到了四条直边。未分类面的解析类型、其他传播链和任意拓扑仍未验证。

#### 保存、重开与归档

两个写入阶段都显式另存成功，保存错误与警告均为 0。两次读取均在新 CAD 进程打开同字节副本，实际为 resolved、只读、非 view-only。核验各进行一次选择访问和释放，三边件更新戳 155 → 157，传播件 152 → 154，修改标志仍为 false。两组文件及引用清单在写、读归档中分别逐字节一致。四轮开始和关闭后文档列表均为空，daemon 正常响应停止，worker、CAD 和任务均退出 0，无强制结束记录。

| 样件 | 保存零件 SHA-256 |
| --- | --- |
| 三边编辑 | `bb7f99515c7f501bc2a12b7c5b6933f0905ebe62b3d89f6a13ce4f05df033a58` |
| 单种子传播 | `58ee704853d13b583d0991b6fa920349fbd573e30e0891e1f332bbdae86f6241` |

四份 ZIP 均通过 CRC 校验。共 45 组 SDK 请求与回执逐一匹配，无重放。按请求 ID 将圆角操作与原生调用记录对应后复核。首轮失败归档单列，未保存、未重开，因活动文档无法正常停止而强制清理，退出 1。

| 归档 | ZIP SHA-256 |
| --- | --- |
| 首次失败 `filletw1461` | `eb9edcff68c79ca94cc8d055015d941982aaa2209f144040fb6f1a031df539fa` |
| 三边写入 `filletw1611` | `27957f64f9c6434fb333279bda7066accf61f88e71dd3e4d5fce79a9ce82bd42` |
| 三边重开 `filletr1612` | `7c322ef591f754b939d82c8045f430490cda39b0de48f164715a34dffb41d4ec` |
| 传播写入 `tanw1611` | `16ffa18da05e3fe3672f3205d528968002254685acdb083f4b28e8df209c7b1e` |
| 传播重开 `tanr1612` | `bbaea1ecb555b928fa7220dc6c7a4ca5f70199a83188db4cc0d8fbb441dee9df` |

### 三竖边增至四竖边专项

用 40 × 30 × 10 mm 自建长方体复用已验收的双边样件尺寸。通过
`feature.fillet-edges` 在三个不同角点的竖边创建 R2，关闭切线传播。
重建后重新枚举第四角的竖边，用最新更新戳追加该边并改为 R0.17321。
前后三条原边和原圆角的持久引用须完全对应，第四条引用必须唯一。
提交后须在独立进程以 resolved、只读方式重开同字节副本，按原四条
持久引用重新核验定义、四个圆柱的位置与半径和实体体积。几何体积按
`12000 − 10 × 圆角数 × (1 − π/4) × 半径²` 计算，另须确认六张平面
与准确的圆柱数。记录检查前后文件摘要、修改标志、更新戳和宿主退出。

便携测试覆盖追加第四条边时保持原三条引用、原生定义逆序和重复身份
拒绝。上述竖边布局的公开 SDK 写入和独立重开待 Windows 专项验证。
