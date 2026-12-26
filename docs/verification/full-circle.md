# 整周等距圆周阵列

## 公开整周阵列（开发版）

`feature.full-circle-pattern` 用圆盘外圆柱面定轴，种子为唯一偏心轴向贯穿切除特征。限定单实体、单配置、端面垂直于指定的坐标轴，默认 Z。总实例数含种子，范围为 2 至 60，角距为 360° 除以总实例数。相邻孔相切、重叠或碰到盘边均拒绝。原 `feature.circular-pattern` 继续使用已登记的直边与原有三种角距组合。

先登记当前零件的种子特征和外壁面，取得文档租约与当前更新戳。孔壁不能作为外壁。以下为同一操作的两种调用方式，任选一种执行。

```sh
swcli feature full-circle-pattern "$seed" "$outer_face" --total-instances 20 \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

```python
reply = client.feature.full_circle_pattern(
    feature_id=seed, entity_id=outer_face, total_instances=20,
    document_id=doc, expected_update_stamp=stamp, lease_id=lease,
)
```

写入后核验定义、孔心、壁面积、端面积和体积。保存需显式调用。若结果不明或 `mutation.may_have_changed` 为真，先重新读取文档和特征，勿重复提交。三个客户端均检查请求、会话、文档、种子、轴及数量与回执一致。

### 公开 SDK 实测

在 Windows x64、SOLIDWORKS 2025 SP5 上使用 `c97887f8`，下表两组尺寸各创建并保存一次，更新戳均从 144 变为 166。先传孔壁作为轴，两件均拒绝。20 孔样件另请求 60 孔，因重叠拒绝。三次拒绝均未尝试创建，戳和体积不变。

两个保存件分别在独立原生进程中只读重开，按保存名称定位种子和阵列，重新采集外壁引用，核对定义、孔心、面数和体积。重开前后文件 SHA-256 一致。此处未验证创建前引用跨进程复用。首轮 20 孔读取脚本误判预期拒绝，在打开文件前停止，修正后只读复核原件。后续客户端校验使用两条成功与三条拒绝回执离线重放。CLI 和 MCP 只验证了请求转发与拒绝处理。

## 早期原生试验

[核验程序](../../scripts/ci/verify_full_circle.py) 由隔离驱动传入文档、种子、阵列、持久引用与预期尺寸。它不会自行启动 CAD 或修改阵列。实测采用 SOLIDWORKS 2025 SP5 x64，宿主代码与 `529724d3` 相同，核验程序与 `14d35a62` 相同。草图、拉伸和种子切除经进程内宿主操作，阵列经原生 COM 创建。未经过公开 CLI、SDK 或 MCP 阵列写入。

## 两个独立样件

在前视基准面创建厚 10 mm 的圆盘及偏心半径 1.5 mm 的贯穿孔。圆柱外壁标记为 1，单个切除种子标记为 4。创建前核对选中对象并采集外壁持久引用。使用 `CreateDefinition(5)` 和一次 `CreateFeature`，清除本次选择后执行强制重建。实测 `EqualSpacing=true`、`Spacing=2π`，`TotalInstances` 包含种子，未重复终点。

| 实例 | 轴心 XY（mm） | 盘半径（mm） | 种子 XY（mm） | 相邻角 | 面数 | 体积（mm³） |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 20 | (2, 1) | 30 | (26, 1) | 18° | 23 | 26860.617188 |
| 30 | (−3, 4) | 36 | (27, 4) | 12° | 33 | 38594.465749 |

两件均保存成功，错误与警告为零。各用独立新进程按只读、已解析模式打开同字节副本。创建后与重开后均核对单种子、无跳过、完整定义选项、轴和种子双向身份、选择访问释放、逐孔唯一位置、完整孔壁面积、两端面面积和单实体体积。圆周位置按容差逐项匹配，避免对称点排序误配。所有任务及 CAD 正常退出，四份原始归档 CRC 通过。

- 20 实例件及副本 SHA-256 为 `505df390157e551800e8cfcb358f5bb3319cefffc937eee880995a96516ddc53`。
- 30 实例件及副本 SHA-256 为 `484d3b6868e9066d26b7e6edd7c9f4911bdb3256b4fd61157bb2eb4aa9320ffb`。

## 身份与后续开放条件

早期 30 实例试验中，重新解析的圆柱面与创建前旧句柄双向 IsSame 均为 0，与定义中的轴双向均为 1。保存后在新进程中仍能用创建前的持久引用核对轴。几何相同和引用字节相同都不能单独证明身份。

任意轴和多种子尚待验证。

## 已有整周阵列原位改数（原生试验）

`1304d61b` 的 [edit_count](../../scripts/ci/verify_full_circle.py) 在 SOLIDWORKS 33.5.0 上验证以下两例。原件来自上述公开 SDK 创建，编辑只在同字节副本上执行。这两次改数均为原生试验。

| 实例数 | 面数 | 编辑前体积（mm³） | 保存重开体积（mm³） |
| --- | --- | ---: | ---: |
| 20 → 24 | 23 → 27 | 26860.617188 | 26577.873849 |
| 30 → 17 | 33 → 20 | 38594.465749 | 39513.381601 |

1. 核对完整盘体、旧孔位和目标间距，保存外圆柱面、切除种子、阵列三个对象的持久引用。访问选择后检查定义、种子与轴，确认没有跳过实例。
2. 仅设置一次 `TotalInstances`，复读暂存定义，核对等距、整周角和所有其他模式不变，再对原特征提交一次 `ModifyDefinition`。强制重建并检查原生错误和警告，重新核实三个对象身份、定义、全部孔心、壁面积、端面积和体积，显式保存。
3. 新进程只读打开保存件副本。在访问定义前及释放后，三条编辑前引用均解析成功，状态为 0，分别与当前外壁、种子、阵列双向 `IsSame=[1,1]`。文件摘要不变。四个 CAD 进程和任务均正常退出。

| 实例数 | 写入记录 SHA-256 | 只读重开记录 SHA-256 |
| --- | --- | --- |
| 20 → 24 | `ba7b769461cbf188b2be866ba27683490074deb5201cd133d08d6e1bc8c423e0` | `6eff6cc542348a41d234c2048a7f2a26f53a61107a3c6380ddb594f2d80810dc` |
| 30 → 17 | `27354f3d43c9c9617e07ff6277cda9f34a951332d4871c5aebd4f06975ac49f1` | `ebd9e58816cd5d8acdb4d3f8639e43600aa99ef1c128baf2f1bb4c07fe31821b` |

未覆盖任意轴、多种子或已有跳过项。

## 创建会话内改数（开发版）

使用 `feature.full-circle-pattern` 返回的阵列特征 ID。先显式保存基线，保持原创建会话、活动文档、租约及更新戳，确认文档未修改。新旧总数均包含种子，必须不同且在 2 至 60 之间。以下调用任选其一。

```sh
swcli feature set-circle-count "$pattern" --expected-instances 20 --total-instances 24 \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

```python
reply = client.feature.set_circle_count(
    feature_id=pattern, expected_instances=20, total_instances=24,
    document_id=doc, expected_update_stamp=stamp, lease_id=lease,
)
```

进入选择访问就消耗单次编辑资格。若失败，先读回文档和修改状态，避免自动重试。成功后刷新几何引用，按需显式保存。重开后无法复用编辑资格。

SOLIDWORKS 2025 SP5 x64、`8d836cd2` 公开 SDK 实测，旧值误填 19 与目标 60 导致孔相交均在访问选择前拒绝，更新戳保持 166。20→24 提交成功，戳变为 193。显式保存后由独立原生进程只读重开，实测 27 面、体积 26577.87384937 mm³，文件 SHA-256 保持 `489dd3a6a4ed26db44b6c464e20270370f0c235f954a1dbbf942f7f953461b5e`。CLI 和 MCP 仅验证参数转发。

## 重开后定位种子（只读原生试验）

在上述 24 孔保存件的只读副本上，直接从唯一 Cut 读取其生成面，与单实体 27 张当前面逐一双向比较。孔壁唯一匹配，轴心 (2, 1) mm，种子孔心 (26, 1) mm。按此基准复核全部孔位和体积。外壁、Cut、CirPattern 的持久引用在本次打开时重新采集，立即解析及重新枚举后解析都与目标双向匹配。全程未进入选择访问，戳保持 193，修改标志为假，文件摘要不变。

首轮驱动局部变量遮蔽状态读取函数，未完成核验，任务退出 1。修正后新副本通过，CAD 和任务正常退出。本次只证明该保存件能重新识别种子。当时未执行重开改数。

## 重开后改数（开发版）

重新打开已保存、干净、可写的单配置零件。仅支持标准模板下依次建立的圆盘、单向贯穿孔和整周阵列。取得当前租约和更新戳，独立核对输入文件的 SHA-256（64 位小写十六进制）。先列出阵列，将目标的 `feature_id` 赋给 `pattern`。列出成功只表示已登记对象，写入前还要核验原生特征树、种子孔壁、外圆柱轴、全部孔位及三条持久引用。

```sh
swcli --session reopened feature list --circular-patterns --document "$doc" --if-update-stamp "$stamp" --json
swcli --session reopened feature set-circle-count "$pattern" --expected-instances 24 --total-instances 17 \
  --reopen-sha256 "$sha" --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

SDK 用 `client.feature.list(circular_patterns=True, document_id=doc, expected_update_stamp=stamp)` 登记，再给上面的 `set_circle_count` 示例增加 `reopen_sha256=sha` 并填入实际数量。选择访问消耗当前文档的编辑机会。重新列出对象不会重置次数。成功后另行保存。

`f64a25e2` 在 SOLIDWORKS 2025 SP5 x64 上用公开 SDK 打开上述 24 孔保存件副本，先拒绝错误摘要及错误旧数量，再改成 17 孔并保存，重新登记后拒绝再次编辑。独立原生进程只读重开，核对定义、轴、种子、孔位、20 面及体积 27072.67469231 mm³。保存件与只读副本的 SHA-256 均保持 `27183507562160372123e49769e3f8ac5fde325b6fd785209df57b9130cd21ff`。CLI、MCP 仅验证转发和参数拒绝。

## 斜向种子与选区保护（开发版）

`feature.full-circle-pattern` 逐步追加轴面与种子，写入前再次核对顺序、标记和双向身份。原生调用后若选择已空则跳过清理。若仍有对象，只允许清理经验证的原选择、单独留下的已选轴面或种子，或与本次返回的阵列双向匹配的未标记对象。中途替换或混入其他对象时保留现场并报告失败。调用返回过特征时应先读回状态，避免自动重试。

首轮 `58ef5990` 收到阵列特征后发现选区数量改变，停止且未保存。监督器强制结束自有实例。该轮未记录剩余对象的身份。`f3066f6b` 在新件上通过公开 SDK 测试，盘轴 XY 为 (2, 1) mm，种子中心为 (−12.4, 20.2) mm，轨道半径 24 mm。20 孔显式保存后，错误旧值和孔重叠均拒绝，随后改为 24 孔并另行保存。中途换轴、外来对象和原生已消费选择均为离线负控。

独立原生进程只读重开后，定义、种子、外壁轴、24 个孔位及 27 面均通过，体积为 26577.87384937 mm³。保存件及副本的 SHA-256 均保持 `54f17eaa6b577a731916dd0122ddea1d531baa2b69c05f400cd1f8054e0a6d8c`。写入与重开进程均正常退出。此例改变了种子的方位，轴仍平行于 Z。

## 主轴选择（开发版）

创建与改数时选择相同主轴。该参数用于核对圆盘外壁和贯穿孔的方向，不能用它旋转模型。仅支持平行于坐标轴的圆柱，轴心允许偏离原点。

| 轴向 | CLI | SDK 和 MCP | 核验坐标（mm） |
| --- | --- | --- | --- |
| Z | 省略 | 省略 | XY，沿用原字段 |
| X | `--principal-axis x` | `principal_axis` 为 `x` | UV 对应 YZ |
| Y | `--principal-axis y` | `principal_axis` 为 `y` | UV 对应 ZX |

X 和 Y 的成功回执在顶层及 `verification` 中返回 `principal_axis`。从 `verification` 读取 `axis_uv_mm`、`seed_uv_mm`、`hole_centers_uv_mm`。Z 不传 `z` 或空值。

以下命令分别用于创建和独立重开后改数。两者之间须显式保存并按上文重新登记，后者使用重开后的文档、特征、租约和更新戳。

```sh
swcli feature full-circle-pattern "$seed" "$outer_face" --principal-axis x --total-instances 24 \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json

swcli --session reopened feature set-circle-count "$pattern" --principal-axis x \
  --expected-instances 24 --total-instances 17 --reopen-sha256 "$sha" \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

`3ee6a643` 在 SOLIDWORKS 2025 SP5 x64 上通过公开 SDK 分别创建 X、Y 向 20 孔阵列。轴心 UV 为 (2, 1) mm，种子为 (−12.4, 20.2) mm。两件均在同一租约中改为 24 孔并保存，再用新进程打开副本改为 17 孔并保存。错轴创建、错轴编辑、错误原数量、孔重叠、错误文件摘要和重复编辑均被拒绝。

每次改数保存后均由独立原生进程只读重开，核对定义、外壁、种子、全部孔位和体积。两轴的 24 孔件均为 27 面、26577.87384937 mm³，17 孔件均为 20 面、27072.67469231 mm³。文件摘要在只读核验前后保持一致。CLI、MCP 仅做离线传输和拒绝测试。

| 主轴 | 24 孔 SHA-256 | 17 孔 SHA-256 |
| --- | --- | --- |
| X | `e9f9e38fb2606ef654c533f154b7e3598f75fd5094fae4312f647192a0063886` | `4504ba2298281d7bec1c2ca41e42298dccfa80c926c2e1ad0749d0846c1826a4` |
| Y | `eb2df34126af1ae485e8933fae80ecd1a0b01d49c776082567c027e5d2486041` | `47eeb73c17231a64ec3f7d52d64a63a72939416a7446bc592c47d95faa35e930` |
