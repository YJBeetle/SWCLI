# 零件拓扑计数

开发分支的 `entity.counts` 只读当前配置，适用于 1 至 4 个实体且无曲面体的零件，包含隐藏实体。它不激活零件，不申请写租约。使用同一个文档 ID 和更新戳继续读取，避免在模型变化后沿用预检结果。

```shell
swcli entity counts --document "$DOC" --if-update-stamp "$STAMP" --json
```

```python
counts = client.entity.counts(document_id=doc_id, expected_update_stamp=stamp).require_result()
if counts["count_checks"]["list_faces"]:
    faces = client.entity.list(kind="face", document_id=doc_id, expected_update_stamp=stamp).require_result()
```

MCP 可用 `execute` 调用 `entity.counts`，参数对象为空，文档和更新戳在外层传入。

`bodies` 中的面数、边数按首次读取的实体顺序排列，位置仅在本次结果中有效。宿主再次读取实体，按原生身份双向核对归属和计数，不请求面或边数组，不分配几何句柄。计数漂移、身份不明或文档状态变化时拒绝返回部分计数。数量相等仍可能发生拓扑变化。

| `count_checks` 字段 | 判断条件 |
| --- | --- |
| `limit` | 默认完整枚举上限，当前为 64 |
| `list_faces` / `list_edges` | 单实体且对应数量为 1 至 64 |
| `surfaces` | 每个实体至少一个面，总面数不超过 64 |

这些字段只判断当前数量是否适合默认请求。调用方另设更小上限时需自行比较。实际查询仍会检查拓扑、状态和几何。开发版[体积差异](volume-diff.md#大件预检)单独检查每件 2048 面的上限，不使用 `count_checks.surfaces`。此处不判断装配扫描资格，也不提供分页。

## 原生验证

产品提交 `c7f8877a`，本地 wheel SHA-256 为 `5a69f6e9aee55b043fd204e2a8f05c8727cac26486830d612caec4a390dd4287`。Windows x64、SOLIDWORKS 2025 SP5，公开 SDK 在两个独立进程中完整解析并只读打开三份自建样件副本。

| 样件 | 实体 / 面 / 边 | 后续核对 | 更新戳 |
| --- | --- | --- | --- |
| [六孔支架](profile-extrusion.md#跨四象限六孔支架) | 1 / 12 / 24 | 面、边完整列表与计数一致 | 146 |
| 30 齿直边试件 | 1 / 62 / 180 | 面数符合默认限制，边列表拒绝并报告 `actual=180, limit=64` | 157 |
| 三截面放样双实体 | 2 / 7 / 6 | 两种单实体列表的数量判断均为假，`entity.surfaces` 实读分别为 3 面和 4 面 | 178 |

三件的源文件和副本摘要、更新戳、修改标志均未变化。两轮进程正常退出。CLI 验证参数解析，MCP 验证调用转发。745 面、1001 边的计数及不取回数组的检查使用[模拟对象](../../tests/test_multibody_references.py)，没有据此推断大模型实机耗时。

## 面分页

开发版 `entity.surface-page` 直接按原生顺序读取面，适合完整枚举超过 64 面的零件。需要同一会话、明确文档 ID 和更新戳。当前配置下允许 1 至 4 个实体（包括隐藏实体），不允许曲面体或进入草图编辑，总面数最多 16,384。完整枚举的上限不变。

```sh
swcli entity surface-page --document "$doc_id" --if-update-stamp "$stamp" --page-size 32 --surface-kind cylinder --json
swcli entity surface-page --document "$doc_id" --if-update-stamp "$stamp" --cursor "$next_cursor" --json
```

```python
context = dict(document_id=doc_id, expected_update_stamp=stamp)
params = dict(page_size=32, surface_kind="cylinder")
while True:
    page = client.entity.surface_page(**context, **params).require_result()
    for row in page["faces"]:
        print(row["body_index"], row["face_index"], row["face"]["surface_geometry"])
    if not page["has_more"]:
        break
    params = {"cursor": page["next_cursor"]}
```

- `page_size` 是每次访问的面数，默认为 32，范围 1 至 64。`surface_kind` 支持 `all`（默认）、`plane`、`cylinder`、`cone` 和 `unclassified`。先按页访问，再按类型返回几何。空页可能还有后续结果。
- `body_face_counts` 和 `total_face_count` 为未过滤的数量。`offset` 是本页之前已访问的面数，`visited_count` 包括未匹配的面。`body_index` 和体内的 `face_index` 从零开始，仅对这次遍历有效。页内返回近似面积与解析曲面参数，不提供编辑句柄。跨页结束也不能将位置当作持久引用。
- 未查询最近点时，续读只需 `cursor`，沿用首个请求的大小和过滤条件。每次取走一个续读凭据。每个打开的文档最多保留四条未完成遍历，超出时淘汰最早保留的一条。重启、关闭、另存改名、换配置、修改、更新戳变化或续读失败后应重新开始，不能拼接新旧页面。
- 宿主沿 [SOLIDWORKS 的逐面遍历接口](https://help.solidworks.com/2025/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IBody2~EnumFaces.html) 前进，核对实体身份、面数、归属、持久引用回读和跨页衔接。对原对象和解析出的对象都提取引用摘要，重复只用于拒绝。若同一面在两次读取中连解析后的引用表示也发生变化，摘要比较无法证明全局唯一性。每个实体结束时核对链尾和面数。单页成功不保证其余面的完整性，不能代替需要全量双向身份核验的写入检查。

### 分页最近点

在开发版的 `entity.surface-page` 加上 `points_mm`，可在完整面集超过 64 面时分批查询。每次传入 1 至 32 个零件模型坐标系下的 XYZ 点，单位 mm。每页只测量该页通过 `surface_kind` 筛选的面。CLI 使用 `--points-mm`，SDK 和 MCP 的 `execute` 均传 `points_mm`。先确认 daemon 的操作描述包含该参数。

```sh
swcli --session probe entity surface-page --document "$doc_id" --if-update-stamp "$stamp" \
  --page-size 64 --surface-kind cylinder --points-mm '[[5,0,5],[0,3,6]]' --json
swcli --session probe entity surface-page --document "$doc_id" --if-update-stamp "$stamp" \
  --cursor "$next_cursor" --points-mm '[[5,0,5],[0,3,6]]' --json
```

- 有候选时，`page_samples` 按输入顺序每点一项，含 `input_mm`、原生裁剪面最近点 `point_mm`、无符号 `distance_mm`、`uv_native`、`body_index` 和体内 `face_index`。索引与本页 `faces` 中的位置字段对应，不按过滤后的数组重新编号。`tied_faces` 只统计本页距最小值不超过 1e-7 mm 的面。
- 无匹配面时返回 `page_samples=[]`，不表示距离为零。未传点列时省略该字段。续页必须原样重传点列，不能中途添加、删除、换序或改值。任一候选面查询失败即拒绝整页。续页失败后丢弃本轮汇总，从首页重新查询。
- 只看一页无法判断全件最近点。下例遍历所有圆柱面，逐点保留最小值。若要比较所有面，改用 `surface_kind="all"`。只有读到末页才能使用汇总。没有匹配面时结果保持 `None`。

```python
points = [[5.0, 0.0, 5.0], [0.0, 3.0, 6.0]]
best = [None] * len(points)
params = dict(page_size=64, surface_kind="cylinder")
while True:
    page = client.entity.surface_page(
        document_id=doc_id, expected_update_stamp=stamp, points_mm=points, **params
    ).require_result()
    for i, hit in enumerate(page["page_samples"]):
        if best[i] is None or hit["distance_mm"] < best[i]["distance_mm"]:
            best[i] = hit
    if not page["has_more"]:
        break
    params = {"cursor": page["next_cursor"]}
print(best)
```

### SDK 自动汇总最近点

开发版 Python SDK 提供 `Client.closest_points_paged`。它依次调用同一 daemon 的 `entity.surface-page`，每页一次请求。已知只需访问局部页面时，可继续用上面的单页接口。自动汇总会访问全部页面，按类型筛选只能减少匹配面的测量开销。

```python
report = client.closest_points_paged(
    document_id=doc_id,
    expected_update_stamp=stamp,
    points_mm=[[5.0, 0.0, 5.0], [0.0, 3.0, 6.0]],
    surface_kind="cylinder",
    page_size=32,
    samples_only=True,  # 可选，默认 False
)
print(report.body_face_counts, report.page_count, report.visited_count, report.matched_count)
for i, hit in enumerate(report.samples):
    if hit is None:
        print(i, "没有匹配面")
    else:
        print(i, hit["point_mm"], hit["distance_mm"], hit["body_index"], hit["face_index"])
```

返回的 `PagedClosestPoints` 按输入顺序保留每点一个结果。默认 `surface_kind="all"`，指定类型时只比较匹配面。无候选时每个位置均为 `None`。命中项 `PagedHit` 还含 `input_mm` 和 `uv_native`。距离严格较小时替换，数值完全相同则保留遍历顺序更早的面。页内并列数不能直接相加，汇总不返回 `tied_faces`。

SDK 固定端点、连接配置、会话和输入点列，核对每页的文档状态、更新戳、各实体面数及访问偏移。拒绝跳页、重复凭据和重放。单次超时设置作用于每页。连接失败、原生拒绝或回执异常时抛出异常，不自动重试，也不返回中途最小值。排除失败原因后重新读取文档状态，从首页开始。

### 仅返回采样与匹配位置

只需要最近点时，可以给上面的 SDK 汇总方法传入 `samples_only=True`。它会逐页请求精简回执，返回的汇总结构不变。使用单页接口时，CLI 每页同时传 `--points-mm` 和 `--samples-only`，SDK 或 MCP 每页同时传 `points_mm` 和 `samples_only: true`。默认模式省略该字段。换模式或换点列须从首页开始。

宿主仍核验完整面描述。精简页用 `matched_offsets` 替换 `faces`，按遍历顺序列出本页所有匹配面的位置，从 0 开始。比如 `offset=64` 且 `matched_offsets=[0,3]` 表示整个遍历序列中的第 65 和第 68 个面。`page_samples` 中的 `face_index` 仍从所属实体的首面算起。没有匹配面时两数组均为空，仍须检查 `has_more`。

### SDK 汇总实测

开发提交 `d66c0ba3`，候选 wheel SHA-256 为 `0119a0808d01f43d9154358f25a895e38100059a56e5905216b7cf70e58d61a7`。Windows x64 SOLIDWORKS 2025 SP5 上通过公开 SDK 只读验证。

| 样件 | 每页访问上限 | 结果 |
|---|---:|---|
| 129 面台阶件 | 32 | 5 页，128 个平面、1 个圆柱面。筛选圆柱面时前 4 页为空，末页命中体内索引 128。5 个点分别核对孔壁、孔口裁剪、台肩和端面。筛选圆锥面时全部返回 `None`。 |
| 双实体放样件 | 2 | 两个实体分别有 3、4 面，第二页横跨实体边界。4 个点依次命中实体 0、1、0、1。 |
| 六孔支架 | 2 | 12 面共 6 页。筛选圆柱面时前 3 页为空，6 个点各命中一个不同孔壁，距离均为 1 mm。 |

台阶件用 `8671c7e1` 在 128 面副本上切出半径 4 mm 的贯穿孔并另存，再由独立进程重开。全件查询 5 点单次耗时 2.070 s，返回距离依次为 1、1、1、1、2 mm。另两件与完整 `entity.closest-points` 逐点核对体面索引、最近点、距离和 UV。读取前后文档与文件摘要不变，三项任务均正常退出 0。制样、台阶件重开及小件对照归档 SHA-256 依次为 `87f28c2ac08721143d99b5f8d358dcb55ec52da9d7d2178009d92c62f9d2dc15`、`4e1a18a3e6ed99da2a11342829101e577b0f71d55b5e998e5c38e87482f21986`、`db4eefd336cf8f0f697d2f24d2dd67e9d3fe1e6467170ab33bd89348dc6008a2`。

### 分页最近点实测

开发提交 `8671c7e1`，候选 wheel SHA-256 为 `a69d6f3b4d0365cbcc2dd47cde227aabe7b0bfc288be4960f20a3547006a9cb6`。在 Windows x64 SOLIDWORKS 2025 SP5 通过公开 SDK 只读打开[2048 面台阶件](assembly-motion.md#2048-面上限与超限拒绝)的独立副本。在模型轴线上取 (0,0,−1) 与 (0,0,97) mm，每页访问 64 面。

- `all` 共 32 页，用时 27.707 s。按层高、各层正多边形内切半径及台肩内孔独立计算每页两个点的最小距离。全部 64 项误差小于 10⁻⁶ mm。汇总后两点距离均为 1 mm，对应本轮面索引 94 和 2047，命中 Z=0 和 Z=96 mm 的端面。
- `cone` 共 32 个空页，用时 12.338 s。每页均无候选面和采样结果，末页才结束遍历。筛选仍需按顺序访问全部面。
- 两组查询前后文档清单、更新戳与文件摘要不变。任务退出 0，归档 SHA-256 为 `ebf8e9986d1480560df545106fd14c6a7d207b3c5bab643bcc0cc5c5d5082c3f`。耗时为单次遍历记录。

同一构建另用半径 4 mm、高 10 mm 的圆柱，每页只访问一面。分别以 `all`、`cylinder`、`plane` 发起三次遍历，均在同一会话用 CLI 首读、MCP stdio 续页、SDK 读末页。输入 (5,0,5) 与 (0,3,6) mm。`plane` 首页面被筛除，第二页返回距离 √26、4 mm，第三页为 √26、6 mm。首点位于端面投影范围外，命中圆周。另起一次查询，续页改动第二点 Z 坐标后被拒绝，无面、采样或新凭据返回。文档和文件未变，任务退出 0，归档 SHA-256 为 `a9a81b8274966c76065e1557e1287a498e432403f73ce5545c48319193d762db`。

### 跨客户端续读实测

`fede5c17`，Windows x64、SOLIDWORKS 2025 SP5。[验证脚本](../../scripts/ci/verify_surface_pages.py)在同一会话中用 CLI 读取首页，MCP 标准流读取第二页，SDK 读取剩余页。各次请求均核对请求 ID、文档状态、过滤条件和访问位置。

| 只读副本 | 每页访问面数 | 每页返回面数 | 核对结果 |
| --- | --- | --- | --- |
| 128 面台阶件 | 37、37、37、17 | 37、37、37、17 | 覆盖全部 128 个位置，链尾与原生面数一致 |
| 六孔支架，筛选圆柱面 | 4、4、4 | 0、2、4 | 空页后继续读取，六个圆柱面的参数和面积与完整读取一致 |
| 双实体放样件 | 2、2、2、1 | 2、2、2、1 | 跨实体读取，七个面的参数和面积与完整读取一致 |

三份原件及副本的 SHA-256 均保持不变，CLI、MCP、工作进程、CAD 和计划任务正常退出。候选 wheel SHA-256 为 `71cac34dafb850e7c2db231712dd880edd4b7a666d14e37126addb3c8631bd0e`，原始证据包 SHA-256 为 `eabfcf6a4c40173476bd4b828679dee3f7638361a07f9e643e9cf6fae0758bf2`。此轮另有[模拟测试](../../tests/test_surface_page.py)覆盖 129 至 1001 面。

### 大零件独立重开

`cf9857bf`，候选 wheel SHA-256 为 `bc35b4fc74274edaaaa6306e2a4fa7a50371ad84c4d9a9b3710110548fe2ad1e`。用公开 SDK 在前视基准面建立同心正 61 边形，逐层缩小半径，每层增加 3 mm 拉伸深度并合并。每次拉伸后核验单实体及面数，另存并关闭。在独立 CAD 进程只读打开同字节副本，依次用 CLI、MCP 标准流和 SDK 续读，每页最多 64 面。核对完整位置序列、平面类型和原件及副本 SHA-256。此处记录离散的读取结果，未验证任意曲面的性能。

七层试件半径从 40 mm 递减到 10 mm，得到 435 面。前六页各 64 面，末页 51 面。保存件 SHA-256 为 `e9db473601f5d320be7f408c50079eb60d4d7efc37e1e1fa746bfcd249ce1385`。写入与重开证据包 SHA-256 分别为 `7b60687ecf6edf9b432ad80f5232970253133b7a5947156e66049b8b5a08ba8c` 和 `6dae9138502e5f294ddf9c8bd48d03fa92fd31a87644c8fe8e64a0c54ace1a7f`。

十七层试件半径从 60 mm 递减到 12 mm，得到 1055 面。前十六页各 64 面，末页 31 面。保存件 SHA-256 为 `01d5316a365f79f18da41374e909d10adbf2299c219c3d7e8632092f4433ff10`。写入与重开证据包 SHA-256 分别为 `961301b958049d86f61c164d4a74eeb792a22596a2c68953d111968cc1d98dee` 和 `375507146d22855123dbe7a72378d0cebfb613bf0989570aef631873e92072b3`。

两次只读阶段分别约 12.0 和 18.3 秒，含列出文档、打开、跨客户端读取、关闭与摘要检查，不含启动 CAD。两组共四个独立进程均自然退出，任务退出码均为 0。两件均为平面，未据此推算复杂曲面性能。

### 分页读取开销

`470db4fc` 在核对原生方法编号后直接读取所属实体，按需包装后继面与曲面。每个访问过的面仍核对所属实体、持久引用解析及反向身份，保留跨页重复检查。在同一 Windows x64 工作区用公开 SDK 分别重开上面的台阶件，连续读前三页，每页 64 面。每个条件各测一次，时间不含打开或关闭。

| 总面数 | 筛选 | 返回面数 | 旧版 43202690 | 新版 470db4fc |
|---|---|---:|---:|---:|
| 1055 | all | 192 | 2.324 s | 1.817 s |
| 1055 | cone | 0 | 1.760 s | 1.167 s |
| 435 | all | 192 | 2.347 s | 1.617 s |
| 435 | cone | 0 | 1.864 s | 1.133 s |

两件的面位置与几何 JSON 摘要在新旧实现中一致。圆锥筛选每次仍访问 192 个面，空页正常续读。两轮均只读，文件摘要未变。归档 SHA-256 分别为 `a1c8a0ce337028a7efeaaccc1934048c5f0832e841101d45c3c0ab6fbf6dfb00`、`a4075164b61a5102f228d129cf71a6e5a6f454ef8f2a38a36e7e567378d63931`。

另在 3 面圆柱件上每页访问 1 面，按圆柱类型筛选。同一会话中 CLI 首页面读到半径 4 mm、轴向平行 Z 的圆柱面，MCP stdio 续读第 2 面为空页，SDK 再续读第 3 面为空页并结束。状态及文件摘要未变，任务正常退出 0。归档 SHA-256 为 `ccc39769586d41b591359d18f4b66108adfccec598e5991a8a959a4a83fba675`。

### 精简回执实测

开发提交 `5773906c`，候选 wheel SHA-256 为 `2c1f4cb19477e2185338abc3815f6dc17632a148225585a88c854a89e37b59b6`。在 Windows x64 SOLIDWORKS 2025 SP5 上只读打开同一 129 面混合件，公开 SDK 查询 5 个点，每页 32 面，每轮 5 页。两种模式逐页采样和最终汇总完全相同，匹配位置与完整面记录一致。

| 筛选 | 匹配面数 | 默认响应字节 | 精简响应字节 | 默认耗时（秒） | 精简耗时（秒） |
| --- | ---: | ---: | ---: | ---: | ---: |
| 全部 | 129 | 68316 | 9187 | 2.521 | 2.661 |
| 圆柱 | 1 | 5705 | 5387 | 1.576 | 1.554 |
| 圆锥 | 0 | 4509 | 4559 | 1.226 | 0.980 |

字节数按完整响应重新编码为紧凑 UTF-8 JSON 加换行后求和，不含请求及传输层开销。全匹配时减少约 86.6%，空匹配时偏移字段名更长。耗时为单次 SDK 汇总调用，先默认后精简，不能推断稳定加速。

另用三面圆柱件按全部、圆柱、平面分别查询，每轮由 CLI、MCP、SDK 各读一页。九页均通过位置与距离检查。新一轮第二页漏传精简开关被拒绝，未返回部分结果或新游标。两项验证文件摘要不变，任务均正常退出。

### 同页重复点实测

`66a1922b` 在单页内按输入毫米坐标的双精度表示复用最近点结果。正负零分别处理，不合并近似点。重复输入仍逐项返回，后续点失败时按原输入下标报告。不同页面、装配姿态、带法向的查询均不共享结果。

在 Windows x64 SOLIDWORKS 2025 SP5 上，分别用 `5773906c` 与 `66a1922b` 的公开 SDK 只读打开同一 129 面件的独立副本。每次将 5 个不同坐标循环填满 32 项，每页访问 32 面。全部面、仅圆柱、仅圆锥分别测试默认和精简回执。两版 30 对页面的匹配位置与采样及 6 对汇总的命中数据完全一致，文件摘要不变，任务均正常退出。

| 匹配面数 | 默认耗时（秒，前 → 后） | 精简耗时（秒，前 → 后） |
| --- | ---: | ---: |
| 129 | 3.089 → 2.116 | 2.873 → 1.885 |
| 1 | 1.051 → 0.974 | 1.034 → 0.992 |
| 0 | 1.034 → 0.980 | 0.937 → 1.043 |

按算法推算，全匹配时每轮 `GetClosestPointOn` 从 129 × 32 次变为 129 × 5 次。调用次数由模拟测试核对，未在工作站逐次追踪。表中为单次 SDK 耗时，不代表无重复输入也有加速。

### 不同采样点与曲面读取

`ba9e57ed` 在分页遍历中复用面返回的原生曲面接口，按实际对象核对成员编号，直接调用分类方法并读取几何属性。保留双向实体身份、面积、法向、候选面与文件状态检查。方法编号不符时停止。直接改写最近点分派和逐面额外查询接口的两个实验未纳入主线。

Windows x64 SOLIDWORKS 2025 SP5，公开 SDK 对同一 129 面件分别用 `66a1922b` 和 `ba9e57ed` 打开只读副本。每页 32 面，输入 32 个不同坐标 `[0, 5+i/16, 5]` mm，i 从 0 到 31。三种筛选和两种回执共 30 对页面，几何、匹配位置、采样及 6 对汇总的命中数据均一致。

| 匹配面数 | 默认耗时（秒，前 → 后） | 精简耗时（秒，前 → 后） |
| --- | ---: | ---: |
| 129 | 3.082 → 3.231 | 3.009 → 2.965 |
| 1 | 1.051 → 1.058 | 0.975 → 0.954 |
| 0 | 0.995 → 0.884 | 1.010 → 0.856 |

每项仅一次 SDK 耗时。空筛选仍须遍历全部面，观察到分类开销降低。全匹配仍对每个点和每个面求最近点，未观察到一致加速。

上述样件没有圆锥面。另在含圆锥面的合成零件上核对 `ISurface.ConeParams2`（只读属性 82，11 项），实测轴点 (2, 1, 10) mm、方向 +Z、半径 6 mm、半角 45°。沿三条截圆共 12 个点到裁剪面的距离均小于 0.000001 mm，默认与精简采样一致。两件源文件及只读副本摘要不变，任务均正常退出。

## 球形选区与完整边映射

开发版提供两条独立的只读路径。查局部距离用分页，重开后要恢复一组短期边 ID 时用完整引用。下列原生记录来自 Windows SOLIDWORKS 2025 SP5 的公开 Python SDK 和自建件。CLI、MCP 的参数转发及拒绝路径有离线测试。

### 在局部选面后测量

给已连接的同一会话传入当前零件 ID 和更新戳。

```python
result = client.closest_points_paged(
    document_id=part_id, expected_update_stamp=stamp,
    points_mm=[[0.0, 0.0, 49.0]], page_size=64, samples_only=True,
    region_mm={"center_mm": [0.0, 0.0, 0.0], "radius_mm": 0.01},
)
hit = result.samples[0]
if hit is not None:
    print(hit["point_mm"], hit["distance_mm"])
```

`entity surface-page` 的 CLI 选项为 `--region-mm '{"center_mm":[0,0,0],"radius_mm":0.01}'`。球心和查询点均为零件模型坐标，单位 mm。半径须大于零且不超过 10⁶ mm。后续各页保持选区不变，包括空页。遍历仍覆盖全部分页，先按面类型筛选，再按球心到原生裁剪面的最近距离 ≤ 半径选取整张面。每页 `region_checks` 保留通过类型筛选的页内位置、最近点和距离。测量点可以落在球外。空集在 SDK 汇总时每个查询点对应 `None`，读取失败时不交付残缺汇总。

`eb97a2a3` 在 463 面台阶件上每组访问 8 页。查询点 (0,0,49) 全局命中 z=48，距离 1 mm。示例选区仅命中底面，距离 49 mm。将球心移到 (200,0,0) 后为空。三组分别用时 6.19、4.97、4.89 秒，仅为该次观测。R0.2 圆角件另核 1 页，7 面中选出 1 张圆柱面，9 点通过。源件摘要未变。归档 SHA-256 为 `8941dc574a31605f88bc2eba0391f512d3bd4791d6941b469b686971379eef86`。

### 重开后恢复边映射

在已保存的单实体零件上，调用 `entity.reference-create` 时指定 `kind="edge"`、当前边 ID 和 `include_edge_map=True`。重开后用返回的 `reference` 调用 `entity.reference-resolve`，再次指定 `include_edge_map=True`。两次都需显式传入各自的文档 ID 和更新戳。CLI 两步均可加 `--include-edge-map`。在结果中用 `edge_map.edge_ids[edge_map.target_index]` 取目标。其他 ID 同样按捕获时的顺序返回。任一成员缺失或身份有歧义就拒绝，不能沿用关闭前的 ID，也不授予写权限。

`96311b2a` 在同一 CAD 会话关闭重开 7 面 14 边件，逐边核对映射和几何，目标下标 12。一次解析复用全部面的身份核验和全部边的匹配结果。完整引用仍限面、边各 64。64 面 186 边件先读两个计数就拒绝，跟踪中该请求没有读取面边数组或持久引用。归档 SHA-256 为 `099d3898e14604432cd5e0f444eed5e9f47aa1e41c16214313cdbb587e00ecd7`。


## 大件完整拓扑快照

开发版的 `entity.reference-snapshot` 与 `entity.reference-compare` 增加 `large_topology=True`。适用于已保存的单配置零件，包含隐藏实体，要求 1–4 个实体且没有曲面体。文件路径及配置必须相同。每次都要显式提供相应会话里的文档 ID 和当前更新戳。读回时允许沿用保存好的快照，旧文档 ID 和旧短期面边 ID 不能跨重开使用。

| 场景 | 建议入口 | 边界 |
| --- | --- | --- |
| 只测部分区域 | `surface-page`、`edge-page` | 逐页读取，不发完整引用 |
| 重开后恢复一组短期 ID | `reference-create`、`reference-resolve` | 单实体，面、边各 64 |
| 原有多实体引用 | 默认 `reference-snapshot`、`reference-compare` | 2–4 个实体，面、边合计分别不超过 64，`swref2.` |
| 大件完整只读比对 | 两步都加 `--large-topology` | 每份快照跨所有实体合计最多 2048 面、6144 边，`swref3.` 最长 8 MiB |

```sh
swcli entity reference-snapshot --large-topology --document "$DOC" --if-update-stamp "$STAMP" --json > snapshot.json
# 重开原路径，重新获取 DOC 和 STAMP
swcli entity reference-compare --large-topology --reference-file snapshot.json --document "$DOC" --if-update-stamp "$STAMP" --json
```

CLI 的大拓扑引用文件上限为 16 MiB。使用完整 JSON 回执时请选择 UTF-8，也可以仅保存含 `reference` 的 JSON 对象。SDK 可直接传入令牌。守护进程单条请求、响应均受 16 MiB 的传输上限约束。令牌和几何描述随模型变化，达到面边数量上限的零件仍可能受引用预算、响应体积或调用超时限制。

```python
saved = client.entity.reference_snapshot(
    large_topology=True, document_id=doc_id, expected_update_stamp=stamp,
).require_result()
# 重开后刷新文档及更新戳
live = client.entity.reference_compare(
    large_topology=True, reference=saved["reference"],
    document_id=reopened_id, expected_update_stamp=reopened_stamp,
).require_result()
for mapping in live["correspondence"]:
    body = live["bodies"][mapping["body"]]
    for old_index, new_index in enumerate(mapping["edges"]):
        print(old_index, body["edges"][new_index])
```

快照记录所有实体、面和边。比较结果按旧实体顺序列出对应的当前实体下标，每个实体内再分别列出面和边的当前下标。原生引用能唯一解析并不保证尺寸没变，调用方仍应按映射核对需要保护的几何量。这个令牌不授予编辑权限，不能传给放样等写操作。

执行时先读计数，再用原生面链复核面数组。按两侧邻面对边分组，同一对邻面最多允许 64 条边，组内核对重复身份。持久引用的字节只用于查找当前候选和排除歧义，命中仍需 SOLIDWORKS 双向身份一致。两次请求之间允许重新排序。单次读取中若枚举顺序变化、成员缺失、归属不明或终态不一致，就不返回成功快照。数量在限额内仍可能因引用过长、几何描述不可用或无法证明一一对应而拒绝。捕获逐步检查令牌字节预算，再校验最终编码长度。捕获和比较的当前原生引用索引均限 16 MiB 原始键字节，含解析对象的别名。

离线合成测试在 2048 面及 6144 边同时达到上限时验证了捕获、重排后的完整比对、身份检查调用量及请求和响应编码尺寸，并核对 CLI 引用文件读取。2049 面和 6145 边均在读取成员数组前拒绝。实际耗时、原生曲面及多实体大件仍需 Windows 验证。

### Windows SDK 实测

自建单实体台阶件在 SOLIDWORKS 2025 SP5 中只读捕获，关闭后在同一 CAD 会话重开，再比对所有面边的排列和几何。表中为单次 SDK 业务请求耗时，不含 CAD 启动和打开文件。

| 候选 | 面 | 边 | 引用字符数 | 捕获 | 重开后比对 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `47796910` | 64 | 186 | 226675 | 8.51 s | 11.02 s |
| `e476985e` | 463 | 1362 | 1763970 | 45.57 s | 58.74 s |
| `bc73df50` | 762 | 2247 | 2923139 | 64.18 s | 67.99 s |

在 `e476985e` 的 512 面限制下，762 面样件在 0.125 s 内读取计数后拒绝，未读取成员数组或持久引用。`bc73df50` 提高上限后，另一份相同字节的样件完成 3010 个对象的原生捕获及重开比对，源件与副本摘要均未改变。三轮均正常退出，未出现实际重排。重排、别名误绑、邻面对超限及跨体错绑另由离线测试覆盖。该轮未覆盖当时的 1024 面或 3072 边极值。CLI 与 MCP 是离线契约测试。

按表格顺序，原始归档的 SHA-256 如下。

- `16322bdc37ec9d6f2e1c6d1b6d1f0ee2e144adab0638ed0a80122c19c0e1fff7`
- `afc1fb5c025dc79f100a9aaa83838faa477010dea647351a1cd56cb40387cda2`
- `4d7dbdd24c22653d7119e66c52b069333d7f0d772708d55fb9ae2916dc3a5531`

### 独立进程重开 2048 面台阶件

公开 Python SDK 在 `0e07b5dc` 上用两个独立 CAD 进程只读打开同一路径的合成件副本。
单实体有 2048 面、6045 边，捕获耗时 165.243 s，使用原引用比对耗时 182.533 s。
分别解析 8094 和 16188 次原生持久引用。全部面边一一对应，几何描述匹配，未发生索引重排。
两个进程均正常退出，原件与副本 SHA-256 保持 `1d4bace313a7…`。
引用为 7,910,494 个 ASCII 字符，实际边数和引用长度未达到上限。
6144 边及令牌字节预算另有离线测试。此件不代表同等数量的任意曲面都能装入预算。

- 捕获归档 `dcfbba62247c61314e04fab773089c54f70d17dee913d27bd9d8110c6c35c43b`。
- 比对归档 `c74875482e333826b205500ae2d712b5d9cb8f96308a86e1267fd2dd19361586`。
- 首轮夹具按 6076 边预判，与原生计数不符，未调用快照。活动文档阻止正常停止，监督器回收了专用进程，归档 `5ae9e0d0738c…`。后续副本按实测 6045 边核验。

## 曲面件的完整引用重开对照

在 SOLIDWORKS 2025 SP5 上用 `4d2e223e` 的公开 SDK 显式开启 `large_topology=True`。对三个合成件逐一取得完整快照，在同一 CAD 会话中关闭、只读重开，再用原快照比较。面与边均逐项命中，没有重排，文件摘要不变。下表耗时只计本轮比较调用。

| 样件 | 面 | 边 | 快照字符数 | 比较耗时（秒） |
|---|---:|---:|---:|---:|
| 含一个锥面和六个圆柱面 | 11 | 13 | 21599 | 0.502 |
| R0.2 圆角 | 7 | 15 | 20227 | 0.491 |
| 阵列放样 | 23 | 42 | 64773 | 1.344 |

其中 20 个放样面仍报告为 `unclassified`。引用能重新定位不代表已识别曲面解析类型，也不能据此推断整个面的最大偏差。三个样件均在普通容量内，单独覆盖曲面类型。归档 `vdcurves23303` SHA-256 为 `8a2c62c4f045f34876713c38c5235d7b261dc90579740010c2f209951eedb39c`。

同版本另用 100 个 Ø4 mm 贯穿孔的合成板跨过普通容量。公开 SDK 对 106 面、212 边的完整快照用时 7.019 秒，引用串长 282067 字符。关闭并只读重开后，用原引用比对耗时 9.663 秒，面与边均无重排。离线复核了孔位、孔轴、半径、孔口圆边、体积、文件摘要和请求对应的原生调用。两次调用分别有 319、638 次持久引用解析。以上为单次观测，不能外推到同面数的自由曲面。

制样归档 `vdprep23330` SHA-256 为 `fb5f12c25468625c116da32166adad126401f299e339f1b25af77497c682cd4c`。读回归档 `vdholes23331` SHA-256 为 `033f3cc39ca8b842c97a0b9691135e83e31fe66987a67868a2d01a88334d82ab`。

## 四实体放样面重排

在 SOLIDWORKS 2025 SP5，用 `7a64b670` 的公开 SDK 对四个形状相同、沿 X 间隔 25 mm 的实体取得完整快照，关闭后在同一会话重新只读打开。四个实体各有 20 个未分类放样面、一个圆柱面和两个端面。总计 92 面、168 边，快照 5.616 秒，比对 6.039 秒。旧实体 0、1、2、3 分别对应新索引 1、2、3、0。各自内部的面、边顺序未变，全部描述量按映射核对通过。源文件摘要不变。制样用私有脚本复制实体，未编辑用户文件。

在仓库根目录使用 `from scripts.ci.check_topology_reopen import check_reopen`，传入两次 SDK 响应的原始 result 字典和比对请求实际提交的引用，调用 `check_reopen(snapshot, comparison, submitted_reference=reference)`。调用端另查实际只读模式和文件摘要。该辅助函数按实体、面、边三级映射比较字段，数值相对容差 1e-8，绝对容差按字段原单位取 1e-7。用于未改动样件的回归，不代替原生身份核验或完整曲面误差测量。

- 制样 vdprep23430 SHA-256 为 `a7964948a2b036447973586213f4a244432b0d4bf37135df9e2e64d4692c871f`。
- SDK vdmulti23431 SHA-256 为 `83dad840b2c66734520b57542a158cf7c90edd1724df7d6b41be96c82f373cf2`。

## 局部新增面边后的引用重定位

开发版 `entity.reference-compare` 默认仍要求完整一一对应。若预计局部修改只增加面或边，可以在大件只读模式下明确允许新增。先用原模型捕获 `swref3.` 快照，重建后重新获取当前文档 ID 和更新戳。文件路径、配置以及实体集合必须保持一致。

```sh
swcli entity reference-compare --large-topology --allow-added-members \
  --reference-file snapshot.json --document "$DOC" --if-update-stamp "$STAMP" --json
```

SDK 的 `client.entity.reference_compare` 和 MCP 使用 `large_topology=True` 和 `allow_added_members=True`。按原快照的实体顺序配对读取 `correspondence` 和 `added_members`。每行的 `body` 是当前实体索引，`faces` 和 `edges` 是该实体内从零开始的当前索引。前者按旧成员顺序定位，后者升序列出未由原引用覆盖的成员，无新增时为空列表。两组必须互斥且覆盖所有当前成员。策略字段为 `original-members-plus-additions`。

旧成员必须全部原生解析成功且一一对应，所属实体必须一致。丢失、冲突、实体数量变化或读取期间文档状态变化均拒绝。对应关系仅代表原生引用解析结果，不能证明形状未变、推断分裂谱系或直接用作写入句柄。

实测 `ede9cdcc` 的公开 SDK，SOLIDWORKS 2025 SP5。同一路径依次只读打开阵列创建前后的圆盘副本，关闭后才更换文件。默认比较拒绝，显式允许新增后找回原 6 面和 8 边，另有 18 个圆柱孔壁和 36 条圆边，总计 24 面、44 边。按孔位、半径和两侧高度复核，文件摘要不变。归档 vdlocal23504 SHA-256 为 `d89de7139da415f92e9c8900ea718f11e047bcaa4800c0558625fd7b11b24f9e`。

### 成员减少与引用冲突

开发版大件比较在文档状态保持一致、实体一一对应而成员匹配失败时，通过失败结果的 `topology_diagnostic` 说明首个异常。`body_index` 和 `stored_indices` 均按原快照从零计数。`kind` 区分面和边，`stored_count` 和 `current_count` 对应这个实体上该类成员的数量。

| reason | 可以确认的事实 |
| --- | --- |
| `count_decreased`、`count_increased` | 当前数量减少或增加，未定位具体发生变化的成员，索引列表为空 |
| `unresolved` | 一条原引用无法正常解析，可结合返回的 `native_status` 排查 |
| `identity_unverified` | 解析结果无法在当前实体内通过索引及双向身份核对 |
| `many_to_one` | 两条原引用指向同一当前成员，列出冲突的两个旧索引 |

数量增加可能来自分裂，也可能来自独立新增。多对一冲突也不足以证明几何合并。失败时不返回部分映射，调用者需要重新取样核实后再选择目标。

Windows 公开 SDK 反向比较上轮合成件，24 面、44 边减至 6 面、8 边。严格模式和允许新增模式均先报告面数减少（24 → 6），没有继续猜测各边去向。两种模式同一宿主退出 0。提交 `a9e43b9b`，归档 vdlocal23604 SHA-256 `2c4f49d88b3ae2b1ae7326b89ac664107299c8c5c998165386834b4165d011b9`。多对一冲突和解析异常仅作离线验证。

### 切槽分裂与删除合并的原生引用

开发版 `0b0ce2d8` 使用 `scripts/ci/probe_notch_237.py` 和内部宿主，在 SOLIDWORKS 2025 SP5 隐藏实例中新建 40 × 30 × 10 mm 单实体零件。先核对原生边环、四个线段、平面朝向、面积和所属实体。在 Y = 15 mm 侧面中央贯穿切槽，再删除本次创建的切除和草图，保存并在同一进程只读重开。两个内部见证点的 X/Z 分别为 (−10, 5) 和 (10, 5) mm。槽口边界上的点不能用来唯一选面。

| 阶段 | 裁剪面核验 | 持久引用解析及双向 IsSame |
| --- | --- | --- |
| 切槽 | 原 400 mm²，保留左、右各 170 mm²，中间去除 60 mm² | 原引用状态 0，右片 [1, 1]、左片 [0, 0] |
| 删除切除 | 恢复一张 400 mm² 的面 | 两片旧引用均为状态 0，均与恢复面 [1, 1] |
| 保存重开 | 边界及所属实体保持一致，未修改 | 两片旧引用和恢复面引用均为状态 0，均与当前面 [1, 1] |

旧引用在分裂时可能只保留一个后继。若调用方关心左片，直接沿用原引用会选到右片。合并后也不能将两条可解析的引用当作两个不同目标。严格的完整拓扑比较仍应拒绝。需要结合目标区域、实体归属和裁剪边界重新核对，不能按本例推断其他模型会保留哪一片。

本次为私有原生验证，未开放自动换绑或新的写入入口。几何证明限定于同一作用范围内、整数毫米网格上的矩形平面分区，不能直接推广到曲面。归档 vdlocal23704 SHA-256 `449f3544485c9c78668e8a512bfffe3a1408741a5dc7195e17f6c6519d84be8a`，CAD 及任务正常退出。

### 见证点只读追溯

开发版 `entity.face-trace` 要求已保存、只读、未修改的单配置单实体零件，最多 64 面。
用两个不同的模型空间点标识面内部，单位 mm，精确到 0.001 mm。示例中的 XYZ 是合成件数据，
请替换文档 ID、更新戳与实际坐标。

```sh
swcli entity face-trace --document d-ab12cd --if-update-stamp 140 \
  --witness-mm -10 15 5 --witness-mm 10 15 5 --json
```

首次取得 `result.reference`。在同一路径打开变更后的版本，用新的文档 ID 和更新戳、
原顺序的两点及 `--reference` 传入上一轮的值。追溯不编辑文件，不发放写入句柄。
引用包含路径和几何，请只使用可信来源。每次核对配置和原生实体身份，检查共面同向、
轴对齐的单环矩形、四条直边及面积。仅支持一面与两片之间的变化，允许中间相隔一条
贯通矩形带。边界、未覆盖的同向共面片、同数量比较和自由曲面不在支持范围内。

公开 SDK `client.entity.face_trace` 在 Windows SOLIDWORKS 2025 SP5 上使用前述切槽和
恢复版本的副本，逐次关闭后换入同路径，只读打开。开发提交 `dbe749d2`，归档 `b58ac84d`。

| 阶段 | 两点所在面的编号 | 旧引用原生状态 | 原生命中 |
| --- | --- | --- | --- |
| capture | 0、0 | 无 | 无 |
| split | 0、1 | 0 | 1 |
| merge | 0、0 | 0、0 | 0、0 |

面编号按见证点首次命中顺序分配，只在本次结果内有效。原生命中按旧面顺序记录，
未命中记为 -1。切槽边界点 (-3, 15, 5) 被拒绝，未返回部分引用。结果描述两个版本
在给定区域的几何对应，不推断建模历史，原完整拓扑比较仍要求严格匹配。

### 曲面采样追溯

开发版在 `entity.face-trace` 中加入可选的 `bridge_mm`。两个侧点选在希望保留的
曲面内部，第三点选在切除或恢复区域上。所有点都用模型空间 mm、0.001 mm 网格。
首次省略引用，后续重新打开同路径零件，使用本次的文档 ID 和更新戳以及上一次的
`reference`。每次都按原顺序传入相同三点。沿用单配置、只读、干净单实体及最多
64 面限制。示意用法如下。

```python
points = dict(witness_mm=[[-10, 15.75, 5], [10, 15.75, 5]], bridge_mm=[0, 16, 5])
capture = client.entity.face_trace(**points, **before_context)
# 调用方在关闭原件并只读打开下一保存版本后获取 after_context
trace = client.entity.face_trace(**points, **after_context,
                                 reference=capture.raw["result"]["reference"])
```

两侧点必须在 0.00001 mm 内唯一命中裁剪面，按原生 UV 回算位置和外法向，跨版本
法向差的向量长度不超过 0.00001。整面阶段第三点也须唯一命中该面，分片阶段
第三点到最近面的距离至少 0.001 mm，两片面积之和须小于整面面积。
`sampled-split` 和 `sampled-merge` 只描述三点采样与面积变化，无法证明完整拓扑谱系、
全域未变或任意自由曲面精度。原生引用命中另列。无第三点时仍使用矩形分区证明。

Windows SOLIDWORKS 2025 SP5，开发提交 `90a413f5`。私有制样对方程样条拉伸的侧面
开槽后删除切除，实体始终为一个，面数 6 → 10 → 6。原生曲面类型值 4009，
平面、圆柱、圆锥、球和圆环检测均为假。制样归档 `e7f88515`。
公开 SDK 使用两个已保存版本，逐次关闭后在同一路径只读打开，归档 `d78247a2`。

| 操作结果 | 两点所在面 | 面积 mm² | 第三点距离 mm | 旧引用命中 |
| --- | --- | --- | ---: | --- |
| capture | 0、0 | 400.665657 | 0 | 无 |
| sampled-split | 0、1 | 每片 170.331710 | 3.000084 | 1 |
| sampled-merge | 0、0 | 400.665657 | 0 | 0、0 |

侧点外法向均与原值相符。以缺口处的点代替侧点会被拒绝，无部分引用返回。
实测覆盖单向弯曲的样条拉伸面，双向曲率、周期接缝和多片连续分裂尚未验证。

## 两个方向的主曲率追溯

开发版 `entity.face-trace` 提供可选 `require_double_curvature=True`
（CLI `--require-double-curvature`，配合 `bridge_mm`）。两处保留点各自从
裁剪面最近点读取 SOLIDWORKS `ISurface.EvaluateAtPoint`，核对法向和正交主方向，
按外法向定号并排序，返回 `surface_evidence.principal_curvatures_per_mm`。
两条主曲率绝对值都须大于 1e-8 mm⁻¹。前后模式必须相同，曲率变化按相对 1e-5、
绝对 1e-9 mm⁻¹ 比较。适用于预期保留点局部形状不变的分裂与合并。

Windows 2025 SP5 公开 SDK（`163a2f88`，归档 `369f8a5e…`）在同一路径只读打开
完整、开槽、恢复三个保存版本。孔口圆环面的两个见证点均读到 (−0.352941, 2.0) mm⁻¹。
面积 8.298808 mm²，分裂后两片分别为 3.351669 和 3.351661 mm²，恢复后回到 8.298808 mm²。
桥点距离从约零到 0.5 mm 再回到约零。原生持久引用分裂时只命中其中一片，恢复时两条引用均命中同一面。
缺口内的见证点和单向弯曲的抛物线拉伸面均拒绝。仅说明采样位置的对应关系，不授予编辑权限，
也不证明任意自由曲面全域一致。早期夹具误传非微米网格桥点，客户端拒绝，该轮强制退出记录保留。

## 双向弯曲的样条面

开发版严格曲率模式在 `surface_evidence.native_surface_types` 中按两个见证点的顺序
报告 SOLIDWORKS 原生 [swSurfaceTypes_e](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swSurfaceTypes_e.html)。
例如 `[4006, 4006]` 表示两个保留点都在 B 样条曲面上。圆环面为 4005，拉伸面为 4009。
该数组与 `principal_curvatures_per_mm` 一起写入引用。即使主曲率和法向未变，
对应位置的原生类型改变也会拒绝。旧开发版缺少类型的双曲率引用须在原版本零件上重新采集。
不要求双曲率时仍按原采样协议处理。

自建三截面放样凸台，取两个保留点 (−10, 17.75, 5)、(10, 17.75, 5) mm，
桥点 (0, 18, 5) mm。在中央开贯穿槽，保存，再删除该槽并保存。私有制样归档
`322a05ee…` 记录 6 → 12 → 6 面。三点原生曲面类型均为 4006（桥点仅在完整面上核对）。
首轮额外偏轴点未命中，未切槽或保存。新件沿已知中截面布置辅助见证，
保留原主见证。左右两片面积并不相等，不能从截面位置推断空间插值或对称性。

Windows 2025 SP5 公开 SDK，提交 `c348111e`，归档 `b0c2a200…`。
同路径只读打开恢复版、分裂版、恢复版，依次得到 `capture`、`sampled-split`、`sampled-merge`。
面索引依次为 [0, 0]、[0, 1]、[0, 0]，桥点距实体 0 → 3.000084 → 0 mm。
两见证在每一轮均返回 [4006, 4006]。左点主曲率约 (0.00498131, 2.96629445) mm⁻¹，
右点约 (0.00498131, 1.40824080) mm⁻¹。分裂后两片面积 765.976682 和 84.627025 mm²，
恢复后为 930.378517 mm²。缺口内见证拒绝，单向抛物线拉伸面在普通模式下可捕获、
严格模式下拒绝。四次打开均未改变文件摘要。这里只核对局部见证，不推断全域参数化。

## 局部形变与引用追溯

开发版 `entity.face-trace` 的曲面采样模式先检查见证所在面、曲面类型、所请求的主曲率和法向，
再判定分裂或合并。遇到局部形变时报告首个不符合条件的零基见证序号及对应读值。
旧点离面时可检查距离和并列最近面数。拒绝结果不能用作写入引用。

在 Windows SOLIDWORKS 2025 SP5 上原位改变三截面放样的中间截面二次项，保留相同草图段。
早期制样因不同段类型的局部编号冲突而停止。后续按类型和所属草图核对，
两组高次变形在拟合后都超过位置阈值。最终简单二次样件（原生制样归档 `d14afd7f6c0f…`）
在 x = ±2 mm 的两个内部点和中间桥点都返回零距离，原生曲面类型均为 4006。
两端见证的法向差约 0.000006，较小主曲率由 0.00499925009 变为 0.00500224874 mm⁻¹。
另在 x = −16 mm 处测得旧点到新面的距离约 0.000382776 mm。
这些都是有限见证，未覆盖的区域仍可能发生变化。

公开 SDK（`2e7e8caf`，归档 `84e3e070d9ee…`）在同一路径依次只读打开基线、
形变件、恢复后的基线。三次新采集均成功。跨版本的正反两次旧引用比较均按预期拒绝，
`witness_index=0`，返回变化前后的两项主曲率。额外旧点另一次拒绝返回
`distance_mm=0.00038277560833491615`、`tied_faces=1`。三次拒绝均无部分引用。
各次读取期间文件摘要、修改标志和更新戳不变。该样件未触发单独的法向变化拒绝；
检测到形变后不自动重新绑定。

## 局部形变后显式重定位

开发版 `entity.face-trace` 仍默认检查分裂或合并。若要核实形变后是否仍能认出同一个面，
先以两个内部点、桥点和 `require_double_curvature=True` 捕获单面引用。
在同一路径、同一配置的已保存只读零件中，传入原引用、相同的三点、新文档 ID 和当前更新戳，
并显式开启 `allow_deformation=True`。CLI 对应示例使用前次采集保存的 JSON 回执。

```sh
swcli entity face-trace --document "$DOC" --if-update-stamp "$STAMP" \
  --witness-mm -2 17.99 5 --witness-mm 2 17.99 5 --bridge-mm 0 18 5 \
  --require-double-curvature --reference-file capture.json --allow-deformation --json
```

旧实体和面引用均须由 SOLIDWORKS 成功解析，在当前面全集中只能有一个双向身份匹配。
三点各自只能命中同一片裁剪面，距离均不超过 0.00001 mm。两个侧点还须保持相同的原生曲面类型，
单位法向量之差的长度不超过 0.0001，两项主曲率的相对变化各不超过 0.001，分母取原值的绝对值。
通过时返回 `sampled-rebind`、当前只读引用和 `deformation` 误差记录。
原引用失效或存在歧义时不按距离猜测。结果只核实采样处的对应关系，不证明全表面等价，也不授予写权限。

实测复用上节的基线与形变件。原生只读预检（归档 `3814871ed802…`）对原体和面分别返回
状态 0，双向身份均为 1。公开 SDK（`f9be3071`，归档 `79d4c2a05252…`）先后核对
基线到形变件、形变件到恢复基线。默认两次均拒绝，显式启用后两次均返回
`sampled-rebind`、`native_status=[0]` 和 `native_matches=[0]`。
三点距离均为零，最大法向差约 0.000006，最大相对曲率差分别为 0.00059982 和 0.00059946。
旧偏移点仍被拒绝。三次只读打开期间各自的文件摘要、更新戳和修改状态不变。

## 三点有限重投影

在上述单面双曲率比对中额外传入 `projection_limit_mm`（大于 0.00001、至多 0.001 mm），
允许三个旧采样点在限值内偏离当前裁剪面。读取 `deformation.projected_mm` 与
`deformation.distances_mm` 核对两侧点和桥点的模型坐标与距离。继续使用返回的引用时
仍需显式指定限值。原生实体、面唯一性、法向和主曲率检查保持有效。

公开 SDK（`9dd89e23`，归档 `ada0eb7e1925…`）在同一 CAD 进程依次只读打开基线、
形变件和恢复件。第一点 (-16, 17.36, 5) mm 距离形变后曲面 0.000382775608 mm。
默认和 0.0002 mm 上限均拒绝，0.0005 mm 上限返回 `sampled-rebind`，
投影为 (-15.9999694573, 17.3596184449, 5) mm，另两点距离均为零，符合独立原生记录。
共边点命中两面，实机捕获拒绝。重投影阶段两面歧义另有离线拒绝测试。
这是裁剪面上最近点的局部证据，不能跟踪材料质点或推断整面位移。
