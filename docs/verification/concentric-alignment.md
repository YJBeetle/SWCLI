# 反向同心配合的创建与只读核验

只读核验使用 `assembly.mates.list`。Windows SOLIDWORKS 2025 SP5 中，活动装配和引用零件应已保存、干净、单配置、实际只读。仅当装配中唯一的配合是未锁定旋转的反向同心，并且固定和浮动实例引用同一零件的唯一圆柱面时，列表才允许返回该反向同心项。零件仍需满足完整目标面枚举的限制。修改、删除和压缩入口不支持反向同心。创建入口的范围和验证状态见文末。

- MateGroup 和两个组件的 GetMates 都须返回相同的类型、方向和装配上下文端点。方向由原生 Alignment 给出。对两个实例的源文档和圆柱面分别做双向 IsSame，单靠名称、索引或几何一致无法证明身份。
- 以各实例的 Transform2 旋转源面轴向，在装配坐标系验证有符号点积和轴线径向间距。反向要求点积在 −1 的 1e−8 范围内，径向间距不超过 1e−5 mm。轴向平移不影响同心。不同来源的曲面可能有不同的参数化方向，不在此范围内。
- CLI 使用 `assembly mates list --document DOC --if-update-stamp STAMP --json`，SDK 使用 `client.assembly.mates.list(document_id=doc, expected_update_stamp=stamp)`。MCP 的 `execute` 使用操作 `assembly.mates.list` 和空参数。已有租约时各入口需带同一租约。返回的配合 ID 仅属于当前快照。

[早期私有试验](public-modeling-sheets-2026-12-12.md)做过同一进程内的重开。下面的独立进程和公开 SDK 已实测。CLI 和 MCP 只做了离线回执检查。离线覆盖包含 COM 替身、旧引用错误解析、几何和姿态反例、CLI/SDK/MCP 回执及可写路径拒绝。

## 1. 制样并保留最初引用

在独占、已登录的 Windows 桌面中使用精确候选 wheel 和 pywin32，保留仓库的 `scripts/ci` 目录结构。以下所有路径由监督者提供。SLDWORKS.exe 同目录应有 swconst.tlb 和 sldworks.tlb。每次使用新的输出目录，先确认没有既有 CAD 实例。示例使用 PowerShell。

```powershell
python -IB scripts/ci/verify-concentric-alignment.py --generate --output $writer --cad-image $exe
```

[制样入口](../../scripts/ci/verify-concentric-alignment.py)沿用独占进程监督。使用一件半径 4 mm、长 10 mm 的新圆柱，分别新建同向和反向两份装配，每份只调用一次 CreateMate，明确禁止旋转锁定。制样调用的是内部原生接口。保存后、首次关闭前，从 CreateMate 返回的特征和两个原始装配面取得持久引用，当场解析并确认身份。随后关闭重开、检查原始引用、再次只读重开，比较端点、姿态及几何。每个样件都跑过期更新戳、交换实例两个拒绝对照。

必须先核对 `report.json`、`exit.json`、原生调用和外层进程退出。脚本仅在内部监督成功、CAD 退出 0 且没有清场错误后生成 `alignment-manifest.json` 并打印 `manifest_sha256=...`。监督者独立核对摘要并将其作为下两步的 `$digest`。保留原路径和全部原件。`saved-references.json` 仅供本次隔离试验使用，不能作为公开令牌或提交到仓库。

## 2. 独立原生只读重开

```powershell
python -IB scripts/ci/verify-concentric-alignment.py --reopen $writer --manifest-sha256 $digest --output $reader --cad-image $exe
```

[原生读回](../../scripts/ci/gate_support/concentric_alignment.py)先验证固定的文件清单和摘要，并要求 CAD PID 与写端不同。以实际 resolved、只读、非 view-only 模式重开同路径的三份文件。每份装配都用写端原持久引用解析，要求返回状态 0、原配合身份一致、两张面各自双向匹配且不匹配另一实例。允许本轮重新采集的引用编码发生变化。再单独运行产品宿主的列表观察，核对原始端点、配合名、方向、配置和完整位姿。输出 `aligned-reader.json` 和 `anti-aligned-reader.json`。两份记录均需检查旧引用、过期戳和交换实例的结果。

## 3. 公开 SDK 在独立宿主上的读回

第 2、3 步各自依赖第 1 步。再次启动独占的新 daemon 和 CAD，监督者应核准进程身份，记录本机回环地址及 CAD PID，在 Python 搜索路径中加入受信任的 `scripts/ci`，提供逐条持久化 `record(**event)`。调用[公开 SDK 入口](../../scripts/ci/verify_concentric_sdk.py)。

```python
from verify_concentric_sdk import run

frames = run(endpoint, record, cad_pid=owned_pid, writer_root=writer,
             manifest_sha256=digest)
```

每份装配先以错误更新戳调用列表，应收到 DocumentUpdateConflict 且无配合清单。用当前戳读取列表和完整面清单，根据固定及浮动姿态重新计算有符号点积和径向间距，验证同向 +1、反向 −1。核对实际打开状态、来源、名称、端点、更新戳、关闭后的空目录和磁盘摘要。无配合创建、保存和修改请求。此步骤不把原生引用传入 SDK。跨进程原生引用证据来自第 2 步。

监督者分别保留每轮的首错、清场错误、原始回执、CAD 和外层任务退出码及任何强制清理。任何阶段失败都应保留原件并停在首错。公开 CLI 与 MCP 标准流的原生验证仍需另外运行。

## 4. 原生结果

Windows x64 SOLIDWORKS 2025 SP5，`a38a4a1e`。三个独立 CAD 进程依次制样、解析最初的配合和装配面引用、通过公开 SDK 读取。写端清单 SHA-256 为 `6802b264e6eb9d2b9ef89901bd5ddc916ca7e8284623a2291ee915983e0786e0`。两种方向的旧引用均按预期唯一解析，新实例与旧实例的位姿和端点相符。SDK 两次错误更新戳请求均拒绝，正确请求从面和姿态复算的有符号点积为 +1 和 −1，轴间距均为 0 mm。文件摘要未变。三个 CAD 进程及任务、SDK 工作进程均自然退出 0。

## 公开创建和原引用重开

下述公开 SDK 写入及独立重开已在 Windows 实测。上文的私有制样与公开只读核验单独保留。

在已保存、干净、可写的活动装配上取得租约，使用 `assembly mates targets` 获取当前快照。要求装配尚无配合，固定和浮动实例均来自同一个已保存、干净、只读的单配置零件。两端必须选择同一个唯一圆柱面，面索引取自各自的快照。反向同心不锁定旋转，省略方向时仍为正向。

```sh
swcli --session "$SESSION" assembly mates create concentric --alignment anti-aligned \
  --snapshot-id "$SNAPSHOT" --fixed-face-index "$INDEX" --floating-face-index "$INDEX" \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

SDK 用 `client.assembly.mates.create(kind="concentric", alignment="anti-aligned", ...)`，MCP 的 `execute` 用 `assembly.mates.create` 和相同参数。调用在一次提交后核验方向、轴线和配合端点。失败时检查 `mutation`，可能已写入时须先重读现场。成功不自动保存。保留返回的 `concentric_reference`，再显式保存并记录装配和源零件的 SHA-256。

在另一宿主按原路径只读打开原零件与装配，核对文件摘要并使用新会话的文档 ID 和更新戳。在 `assembly mates list` 上增加 `--concentric-reference "$REFERENCE_JSON"`，或给 SDK 的 `client.assembly.mates.list` 和 MCP 的 `assembly.mates.list` 传 `concentric_reference` 对象。该对象用于核对路径、配置、实例、配合名和两个变换，重新解析原配合特征及两端装配上下文面并与当前对象双向比较。它不授予写入权限，也不能替代文件摘要。

监督脚本为 `scripts/ci/verify_concentric_130.py`，同目录需有 `verify_mate_solve_sdk.py`。在两个独占、空闲的自有宿主分别调用 `run("write", endpoint, base, record)` 和 `run("read", endpoint, new_base, record)`。第一阶段用默认模板创建圆柱零件、两个实例和一个反向同心配合，显式保存并关闭。确认进程正常退出后，将经摘要核对的 `concentric.json` 原样复制到第二阶段的新目录，保留模型原路径。第二阶段只读复核原引用、姿态、轴线和文件摘要。监督者逐次保留 `record(**event)` 事件和退出状态。两阶段均不重试写入。

已有距离配合时必须使用[同向同心导向](mechanism-130.md)，指定反向会在创建配合草案之前拒绝。独立反向写入回执中的 `concentric_reference` 不提供可写快照或导向 ID。两项验收共享 `Trial.fixture(None)` 的默认模板处理，分别在空目录制样。

### 公开 SDK 实测结果

Windows 中文版 SOLIDWORKS 2025 SP5（33.5.0），开发提交 `5ed2550cded9798b63804623c68adcade6218665`，含反向同心实现 `2c76d2ae`。写、读两份部署包中的 378 个产品文件及相关验收脚本均与该合并提交逐字节一致。

公开 SDK 在空配合组中一次创建未锁定的反向同心配合。两个实例使用同一圆柱零件，固定件姿态不变，浮动件经求解调整。创建后更新戳为 146，显式保存无错误或警告。新进程只接收清单，按原路径以解析、只读方式打开零件和装配。列表核对原配合特征和两个装配上下文圆柱面的三条持久引用，两个实例变换与写端一致。创建及重开时轴向有符号点积均为 −1，径向间距均为 0 mm，重开后更新戳仍为 146。关闭后原件摘要不变。

写端 25 个、读端 9 个 SDK 请求均与响应 ID 对应。两阶段关闭后文档列表为空，业务完成，守护进程停止成功，CAD、工作进程和计划任务均自然退出 0。两份原始归档 CRC 通过。下表均为 SHA-256。

| 对象 | 摘要 |
| --- | --- |
| 写端归档 | `320f00a4bb36341b01a505793b2c827bca1ebb66033d588f13e637a94dbade58` |
| 读端归档 | `c4196318c66680634af815984b0ab03307d5f4cd01d7fe26bf6a7e5cda798978` |
| 原引用清单 | `2db75a832c911cc5b3c16e64cc17e52810e39543d44175f02441ed5fcb95f5bf` |
| 保存的装配 | `2a6a69f5a2577b8053a4613a27b507fa63c52492cd291217a734a48de4bfe2e3` |
| 源零件 | `4a1da3ed19f2fc267eaf4b751d411954865d365168f1da32d021be4cb95cb1f2` |

本次仅覆盖上述单一反向同心配合的公开 SDK 路径。未实测 CLI 或 MCP 写入、装配迁移后的引用解析、旋转自由度或反向同心驱动。

增加写入后的活动装配及租约检查后，另用一份新装配完成了创建、保存和独立重开。见[配合写入后重建前的目标复核](mechanism-130.md#配合写入后重建前的目标复核)。
