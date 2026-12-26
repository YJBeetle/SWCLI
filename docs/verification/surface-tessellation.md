# 分页读取零件显示网格

开发版在 `entity.surface-page` 增加可选的 `tessellation=true`。沿用分页读取的文档 ID、会话、配置、更新戳、实体身份、面归属和一次性游标检查。适用于未编辑草图的零件，1–4 个实体、无片体、总共至多 16,384 个面。每页访问 1–64 个面，默认 32。每次续页都要重复网格开关，不可同时传入 `points_mm` 或 `samples_only`。

```sh
swcli --session mesh entity surface-page --document d-ab12cd --if-update-stamp 42 --page-size 8 --tessellation --json
swcli --session mesh entity surface-page --document d-ab12cd --if-update-stamp 42 --cursor NEXT_CURSOR --tessellation --json
```

MCP 使用 `execute`，操作名和参数与 SDK 相同。示例使用已连接的 SDK 客户端、明确的文档 ID 和更新戳。

```python
opts = dict(document_id=document_id, expected_update_stamp=stamp, page_size=8, tessellation=True)
offset = 0
while True:
    reply = client.entity.surface_page(**opts)
    page = reply.require_result()
    if reply.replayed or page["offset"] != offset:
        raise ValueError("unexpected traversal")
    mesh = page["tessellation"]
    for face in mesh["faces"]:
        source = (face["body_index"], face["face_index"])
        if face["status"] != "complete":
            print("omitted", source, face["status"], face.get("detail"))
            continue
        for index, triangle in enumerate(face["triangles_mm"]):
            print(source, index, triangle)
    offset += page["visited_count"]
    if not page["has_more"]:
        break
    opts["cursor"] = page["next_cursor"]
```

## 如何判断覆盖范围

- 每个匹配面都有一条报告，顺序及零起算的 `body_index`、`face_index` 与同页 `faces` 一致。三角片序号是面内原生数组位置。索引只在本次遍历内有意义，不能用于编辑或跨重建重绑。
- `page_complete` 只描述当前页匹配到的面。启用 `surface_kind` 后可能出现空页，仍须检查 `has_more`。核对整个零件需不加筛选、读到末页、核对总面数、每页 `omitted_face_count=0`。状态或身份异常会拒绝整页，不返回网格或后续游标。
- 每页预算 8,192 个三角片。按面整体返回，剩余预算不足时标记 `page-limit` 并继续检查其余面。可在新遍历中减小页长。单面超过预算时仍无法读取。未返回的面不会被计入 `triangle_count`。
- `empty` 表示原生计数为零。`count-unavailable` 和 `triangles-unavailable` 带 `detail`。`count-mismatch` 表示数组长度与计数的九倍不符。`invalid-coordinate` 包括非数、非有限值或绝对值超过 10⁹ mm。`degenerate` 表示至少一个三角片面积为零。上述情形一律保留源面位置、可获得的计数并返回空数组。未设最小面面积阈值。

## 坐标与精度

逐面调用 [GetTessTriangleCount](https://help.solidworks.com/2024/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFace2~GetTessTriangleCount.html) 和 [GetTessTriangles(True)](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFace2~GetTessTriangles.html)。保留顶点顺序，将系统米乘以 1000，输出零件模型坐标系下三个 XYZ 毫米点。显示网格受宿主数据可用性影响，未调整文档显示质量。没有指定弦差或最大偏差保证，也未校验水密性、重复片、朝向或加工适用性。

`mesh_area_mm2` 为该面所有三角片面积之和。`area_delta_mm2` 是此值减去同页原生近似面面积。面积差只能提示局部异常。即使差值为零也不能证明曲面吻合。

## 验收入口

`scripts/ci/verify_mesh_130.py` 的 `run(mode, endpoint, base, record)` 由外层监督调用。先在空目录、独占空宿主执行 `write`，公开 SDK 新建并保存 `mesh-prism.SLDPRT`，检查三页六个面的映射、每点坐标、两个 0.006 mm² 端面和面积。外层按返回 SHA-256 核对副本后，另一空宿主在新目录执行 `read`，只读解析并复核同项及磁盘摘要。任一失败保留首错交监督处理。定向测试包含模拟碎面、计数及状态异常和三客户端回执核对。Windows 33.5.0 公开 SDK 实测，创建与独立只读重开都得到 6 面、12 个三角片。最小面 0.006 mm²，磁盘摘要不变。首轮执行目录混有测试脚本，在创建文档前被拒。改用独立空目录后两轮均正常退出。

## 同时检查小面和显示网格

```sh
swcli --session mesh entity surface-page --document d-ab12cd --if-update-stamp 42 \
  --page-size 8 --tessellation --small-face-mm2 0.01 --json
```

在 SDK 的 `client.entity.surface_page` 或 MCP 的 `execute` 中同时传入 `tessellation=True` 和 `small_face_mm2=0.01`，每次续页重复两项。缺失开关或改变阈值会拒绝续页。筛选类型为空匹配时也须继续检查 `has_more`。

[小面诊断](edge-pages.md)比较原生面描述中的近似面积。即使某面缺少三角片，仍保留面积命中及该面的网格遗漏原因。网格面积差只供检查。筛选后的 `faces` 与 `tessellation.faces` 逐项对应，`small_face_offsets` 则按筛选前位置计数。以下示例按同一页的原生遍历位置查找小面对应的三角片报告。

```python
hits = set(page["small_face_offsets"])
for source, mesh in zip(page["faces"], page["tessellation"]["faces"]):
    body = source["body_index"]
    position = sum(page["body_face_counts"][:body]) + source["face_index"]
    if position - page["offset"] in hits:
        print(body, source["face_index"], source["face"]["area_mm2"], mesh["status"])
```

[薄板验收脚本](../../scripts/ci/verify_edges_130.py)的 `write` 和 `read` 阶段同时请求上述两项，阈值为 2 mm²，要求七个面网格齐全、唯一小面为通孔圆柱壁，孔壁网格顶点落在半径 0.6 mm 的偏心圆柱上。独立大件模式只要求原生面和边测量。双模式在 Windows 33.5.0 公开 SDK 实测得到 7 面、112 个三角片和唯一小面，独立只读重开一致。
