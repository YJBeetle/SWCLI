# 任意朝向圆盘的多种子整周阵列

开发版已通过两组 Windows 公开 SDK 创建、保存与独立只读重开核验。现有 [full-circle-pattern 与 set-circle-count](full-circle.md) 的请求、回执和编辑权限保持原样。新增操作不会授予改数权限。

## 创建与核验

先从同一活动零件的 `feature list` 取得所有贯穿切除特征 ID，区分要阵列的种子和保留原位的孔。从 `feature list --reference-axes` 取得基准轴 ID，也可以用 `entity list --kind face` 返回的外圆柱面 ID。轴由原生对象身份确定，不能用名称、坐标或其他同轴面替代。每次操作都必须显式提供文档 ID、当前更新戳和本会话租约。

```sh
swcli feature radial-pattern --axis-id "$axis" --seed-id "$cut1" --seed-id "$cut2" \
  --total-instances 7 --geometry-pattern on \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

创建返回顶层 `feature_id`，不自动保存。已有阵列由 `feature list --circular-patterns` 重新登记，重开后轴和种子也要重新发现。用同样的参数和预期设置执行 `feature verify-radial-pattern "$pattern"`。该操作可在只读零件上进行，调用原生选择访问但不提交定义、不重建、不保存。访问可能推进更新戳，调用后重新获取面 ID。核验要求唯一末尾圆周阵列，核对定义的轴、全部种子、实例数、整周等距、几何体阵列开关和无跳过，任何不一致都拒绝。

SDK 为 `client.feature.radial_pattern` 和 `client.feature.verify_radial_pattern`。MCP 的 `execute` 分别使用 `feature.radial-pattern` 和 `feature.verify-radial-pattern`。两者都传 `axis_id`、`seed_ids`、`total_instances`、布尔值 `geometry_pattern`。核验另传 `feature_id`。

- 限 Windows SOLIDWORKS 33.5.0、单配置、单实体圆盘、无活动编辑和选区。拒绝方程、设计表、目标已压缩、冻结或回退等情况。
- 基准轴可偏心，方向可相对全局坐标倾斜，但必须平行于盘轴。1 至 8 个不同的单向贯穿 Cut，每个特征独占一个圆柱孔壁。各孔可不同径。2 至 60 个位置，含原种子所在位置，总孔数（含保留孔）不超过 60。不支持任意形状特征、局部角度、跳过实例、跨实体阵列或阵列编辑。
- 写前基于当前完整面集合按空间旋转预测所有孔位，拒绝与外壁相切或越界、孔间相切或重叠。写后强制重建，读回完整孔位、两端面积、各圆柱壁面积及体积。回执为模型坐标，中心均取轴与同一端面的交点，长度 mm，体积 mm³。法向最大绝对分量取正，选择沿该法向投影较低的端面。
- `mutation.attempted` 专指创建调用，`selection_access_attempted` 单列定义访问。若 `may_have_changed` 为真或通道中断，停止写入并重新观察。保留首错和 `cleanup_errors`，不自动重试。

## 指定保留孔（开发版）

圆盘上已有一个中心孔和两个偏心孔时，可以只阵列两个偏心孔。对上面的创建命令和后续核验命令都加 `--stationary-id "$center_cut"`。保留多个孔时逐个重复该选项。SDK 与 MCP 传 `stationary_ids=[center_cut]`，使用贯穿切除特征 ID，不能传圆柱面 ID。

- 省略该参数时仍要求每个 Cut 都是种子。显式指定时允许 1 至 8 个保留孔，必须与 1 至 8 个种子一起完整覆盖模型中所有 Cut。重复、未登记、同一特征的别名和共用孔壁均拒绝。总孔数为种子数乘位置数加保留孔数。
- 创建前核对所有 Cut 的原生身份、单向贯穿条件和各自唯一孔壁，预测每个旋转位置与盘边、其他孔的间距。保留孔不参与原生阵列选择，读回定义时要求种子集合精确匹配。创建前后按各自特征核对保留孔的孔心和半径。两端面积和体积计入全部孔。
- `verification.holes` 仅列阵列孔，含原种子。指定保留孔时，顶层返回 `stationary_ids`，`verification.stationary_holes` 按 `verification.stationary_ids` 顺序逐项给出 `center_mm` 和 `radius_mm`。重开后需重新登记所有 ID。核验仅证明当前文档的定义和几何，跨进程比较需调用方对照保存前回执。
- 下方批次 151 不含保留孔。批次 232 在独立进程重开时也重新检查了三个原切除特征。

## 隔离验收

每阶段在独立空宿主执行，传入绝对路径和空输出目录，仅放入指定输入副本，先比对上一阶段 SHA-256。SDK 入口为 `scripts/ci/verify_pattern_130.py` 的 `run(mode, endpoint, base, record)`。不得在用户文档上执行。

| 路线 | 阶段与输入 | 输出或断言 |
| --- | --- | --- |
| 外圆柱面 | SDK `write`，空目录 | 自建圆心偏离模型原点的圆盘、两个不同半径的贯穿切除，几何体阵列开启，7 位置、14 孔，保存 pattern.SLDPRT |
| 外圆柱面 | SDK `read`，上行 pattern.SLDPRT 副本 | 已解析只读，重查定义、孔位和体积，关闭后摘要不变 |
| 基准轴 | SDK `stock`，空目录 | 保存双种子 stock.SLDPRT |
| 基准轴 | 独立 `scripts/ci/direct_pattern_130.py` 的 `run("axis", app, base, record)`，stock.SLDPRT 副本 | 仅制样，选外壁建独立 RefAxis，另存 axis.SLDPRT |
| 基准轴 | SDK `axis-write`，axis.SLDPRT 副本 | 注册 RefAxis，几何体阵列关闭，7 位置、14 孔，另存 pattern.SLDPRT |
| 基准轴 | SDK `axis-read`，上行 pattern.SLDPRT 副本 | 已解析只读，按重新注册的轴和两种子核验 |

SDK 记录请求与原始回执。上述样件仅覆盖全局 Z 向，斜向和偏心基准轴另需原生样件。离线测试覆盖偏心旋转、双种子、身份冲突、释放异常、外来选择、旧戳和错误回执。CLI 与 MCP 的模拟传输不计原生验收。

## Windows SDK 实测记录

在 Windows 简体中文 SOLIDWORKS 33.5.0 上，批次 151 的六个阶段分别使用独立 CAD 进程。六份部署包中各 376 个 `src/swcli` 文件及对应验收脚本均与 `c35d16541b001315c9374013a1720f1d5f11b905` 逐字节一致。复核了六份原始 ZIP 的 CRC、文件摘要、五轮 SDK 的 65 对请求与响应，以及四次阵列操作的回执契约。

| 定轴与开关 | SDK 创建更新戳 | 独立 SDK 核验更新戳 | 单实体体积变化（mm³） |
| --- | --- | --- | --- |
| 外圆柱面，几何体阵列开启 | 146 → 170 | 170 → 172 | 16903.33927263988 → 16535.77293216988 |
| 已有 RefAxis，几何体阵列关闭 | 167 → 192 | 192 → 194 | 16903.33927263988 → 16535.77293216988 |

两组圆盘半径 30 mm、厚度 6 mm，盘心与阵列轴在低端面的交点均为 (2, 1, 0) mm。两个贯穿切除的中心分别为 (13, 4, 0) 和 (−2, 21, 0) mm，半径分别为 1 和 1.5 mm。每组各提交一次 `feature.radial-pattern`，强制重建成功，诊断无问题且未截断。两组均从 5 面变为 17 面。创建和重开的回执都核对了 7 个位置、14 个孔、定义选项、轴与种子身份及选择释放，另用 `entity.list` 和 `document.measure` 复核孔位、孔径、单实体和体积。

第一组从空白零件起全程使用公开 SDK。第二组由 SDK 建立双种子盘，私有制样脚本在其副本上调用一次 `InsertAxis2`，返回成功，轴上点为 (2, 1, 6) mm，方向 (0, 0, −1)。随后由新宿主通过公开 SDK 枚举该基准轴、创建阵列并另存。**基准轴创建仅有私有制样证据**。原盘和带轴零件 SHA-256 分别为 `36256457c40a8c031258b757e92f3f51a548fbaa35085092b22dff1f4ebb0e9d` 和 `504ffcf84745d45bd1b3d7e1f3d7df34158a26418509dd9e908f2586019b5165`。

两组另存结果均为成功，错误和警告均为零。各用新宿主以已解析、实际只读模式打开同字节副本。在新会话重新发现轴、种子和阵列后各调用一次 `feature.verify-radial-pattern`。两次均返回 `attempted=false`、`creation_returned=false`、`selection_access_attempted=true`、`may_have_changed=true`。文档保持 `modified=false`，体积和文件摘要不变。六轮业务完成、文档清空，任务与所持 CAD 进程退出码均为 0。五轮 SDK 的停止请求均成功，记录的 worker 均退出 0。

| 保存件 | 写后与独立重开后 SHA-256 |
| --- | --- |
| 外圆柱面 | `72ff3d8a443aa10451c38d735a882c1ec30f127d2fb5d953b1ca53ea14346311` |
| RefAxis | `ff8e9b88b8b97429535a9dbbec5237a8edab6a405d33cd272a15badea7b4bf3c` |

### 限制与后续风险

- 两条轴均与盘同轴且平行于全局 Z。模型原点偏移不证明盘心与阵列轴相互偏离。还需独立验证偏心轴、斜向盘和近相切布局。两组同时改变了定轴对象和开关，未覆盖另两种交叉组合。
- 读回核对的是当前文件内重新注册的对象及其定义关系。未传递创建进程的持久引用，无法据此判断跨进程原引用是否仍可解析。访问选择后应采用返回的新更新戳和新实体句柄。
- 两轮均为正向样件。更多种子、上限规模、失败后的选择恢复，以及 CLI/MCP 真实进程仍待原生专项。

### 原始归档索引

| 阶段 | ZIP SHA-256 |
| --- | --- |
| patternw1511 | `0a838adbee51acef99529f5bc9daee862c0f593fb7e6c7181aaa6bf605bcd9cb` |
| patternr1512 | `f891c37ee0134c118421905fbe5e766a8a52f2b1d8b272fe836206fd44d8f5c8` |
| stock1513 | `720a82b96b808e2db527e4588971cb5e55b496035d9f3f07084db74d456dff2e` |
| directaxis1514 | `f0e58a445b8299a253695632b5d04565692483648a047a82d15bf1d458de5717` |
| axisw1515 | `311638a2343f3684c4ff1ef09658add1f6a26dc534aa7f21266ca4a9af156f19` |
| axisr1516 | `e16bac151f57003980b8aa484653469dfc739f12e704b5c3f5595eb206b5692e` |


## 公开 SDK 保留孔实测

Windows SOLIDWORKS 2025 SP5，`47796910`。用外圆柱面定轴，开启几何体阵列，三个贯穿孔中指定两个种子和一个保留孔。每个种子共 7 个位置，得到 14 个阵列孔。中心孔仍位于 (2, 1, 0) mm，半径 2 mm。保存后新 CAD 进程只读重开，重新登记并核对轴、种子、保留孔和阵列定义，实测体积 16460.374708 mm³。没有把中心孔重复计算为阵列孔。

写入和读回均正常退出，保存件 SHA-256 为 `7b80cb8c7fcd90bdc3d1aa32ab5108c92982bee3f9d7706a7b32b809521f0e96`。归档分别为 `fc559f52cc2ba027c6b261d4d04bd97ee421cfc868d4c5226bc550970e16a5ac` 和 `49566e17936ff9af26eb73cd98dd963888325a65c8f2fffd5ace5817e72f55b0`。本次没有验证放样、圆角和移动面混合种子，也没有验证参数方程驱动。

## 显式创建混合阵列（开发版）

在单独打开一个已保存、干净且可写的单配置圆盘零件的隐藏实例中，先用 `feature list --simple-holes` 找到唯一原生简单孔。将其与 1–7 个单向贯穿 Cut 一起传给 `--seed-id`，再用 `--simple-hole-id` 明确指出其中的简单孔。必须用外圆柱面定轴、开启几何体阵列，不能指定保留孔。普通创建省略新参数，仍只接受贯穿 Cut。

```sh
swcli feature radial-pattern --axis-id "$outer" --seed-id "$cut1" --seed-id "$cut2" \
  --seed-id "$hole" --simple-hole-id "$hole" --geometry-pattern on --total-instances 7 \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

SDK 和 MCP 传入 `seed_ids=[cut1, cut2, hole]`、`simple_hole_id=hole`。成功时回执顶层回显 `simple_hole_id`，`verification.simple_hole` 记录同一特征 ID、实测直径、唯一作用实体数量和释放状态。重开核验沿用原有接口，所有种子放入 `seed_ids`，不传创建专用的 `simple_hole_id`。

创建前先核对全部种子、孔壁、孔位及预测几何，再通过选择访问核对简单孔的显式单实体作用范围。释放可能使面 ID 失效，因此用原持久引用重新解析外圆柱面，复核完整几何、租约、更新戳和选择状态后才调用一次创建。创建与强制重建后必须在写前访问所返回的戳基础上再次推进。读回阵列定义后再次访问孔作用范围，要求两次孔定义一致，所有孔位和体积通过验证。

写前访问失败也可能返回 `mutation.selection_access_attempted=true`、`may_have_changed=true` 且 `attempted=false`。这时未调用阵列创建，仍需重新观察文档。操作不自动保存或重试。

### 公开 SDK 混合创建及重开

在 Windows SOLIDWORKS 2025 SP5，以 `769c1b87` 的 SDK 操作已保存圆盘的隔离副本。两个贯穿切除与一个 Ø6 mm 简单孔，整周 7 个位置，几何体阵列开启。写前与写后都核对简单孔显式指向唯一实体。创建一次，更新戳 150 → 179，显式保存。独立进程实际只读重开后重新登记特征，核对三项种子、外圆柱面轴及全部 21 孔的中心与半径，体积均约 15348.250909 mm³。只读选择访问使戳 179 → 183，文件摘要不变。两个进程均正常退出。此处 CLI 和 MCP 仅有离线测试。

- 保存件 SHA-256 为 `e4bbd76c5afa757bec47d5075284ee00dbede8bde19a24e6e512724e4544488d`。
- 创建 vdmixed23401 归档 SHA-256 为 `434cb7613a1b83872a49be1f0c45c8079d15793396d23ac9b7bc9996752dddae`。
- 核验 vdmixed23411 归档 SHA-256 为 `bde46928f0c24c94d7aebf91e3b2eb9378d6500825525b4c77e6fa9145bd76fa`。

## 混合特征种子私有试验

`scripts/ci/probe_mixed_pattern.py` 的 `run(app, mode, path, record)` 仅供独占受监督的 Windows 33.5.0 隐藏实例验证原生行为。该轮私有试验时，公开创建只接受贯穿 Cut。调用方须在每个阶段使用全新进程及新目录，先验证来源、文件摘要和副本隔离。不得传入用户模型。脚本不负责启动宿主或重试。

1. 制样方在批次 151 的双切除圆盘副本上另建一个原生 SketchHole。圆盘中心 (2, 1, 0) mm，厚度 6 mm，半径 30 mm。保留原有两个贯穿切除，新增孔中心 (7, −4, 0) mm、直径 6 mm、贯穿全部，作用范围须能核对到唯一实体。
2. `write` 打开制样文件的可写副本，验证三项输入和面归属。选外圆柱面和三个特征，仅尝试一次整周阵列，含种子共 7 个位置，几何体阵列开启。强制重建后读取定义、释放选择，再核对单孔作用范围、三种子、轴及完整几何。仅当全部通过才在该副本原位 Save3。
3. `read` 在独立宿主以实际只读方式打开上一步结果的同字节副本。在当前文档重新定位对象并核验，不创建、不重建、不保存。定义访问可能推进更新戳。要求保持干净，关闭后摘要不变。

独立极坐标计算核对全部 21 孔的中心和半径，体积应为 π × (900 − 7 × (1 + 2.25 + 9)) × 6 mm³。原生定义必须恰含三个不同种子、正确外圆柱面、等距整周、无跳过。首错即停止，保留创建尝试、选择访问和释放记录。只有目标文档关闭且文件摘要复核后才输出最终 proof。此处描述的是试验设计，不能作为 SDK、CLI 或 MCP 实测结果。

## 已有混合阵列的公开核验

`feature list --simple-holes`（SDK `client.feature.list(simple_holes=True, ...)`）仅登记原生 `SketchHole`。返回 `scope=part-simple-holes` 和 `kind=simple-hole`，不含异形孔向导或 ICE 包装特征。此选项与其他特征族互斥。默认列表仍只枚举拉伸特征，登记本身不验证孔定义或授予编辑权。

`feature verify-radial-pattern` 允许在一个已保存、干净、实际只读的单配置零件上，核验一个 SketchHole 和 1–7 个贯穿 Cut 组成的既有整周阵列。要求隐藏实例只打开此件，选区为空。阵列须为末项，使用外圆柱面定轴、几何体阵列开启、不带保留孔。位置数 2–60，所有孔合计不超过 60。

1. 在同一文档和会话，以默认列表、`--simple-holes` 和 `--circular-patterns` 分别取得贯穿切除、简单孔及阵列 ID。用 `entity list` 确认外圆柱面 ID。
2. 持有效文档租约和当前更新戳，传入阵列 ID、`--axis-id`、全部 `--seed-id`（包括简单孔）、`--geometry-pattern on` 和 `--total-instances`。SDK 参数为 `feature_id`、`axis_id`、`seed_ids`、`geometry_pattern=True` 和 `total_instances`。
3. 成功时 `verification.simple_hole` 给出 `feature_id`、`diameter_mm`、`scope_body_count=1` 与 `released=true`。直径须与该种子对应的圆柱面一致。作用范围要求显式指定唯一实体，访问前后被动计数 −1，访问中计数 1 并双向匹配实体身份。自动范围、未能释放选择访问或几何不符均拒绝。

核验不创建、不重建、不保存。阵列定义和孔定义都要临时访问选择，可能推进更新戳并使旧实体 ID 失效。按返回戳重新枚举实体。现有简单孔专用操作仍按原 6 mm 合同核验。

### 混合种子实测

SOLIDWORKS 2025 SP5。首次制样在创建简单孔后的选择校验停止，未保存。新副本实测选中对象从入口面变为刚返回的唯一 SketchHole（类型 22，双向身份相同）。`e7aab30f` 私有脚本按上述步骤创建、保存，再用独立进程只读重开，三种子和 21 个孔均通过。

`78230374` 的公开 SDK 在另一独立宿主中只读打开同字节副本。核对三项种子、轴、7 个位置和全部孔，简单孔直径 6 mm，作用范围为唯一实体。更新戳 179 → 183，文档保持干净。首次离线校验未识别释放访问的嵌套跟踪。对原记录按调用序列复核，外层 1259 包含内层 1260，均有完整开始和结束记录。没有重复执行。保存件 SHA-256 为 `3087322964cbeaa7de898cc404d079ed213cf863167474df5c158bd595c31482`，重开前后不变。

| 归档 | SHA-256 |
|---|---|
| 制样首错 vdmake23320 | `e6813b0e2f7758284cb979cdeb03bd080783a5e02280eee924a07c350fa86294` |
| 制样 vdmake23321 | `a6433435181dde20afb6a7e116d4abf48bef967a0b0bd9808eab95e97c6acbe6` |
| 私有创建 vdmix23305 | `e1d14fb13fcf8b90929f3a550b225c1ce9df793723d2ae240ef147fb0b349746` |
| 私有重开 vdmix23315 | `e3366004baefef8e88ad79a2143c40a7357dcf15ff534f807593d78182b21b86` |
| SDK 核验 vdverify23322 | `92563ecdf0bc08ada3eb8c1c63f912f0f768309e3cbb5979213662abc143447a` |

## 显式指定贯穿孔及其孔口倒角（开发版）

创建和核验均用 `feature list` 取得要重复的一个或两个贯穿 Cut，用 `feature list --chamfers` 取得该孔的倒角。每个 Cut 用一次 `--seed-id`，倒角单独用 `--chamfer-id`。其余贯穿 Cut 必须逐个列为保留孔。

```sh
swcli feature radial-pattern --axis-id "$outer" --seed-id "$cut" --chamfer-id "$bevel" \
  --stationary-id "$fixed" --total-instances 7 --geometry-pattern on \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

SDK 和 MCP 分别通过上述创建与核验入口传入 `seed_ids=[cut]`、`chamfer_id=bevel`、`axis_id=outer`、`geometry_pattern=True`、`total_instances`。保留孔按需传 `stationary_ids`，核验已有阵列另传 `feature_id`。倒角不计作第二个孔，不能与简单孔混用。不得将倒角 ID 放到 `seed_ids` 中。

如果原保留孔也要重复，改为传两个种子，并明确指定倒角属于哪个 Cut。单个 Cut 沿用上面的参数，不传 `--chamfer-cut-id`。

```sh
swcli feature radial-pattern --axis-id "$outer" --seed-id "$plain" --seed-id "$cut" \
  --chamfer-id "$bevel" --chamfer-cut-id "$cut" --total-instances 7 --geometry-pattern on \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

SDK 和 MCP 在创建与核验时都传 `seed_ids=[plain, cut]`、`chamfer_id=bevel`、`chamfer_cut_id=cut`。交换两个切除的输入顺序不改变倒角归属。第二个孔组仍须是全深圆柱孔。预测时同时检查两组所有位置，防止扩大的孔口碰到另一组孔。例中应有 14 个孔、7 个锥面。回执顶层 `chamfer_cut_id` 和 `verification.chamfer.cut_id` 必须一致。双 Cut 路径的 CLI、MCP 只作离线验证。

- 限一个隐藏实例内的单个已保存、干净、单配置圆盘零件，创建要求可写，核验要求只读。圆盘轴平行全局 Z，选择外圆柱面。孔口位于 Z 较高的一端。阵列含种子共 N 个位置，保留孔数 S 不超过 8，一个 Cut 时完整面数为 3 + 2N + S，两个 Cut 时为 3 + 3N + S，总面数不超过 64。
- 创建前倒角必须是末项，核验时唯一圆周阵列必须是末项。原生倒角须为距离–距离模式，`EqualDistance=false`，无切线传播，恰有一条目标边，无面或环目标。临时访问定义，逐侧核实实际距离相等，且原边双向匹配该 Cut 的上端完整圆边。释放后用原持久引用重新核对轴并刷新写前几何。选择访问即使发生在创建前也可能推进更新戳。
- 按扩大的孔口半径检查间距，拒绝与外壁、其他孔口或保留孔相交、相切的方案。验证全部孔壁、锥面、端面及其完整圆边归属。若原孔半径为 r、单侧倒角距离为 d，每个位置比普通圆柱孔多去除 πd²(r + d/3) mm³。
- 回执的 `verification.chamfer` 包含倒角和原孔 ID、距离、释放结果及各位置的锥面面积和上端圆心。普通 `holes` 仍给出下端圆心与原始孔半径。创建不自动保存，独立重开需重新登记所有对象。CLI 与 MCP 经过离线测试，SDK 实测见下。

## 贯穿孔与依赖该孔的倒角（私有试验）

`scripts/ci/probe_rim_pattern_235.py` 仅用于受监督的 Windows 33.5.0 隐藏实例。调用方在每个阶段核验来源和摘要，独占新进程，传入合成件独立副本。入口为 `run(app, mode, path, record)`。该轮验证仅使用私有脚本。

1. `seed` 使用 stock1513 原双孔盘（SHA-256 `36256457c40a8c031258b757e92f3f51a548fbaa35085092b22dff1f4ebb0e9d`），在 (−2, 21, 6) mm、半径 1.5 mm 的孔口单次尝试 0.5 mm 双等距倒角。要求关闭切线传播，唯一目标边与原孔壁在选择访问时的边双向匹配。核对锥面归属和上下完整圆边后保存。
2. `write` 重新核对倒角和贯穿切除的关系，选择圆盘外圆柱面、该切除及该倒角，开启几何体阵列，尝试一次 7 位置整周阵列。只在重建、原生定义访问、释放和几何检查全部通过后保存。原生返回空、丢失依赖或少一项种子均拒绝，不切换模式重试。
3. `read` 在独立只读副本重新核对阵列轴、两项种子、倒角原边、单实体全部 18 面及所有孔位置。每个锥面面积应为 3.5π/√2 mm²，半径 1 mm 的孔仍在 (13, 4) mm。带倒角孔数为 n 时体积应为 π × (6 × (899 − 2.25n) − 5n/12) mm³。关闭后文件摘要不变。

此流程的目标是检验相互依赖的特征能否作为一组种子。离线测试覆盖几何、错归属、同位异边、第二侧距离不符及释放路径。实机结果另记。

### 切除与倒角的组合实测

在 SOLIDWORKS 2025 SP5 上使用 `db46c749` 的私有脚本完成上述三阶段。孔口倒角与其依赖的贯穿切除可以在本合成件上共同参与几何体阵列。独立只读重开后核对两种子、外圆柱面轴、倒角原边、7 个锥面、保留孔、18 面及体积。三次 CAD 及任务均正常退出，保存件 SHA-256 保持 `334e619b023440b1656bbc7bd7ff4222cd48acf729db2a4a86616703b09631b1`。未验证关闭几何体阵列、其他边集或跨配置写入。

| 归档 | SHA-256 |
|---|---|
| 制样 vdmixed23500 | `52bec4fe5bf3167b6b4094a48dfc472e21edff322067c3b3b10814e604906a82` |
| 创建 vdmixed23501 | `a64609556b40e6971355c0bf79d59fe5c8299ca17b49e6dc86c18ddcb9332688` |
| 重开 vdmixed23511 | `27b3b926a9a32a2f2a48cba7ef41fd2ab8aa9a5c5d9b3b239acd3f423e84b6aa` |

### 公开 SDK 倒角组合阵列

开发版 `41fe0eef` 在合成件副本上调用公开 SDK 创建并显式保存，独立进程只读重开后重新登记对象并调用核验入口。7 个等距倒角孔、1 个保留孔、18 个面及体积 16639.707289 mm³ 一致。两轮 CAD 与监督任务退出 0。

- 创建 vdmixed23601 SHA-256 `3f24c7ec6df4d9e19b02586a30da3ba0cc4d140da30d281cdc0c0c6e2e64bc30`
- 重开 vdmixed23611 SHA-256 `744dc88c11a66e2683d96cd4609617d86c5e1f1dfc559e4e9dd9988e945d04b1`

### 双切除与一个关联倒角

开发版 `0b0ce2d8` 用 23500 双孔圆盘的新副本实测，公开 SDK 创建及保存后在独立宿主只读重开，重新登记两个贯穿切除、倒角和外圆柱面轴并调用核验。7 个位置共 14 个孔、7 个锥面，总计 24 面。倒角只跟随指定的切除，另一个孔组保持全深。创建和重开体积均为 16526.609954 mm³（取六位小数）。两轮正常退出。

- 创建 vdmixed23701 SHA-256 `d094e9d4fde22f4d27705063291bf45759ed708aa3476ba0e1806896176547de`
- 重开 vdmixed23711 SHA-256 `927b05d4d587827a18fd43a377e8f07671d38961b448ae6be73e80cb5fe93c92`

## 贯穿切除与关联孔口圆角

使用 `feature list --fillets` 取得原孔口圆角 ID。创建和核验时将贯穿切除与圆角分别传入，另列所有原位保留的贯穿孔。

```sh
swcli feature radial-pattern --axis-id "$outer" --seed-id "$cut" --fillet-id "$fillet" \
  --stationary-id "$fixed" --total-instances 7 --geometry-pattern on \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

SDK 和 MCP 使用 `seed_ids=[cut]`、`fillet_id=fillet`、`axis_id=outer`、`geometry_pattern=True`、`total_instances`。保留孔按需传 `stationary_ids`。独立只读重开后重新登记所有对象，用 `feature.verify-radial-pattern` 另传 `feature_id`。

限单件隐藏、已保存且干净的单配置 Z 向圆盘，外圆柱面定轴，创建要求可写，核验要求只读。圆角须为作用于单个贯穿 Cut 上端原圆边的恒定半径圆弧，关闭切线传播。暂不组合简单孔、倒角、第二个移动切除或其他边。含种子共 N 个位置，保留孔数 S 不超过 8，总面数 3 + 2N + S 不超过 64。

写前核对圆角定义、原边归属及孔口间距，访问释放后重新核对轴与模型状态。阵列定义必须同时指向原切除与原圆角。每个圆环面都须通过原生曲面类型、轴心、主半径、管半径、完整圆边与面积核对。设原孔半径为 r、圆角半径为 d，圆环面主半径 R = r + d，每孔比同径圆柱孔多去除 2πd²[R(1 − π/4) − d/6] mm³，圆环面面积为 2πd(Rπ/2 − d) mm²。

回执的 `verification.fillet` 返回 `feature_id`、`cut_id`、`radius_mm`、`released` 与 `rounds`。各项记录上端圆心和圆环面面积。临时访问可能推进更新戳，失败后按回执重新观察，不自动重试或保存。当前公开路径已做离线验证，实机结果另记。

### 贯穿切除与孔口圆角

开发版 `d978c980` 在 Windows SOLIDWORKS 2025 SP5 通过公开 SDK 创建及独立只读重开核验。
对保存且干净的单圆盘使用外圆柱面定轴、开启几何体阵列。在 `seed_ids` 中给出一个贯穿
切除，另传 `fillet_id` 指定该孔上缘的恒定半径圆角，`stationary_ids` 中的另一切除保持原位。
本次验证 7 个等距孔及对应的 7 个 R0.5 mm 圆环面，逐个核对位置、面积和边界，实体体积
16645.067225 mm³。核验时同时访问并释放阵列及圆角定义，更新戳 177 → 181，文件摘要不变。

创建归档 `723dcaf8`，重开归档 `ef0974e0`，保存件 SHA-256
`9323db84d684168f4686a600800479c88cdf880ca18e48c44083302f33b36e82`。
未开放变半径、任意空间边、多圆角或与倒角混合的种子组合。

### 孔口圆角和倒角混合阵列

对已有两个独立贯穿切除的圆盘，指定外圆柱面为轴，启用几何体阵列。
把两条切除放入 `seed_ids`，另传 `chamfer_id`、`fillet_id` 和
`chamfer_cut_id`。最后一项标明倒角所属的切除，圆角须属于另一条切除。
两组扩口一起检查间距与外缘余量。每个孔口的原生边归属、阵列种子、端面、
锥面、圆环面和体积均需吻合。沿用最多 64 面限制。单孔同时倒角和圆角、
变半径和任意多边组合超出当前范围。

Windows SOLIDWORKS 2025 SP5，开发提交 `90a413f5`。公开 SDK 创建并保存，
独立进程只读重开并通过 `feature.verify-radial-pattern` 核验。整周 7 个位置、
14 孔、7 个 C0.5 倒角和 7 个 R0.5 圆角，共 31 面。重开体积 16525.555804 mm³。
写入、只读归档分别为 `0c189730`、`0d3e12d7`，保存件 SHA-256
`73b6dba263fb16610db7748f5b320e6278d872e08ee5bfc65e896952e3bd6580`。

## 显式指定孔口所属切除

开发版支持在 1–8 个贯穿切除种子中指定上缘倒角、恒半径圆角各一个。
`chamfer_id` 与 `fillet_id` 指向处理特征，`chamfer_cut_id` 与 `fillet_cut_id`
指向各自所属的不同切除。一个种子可省略归属。双种子带两种处理时仍可仅指定倒角所属切除。
其他普通切除可以随动，也可单列为 `stationary_ids` 保持不动。要求独占隐藏会话、
干净已保存的 Z 轴圆盘、外圆柱面定轴、几何体阵列开启，总面数最多 64。
不能混入简单孔特征，不能把同一孔同时指定给两种处理。

Windows 2025 SP5，开发提交 `163a2f88`。公开 SDK 将普通、倒角、圆角三个贯穿切除
及两个孔口特征阵列到五个位置，独立只读重开核对共 15 个孔、5 个锥面、5 个圆环面、
28 个面，体积 16590.678518 mm³。保存件摘要前缀 `457b141f`，
两阶段归档 `1e646f87…`、`d7b2508e…`。原生实测仅覆盖此三种子组合。
制样曾因更新戳未前进、生成器取末项和仅检查 ICE 名称停止，后续新件核对实际树、底层 Cut 和几何后通过。

## 非圆贯穿切除与放样切除共同阵列

**内部原生试验。** 公开 `feature.radial-pattern` 仍要求已支持的圆孔几何。
`windows_pattern_witness.observe` 接收已核对的特征、目标实体、轴及每个种子的分组壁点。
每壁 1–4 点，单位 mm。多实体必须显式给出目标。写前核对每组见证与种子原生面集合一一对应，
写后把种子的命中点与法向绕轴旋转，逐实例核对实际裁剪面、面积及阵列归属。
返回未被见证覆盖的阵列面索引，索引只在当次观测内有效。调用者仍需核对原生阵列定义、作用范围及开口。
有限见证不能保证整片曲面重合。

开发提交 `a048ab15`，Windows 2025 SP5，使用两个独立实体。目标为沿 Y 轴的 Ø10 × 30 mm 圆柱，
已有三矩形截面、双引导线的放样切除。在 x = 3.9 mm 处另建 0.50 × 0.70 mm 矩形贯穿切除。
两个特征共同做整周四等分，保留远处 Ø4 × 15 mm 对照圆柱。

- 原生写入归档 `0b3cc304…`。两个种子各 4 个壁面，另外三处共 24 个复制壁。
  在 y = 7.5 和 15 mm 两处逐壁核验。`CirPattern.GetFaces` 恰为这 24 面，没有额外面。
- 目标体 35 面，体积 2162.994490 mm³，与 750π − 4 × (37.8 + 10.5) 相符。
  对照体体积 188.495559 mm³，保存件 SHA-256 前缀 `e9cf2589`。
- 独立原生只读重开归档 `e0972363…`。使用同字节副本重新定位两种子与阵列，
  重读定义及目标体壁面，源和副本 SHA-256 均未变化。两阶段自然退出。
  任意轮廓旋转后是否相交仍需写前判定，不能套用圆心距检查。
