# STL 与原生零件的双向分区采样

[可执行示例](../../examples/compare_stl.py)和 [SDK 函数](../../src/swcli/sdk/stl_deviation.py)在调用方读取本地 STL，只对已打开的零件发送公开 `entity.surface-page` 请求。所有原生点都在零件模型坐标系中，以 mm 表示。此实现沿用现有分页操作，没有新增 daemon、CLI 或 MCP 操作。公开 SDK 已在 Windows 上通过独立写入与只读重开实测。下面的 JSON 示例另有离线测试，使用相同的比较函数。

## 运行示例

在源码仓库根目录安装对应版本的 SDK，设置 `SWCLI_ENDPOINT` 和 `SWCLI_SESSION_ID` 指向已有宿主及会话。确认样件已打开，用 `document list` 确认文档 ID 和更新戳。用 `entity surface-page` 遍历全部面，按本次返回的 `body_index:face_index` 填写计划。标签从零开始，只在当前观测中有意义。重开、重建或更换实例后重新识别，不能把遍历位置当作持久引用。

示例计划对应中心位于 XY 原点、从 Z=0 到 Z=10 mm 的 40 × 30 mm 块体。六块参考面每块两个三角片，顺序与[验收脚本](../../scripts/ci/verify_stl_130.py)的 `make_mesh` 一致。将下面的 JSON 保存为 UTF-8 的 `plan.json`，替换文档 ID 和更新戳。计划、`faces` 和 `samples_per_region` 都须为 JSON 对象。任意层级重复写入同一个键都会在查询前被拒绝。面序来自本次样件的只读回执，须按当前遍历结果重新核对各面法向并调整键名。示例只额外核对面类型和独立探针命中。复杂零件可直接调用 `compare_stl`，用 `face_plan(row)` 按解析几何、位置和法向判定区域，返回区域名与该面的独立探针数组。

```json
{
  "document_id": "d-ab12cd", "expected_update_stamp": 144,
  "unit": "cm", "rotation": [[0,-1,0],[1,0,0],[0,0,1]], "translation_mm": [6,-4,2],
  "triangle_regions": ["-x","-x","+x","+x","-y","-y","+y","+y","-z","-z","+z","+z"],
  "samples_per_region": {"-x":9,"+x":9,"-y":9,"+y":9,"-z":9,"+z":9},
  "seed": 130, "probe_limit_mm": 0.00001, "tolerance_mm": 0.01, "match_limit_mm": 0.5,
  "faces": {
    "0:0": {"region":"+x","surface_kind":"plane","probes_mm":[[20,1,4]]},
    "0:1": {"region":"+y","surface_kind":"plane","probes_mm":[[1,15,4]]},
    "0:2": {"region":"-x","surface_kind":"plane","probes_mm":[[-20,1,4]]},
    "0:3": {"region":"-y","surface_kind":"plane","probes_mm":[[1,-15,4]]},
    "0:4": {"region":"+z","surface_kind":"plane","probes_mm":[[1,2,10]]},
    "0:5": {"region":"-z","surface_kind":"plane","probes_mm":[[1,2,0]]}
  }
}
```

在仓库根目录运行以下命令，先确认没有同名的 `patches.stl` 和 `report.json` 文件。第一行生成与该计划匹配的参考面片，不会启动 SOLIDWORKS。第二行用每区 9 个正向点和 1 个反向点做快速检查，基准样件应退出 0。

```sh
python -c 'from pathlib import Path; from scripts.ci.verify_stl_130 import make_mesh; make_mesh(Path("patches.stl"), 0)'
python examples/compare_stl.py patches.stl plan.json --endpoint "$SWCLI_ENDPOINT" --session "$SWCLI_SESSION_ID" > report.json
```

- 显式指定 `mm`、`cm`、`m` 或 `in`。先换算到 mm，再按行主序右手旋转矩阵计算 `model_mm = rotation @ stl_mm + translation_mm`。不自动拟合姿态。原始三角片按文件顺序从 0 编号，必须逐片标区。对齐参数、种子和文件 SHA-256 随报告返回。
- 正向按区域总面积分层，`samples_per_region` 为每区的采样点数。反向逐面提供独立种子，先在原生面上重新投影。最近面必须唯一、位置匹配且距离不超过 `probe_limit_mm`，再从原生投影点查整张 STL 的最近三角片。已有完整分面显示网格时，可用 `display_probes(face, count=32, seed=130)` 从单个 `status=complete` 的面生成反向种子。须自行核分页完整性和同一文档、戳、面位置。显示网格误差未知，种子仍须通过原生投影。
- 每批最多 32 个点，遍历全部原生面并按点合并。核对会话、文档、更新戳、页面顺序、观测状态和完整有序面描述，拒绝重放或漂移。相同描述不证明跨时段身份。原生并列沿用分页的 1e-7 mm 阈值，STL 等距沿用最近三角片算法的数值相等判据。任何一页失败就停止，不自动重试，不返回部分统计。

## 读报告

`summary.mesh_to_brep` 和 `summary.brep_to_mesh` 分别按来源区统计。距离均无符号。仅同区唯一且不超过匹配限值的点计入 RMS、最近秩 P95 和最大值。超公差但仍能匹配的点保留在统计中。`peak` 给出最差样本序号、两端坐标、三角片编号和面位置。并列、异区、反向未投到来源面和超出匹配范围均计入 `unmatched_by_status`。没有有效匹配时不报告误差数值。顶层同名数组保留逐点证据。

将两个明细数组交回 [分区统计函数](mesh-sample-errors.md)复算时，使用原三角片与面区域映射，并设置 `require_same_region=True`。对于 `cross-region` 和 `target-region-unmapped`，函数重新核对点对、距离、目标 ID 和区域关系，保留漏配原因与样本位置。若声明的原因与映射或并列证据矛盾，则拒绝复算。公差结论 `all_samples_within` 由 SDK 另行计算。

`mesh_coverage` 给出每平方毫米采样数及未采到的三角片数。`model_coverage` 给出每面预算及按近似面积估算的探针密度。统计按有效样本等权，不做面积补权。所有区域两个方向均无漏配且最大值在公差内，示例才退出 0。检查失败时先确认有完整 JSON 输出，再解释偏差。即使退出 0 也不能推断全局最大误差、实体封闭性或整个零件相同。对比不同网格精度和独立种子，并在保护区和薄小面单独加密。

## 独立验收

在隔离的空宿主中调用 `scripts/ci/verify_stl_130.py` 的 `run("write", endpoint, base, record)`。写入端创建并保存 `block.SLDPRT`，关闭后核验摘要。调度方核对 SHA-256，向独立空宿主的工作目录传入同字节副本，再调用 `run("read", endpoint, base, record)`。两阶段的 `base` 均为绝对路径的 `Path`，`record(**kwargs)` 保留逐次请求和回执。失败时保留首错，交由外层监督清场。

读取端以只读 resolved 打开，按每区 9 个正向与 6 个反向点检查。基准使用六块各留 1 mm 边界的参考面。仅将 +Z 面外移 0.125 mm，预期该区两个方向均检出偏移，其他区不变。将匹配上限收紧到 0.05 mm，预期该区全部漏配。最后在基准网格增加一个高出 1 mm 的微小三角片，固定预算和种子下双向采样均达标，但覆盖报告应明确漏掉一片。四组对照均使用同一原生模型，关闭后复核文件摘要。

### 实测结果

Windows 上的 SOLIDWORKS 2025 SP5（33.5.0）使用两个独立进程，公开 SDK 写入后以 resolved、只读、非仅查看模式重开同字节副本。两次任务、worker 和 CAD 退出码均为 0。源件与副本 SHA-256 均为 `e253fc20d01ad29decd43cb6a2bba2c479ceb81918e1cf19b261e446564fdf10`。SOLIDWORKS 提供解析面及裁剪面最近点，STL 对齐与误差汇总在调用方完成。

| 对照 | 采样结果 |
|---|---|
| 基准对齐 | 两个方向共 90 点全部匹配，最大偏差约 9.54 × 10⁻⁷ mm |
| 局部外移 | +Z 区两个方向的 RMS、P95 和最大值均为 0.125 mm |
| 匹配限值收紧 | +Z 区正向 9 点和反向 6 点全部记为 `outside-limit`，均未给出 RMS、P95 或最大值 |
| 微小面片 | 全部样本达标，但 +Z 区 3 片中仅采到 2 片，漏掉高出 1 mm 的面片 |

集成提交 `c2bfbe6d` 的 SDK 离线重放了原始 32 次分页查询，四组报告与实测记录逐字段一致。这里的原生实测覆盖两阶段 SDK 脚本。JSON 命令行示例和 `display_probes` 生成反向种子的路径仅做了离线测试。
