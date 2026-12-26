# 零件边分页、局部边界和小面诊断

开发版只读接口。使用当前配置和显式文档 ID、更新戳。保留原活动文档，不激活目标或修改选择，不授予编辑句柄。每页 1 至 64 条边，默认 32。整件限 1 至 4 个实体、无曲面体、每个实体至少一条边，合计不超过 16384 条边。可先用 [entity.counts](entity-counts.md) 查数量。

```shell
swcli --session inspect entity edge-page --document "$DOC" --if-update-stamp "$STAMP" \
  --page-size 32 --short-edge-mm 0.1 --small-face-mm2 0.01 --json
swcli --session inspect entity edge-page --document "$DOC" --if-update-stamp "$STAMP" \
  --cursor "$NEXT" --json
swcli --session inspect entity edge-page --document "$DOC" --if-update-stamp "$STAMP" \
  --face-id "$FACE" --json
swcli --session inspect entity surface-page --document "$DOC" --if-update-stamp "$STAMP" \
  --small-face-mm2 0.01 --json
```

```python
ctx = dict(document_id=doc_id, expected_update_stamp=stamp)
params = dict(page_size=32, short_edge_mm=0.1, small_face_mm2=0.01)
edges = []
while True:
    result = client.entity.edge_page(**ctx, **params).require_result()
    if result["offset"] != len(edges):
        raise ValueError("边分页不连续")
    edges.extend(result["edges"])
    if not result["has_more"]:
        break
    params = dict(cursor=result["next_cursor"])
if len(edges) != result["total_edge_count"]:
    raise ValueError("边数不一致")
```

MCP 的 `execute` 可调用 `entity.edge-page` 和 `entity.surface-page`，通过外层传入 `document_id` 和 `expected_update_stamp`，其余参数采用 SDK 的同名字段。

## 如何读结果

- `scope=solids` 按各实体的边数组分页。`edge_counts` 给出各数组长度。`body_index`、`edge_index` 从零开始，只在本次遍历有效。
- 可选 `face_id` 要求用同一单实体零件的 `entity.list(kind="face")` 注册目标面，仍受该入口 64 面限制。宿主解析原持久引用并核对归属，限定读取该面所有边界，包含内环。`scope=face-boundary` 时 `face_area_mm2` 给出目标面近似面积，`edge_counts` 仅含该面的边数，`edge_index` 取自面边数组，不代表环的顺序或实体内的边号。
- `length_mm` 是裁剪边长。宿主先取底层曲线，再读原生边参数，按方向换算区间后调用 `ICurve.GetLength3`。直线复核端点距离与参数跨度，圆弧复核半径乘转角，其他曲线复核参数区间两端并标记解析类型不可用。`edge` 保留原生参数、零件坐标系端点和可用的未裁剪解析曲线。
- `adjacent_areas_mm2` 按原生顺序列出两侧面的近似面积，缝边两侧可能是同一面。设置正阈值后，`short_edge_offsets` 标出长度不大于 `short_edge_mm` 的边，`small_face_offsets` 标出至少一侧面积不大于 `small_face_mm2` 的边。两者都指本页 `edges` 数组的零基位置。只标出测量候选，不判断模型是否有错。
- 单独统计小面时用 `entity.surface-page`，每页重复相同的 `small_face_mm2`，不可与 `samples_only` 同用。这能覆盖没有边的面。此处 `small_face_offsets` 指**过滤前**本页遍历位置，仅列出通过曲面类型过滤且达到面积条件的面。不能直接用这些偏移索引经过过滤的 `faces`，可将偏移加上 `offset` 后与 `sum(body_face_counts[:body_index]) + face_index` 对照。

## 一致性与成本

边的首页先核总量，再读取原生边数组。续页只传原 `next_cursor` 即可，传入选项时必须和首页一致。会话、文档、配置、更新戳和修改标志须保持一致。游标只能消费一次，面与边共享同文档最多四个待续游标，超出时淘汰最早的游标。关闭或文档键变化后游标失效。

每条边核对实体、相邻面归属和持久引用解析的双向原生身份。重复引用摘要只用于拒绝歧义。末页重新获取完整边数组，逐位置双向复核身份，即使只是顺序变化也会拒绝。遍历和存储成本随边数线性增长，首页和末页工作量包含完整数组，页大小只限制每次测量和返回的边数。未取到成功末页前不得宣称全量检查通过。出现错误时丢弃本次累计结果。

## 验收入口

[verify_edges_130.py](../../scripts/ci/verify_edges_130.py) 的 `run(mode, endpoint, base, record)` 只用公开 SDK。各阶段使用独立、空闲的宿主。记录请求、响应、文件摘要及清场状态。

1. `write` 在空目录创建 24 × 12 × 0.5 mm 薄板和一个半径 0.6 mm 的偏心通孔，保存为 `edges.SLDPRT`。验证过期戳拒绝、三条一页的完整遍历、薄板侧边、孔壁和顶面五条边的邻接与长度，关闭后写入 `edges.sha256`。
2. `read` 在新宿主对上一阶段两份文件的副本核验摘要，完整解析并只读重开，重新发现实体并复核，确认文件未改变。
3. 可选 `large` 接收目录中唯一的自建零件副本，要求超过 64 条边。只读核对实际计数、分页完整性、更新戳及文件摘要，不套用薄板解析预期。

已做离线测试，含 1055 条模拟边、跨实体分页、重复和失配拒绝、CLI 参数与 SDK/MCP 传输。Windows 33.5.0 上的公开 SDK 薄板验证和独立重开通过。共 14 条边，4 条短边，2 条边邻接小面，指定面有 5 条边。小面独立计数为 1。源件和副本 SHA-256 均为 `71156380102d7325c9763d087864bc841557c0e31ed60419084f39c13ea2b3f9`。

## 大件分页实测

在同一份已保存的合成零件上，Windows 33.5.0 公开 SDK 以每页 64 项走完 49 页边和 17 页面，分别核对 3111 条边、1055 个面与完整计数。游标没有重复，短边和小面阈值分别为 0.55 mm 和 2 mm²，两类命中均为零。独立只读关闭后原件和副本 SHA-256 均为 `01d5316a365f79f18da41374e909d10adbf2299c219c3d7e8632092f4433ff10`。SDK、CAD 与监督任务正常退出，归档 SHA-256 为 `a0f6dffb98825e45f349246d817a41a14e33c63ba218c1efb980172c23aa4761`。这一轮未请求显示网格。
