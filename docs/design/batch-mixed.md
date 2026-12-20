# 前视混合轮廓批量拉伸

此能力在 v0.5.0 候选之后开发。对已选定的零件，用一次 `batch` 将
`sketch.contour` 的真实草图 ID 传入紧随其后的 `feature.extrude`。
示例用一块 D 形板。外轮廓、孔位、孔径和厚度都由调用方提供。

## 输入和预检

把以下内容保存为 `part.json`。坐标使用草图局部毫米，拉伸沿正 Z 方向。

```json
[
  {"operation":"sketch.contour","parameters":{
    "plane":"front","profile":"mixed","start_mm":{"x":0,"y":0},
    "segments":[
      {"kind":"line","end_mm":{"x":30,"y":0}},
      {"kind":"arc3","through_mm":{"x":40,"y":10},"end_mm":{"x":30,"y":20}},
      {"kind":"line","end_mm":{"x":0,"y":20}},
      {"kind":"line","end_mm":{"x":0,"y":0}}
    ],
    "holes":[
      {"center_mm":{"x":7,"y":5},"radius_mm":2},
      {"center_mm":{"x":22,"y":14},"radius_mm":3}
    ]
  }},
  {"operation":"feature.extrude","parameters":{
    "sketch_id":{"$ref":{"step":1,"field":"sketch.sketch_id"}},"depth_mm":5.5
  }}
]
```

- 单外环必须显式闭合，2–64 段，包含直线和圆弧。圆弧可用上述三点弧，也可用 `kind="arc"`、`center_mm`、`direction` 和 `end_mm` 指定。纯直线外环使用 [polygon](batch-references.md#front-polygon-to-blind-boss)。
- 无孔时省略 `holes`。有孔时提供 1–16 个独立内圆。相切、相交、越过外环或有效间隙不足时拒绝。坐标、深度和圆弧支撑圆遵循[数值检查](batch-check.md)。未提供 `profile` 时沿用[水平胶囊](batch-contour.md)限制。
- 末尾可追加无参数的 `document.save`，仅用于已有文件路径的文档。新建件应先核对结果，再显式另存。批处理不自动回滚或重试。

```sh
swcli batch-check part.json --include-types --json
python -I scripts/dev/estimate-batch.py part.json
python -I scripts/dev/preview-batch-sketch.py part.json > part.svg
```

后两条从源码检出运行。估算给出孤立拉伸的截面积、体积、总表面积和质心，内圆从材料中扣除，侧面积计入孔壁。示例截面积为 600 + 37π mm²，体积约 3939.314105 mm³。与已有材料合并时，应重新测量整体和变化量。

## 执行和失败处理

在文档的写租约所属会话内，使用当前文档 ID 和更新戳。以下变量由调用方填写。

```sh
swcli --session "$SESSION" batch part.json --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

SDK 使用 `parse_batch_plan`、`check_batch` 和 `Client.execute_batch`。MCP 的 `batch_check` 只做离线检查。写入前复核所有参数，写入后核对同一会话、文档、原请求的有序轮廓与孔、实际求解几何、前视坐标变换和草图状态。轮廓回执不可信时不发送拉伸。首步成功后仍可能中止，应保留每步回执，重新读取文档再决定如何处理。遇到 Instant3D 的 `ICE` 包装，宿主从创建句柄读取底层特征类型。单独的 `ICE` 不能证明凸台。

## 隔离样件实测

开发提交 `6f8c7fe5`，Windows x64，SOLIDWORKS 2025 SP5。两件分别用新进程只读重开，原生加载状态均为 resolved，文件摘要不变，四次 CAD、工作进程和任务均退出 0，无强制终止。

| 入口 | 写入过程 | 独立重开结果 |
| --- | --- | --- |
| [CLI 批处理](../../scripts/ci/verify_mixed_plan_cli.py) | 过期戳返回 `DocumentUpdateConflict`，拉伸为 `not_executed`，文档状态不变。有效请求创建上述 D 形板 | 单实体，体积 3939.314105 mm³，表面积 2218.053048 mm²。孔轴、半径、两端面、侧壁、质心和六个孔内测点均通过 |
| [SDK 批处理](../../scripts/ci/verify_mixed_plan_sdk.py) | 两个计划分别拉伸带孔大弓形与互补小弓形，实测 3945.025362 + 220.726497 = 4165.751859 mm³。另行调用草图操作使孔径 2 → 3 → 4 mm，孔距 10 → 12 mm，重建并保存 | 体积 3939.557188 mm³，圆周、四个贯穿孔、端面、质心和孔内测点均通过 |

CLI 样件的建档、租约、测量与保存重开由 SDK 完成。两个脚本在独占空宿主上以 `--create` 创建自建零件，随后在另一个空宿主上以 `--read-sha256` 和首次返回的摘要检查同一文件。分别提供 `--endpoint`、新的 `--record` 日志路径和绝对 SLDPRT 路径。合并与改参跨多次请求，用调用方保留的最新戳串接。多外环选择与任意特征编排仍在后续计划中。
