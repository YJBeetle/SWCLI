# 法兰轮毂单圆边倒角观察

[私有探针](../../scripts/ci/probe_flange_chamfer.py)仅供监督程序在独占原生 SOLIDWORKS 2025 SP5 STA 内调用。限[四孔联动法兰](flanged-hub-sdk.md)最终保存件的全新可写副本。公开 `feature.chamfer` 的轮毂路径要求特定 R8 端缘和横孔拓扑，简单圆柱路径要求两端面。此处 R15 外壁、轴台及多孔超出这两类宿主及结果契约。未变更公开入口，私有原生试验已通过。

原件副本中确认为单条外缘。单次 2 mm 等距倒角后体积从 4337.145311 降至 4157.027332 mm³，定义、锥面及原孔系检查通过，更新戳 243 → 247。未保存修改，关闭后两份文件摘要均不变，CAD 正常退出。未覆盖公开倒角或重开。

## 调用与证据

监督程序在全新进程中只打开副本，核实进程归属、文件隔离和可写模式。源件及副本 SHA-256 均应为 `40109621ce062f722e427cc04b6d79865b4fa7d615b6bffbf535614a9e95afcd`。随探针提供同版 swcli 包与同目录 verify_flanged_hub_sdk.py、verify_disk_grid_sdk.py、verify_hub_pitch_sdk.py、verify_grid_sdk.py、verify_hub_sdk.py。

```python
import json
from probe_flange_chamfer import run

def record(*, probe):
    log.write(json.dumps(probe, ensure_ascii=False) + "\n")
    log.flush()

result = run(app, document, source, path, record)
```

source、path 分别为源件与副本的绝对路径。探针不保存、不关闭、不重试、不回滚。监督程序只关闭自有副本，记录真实进程退出与最终文件摘要。异常时查看首错和 `event=final`，即使未保存也可能已经改动内存文档。

- `rim_candidates` 记录外缘候选下标、圆心、半径、轴向、参数跨度。只接收 (20,20,6) mm、R15、完整 2π、首尾重合的单边。两条弧不拼接。按原生双向身份检查上端面和侧壁边界、单选 mark 0、持久引用。建模前复查配置、戳、选择和文件。
- 仅一次 `InsertFeatureChamfer`。回读唯一目标引用、两侧各 2 mm、关闭切线传播，释放定义访问并重建。复核顶环 R13 z6、侧环 R15 z4、底环 R15 z0、唯一 45° 锥面及边界归属。重新核对四孔、横孔、轴台、沉孔及端面。去料量须在 4π(15−2/3) mm³ 的 0.0001 mm³ 以内。
- `final` 的 `ok`、`attempted`、`creation_returned`、`released`、`rebuilt` 均须为 true，`cleanup_errors` 为空。结果含 before、after、settings、before_volume_mm3、after_volume_mm3、source_sha256、copy_sha256。成功时副本仍在内存中且已修改，不覆盖磁盘。这些检查不覆盖保存重开、其他尺寸或多段外圆。

## 永久对轴仍缺少的操作

`windows_hole_pitch._bindings` 核对 12 条既有关系，其中两个定位尺寸连接原点与左下孔心。宽、高各调整一次后分别移动左下孔恢复中心，中间状态允许偏心。要持续对轴，建议由上游共用基准点同时定位孔组和轴台，使用构造对角线中点或对称关系替换左下孔的两个定位驱动。直接追加关系可能过约束，反向引用下游轴台还可能造成循环依赖。需单独验证基准身份、约束自由度、各次改距后四孔中点以及独立重开后的引用。当前探针没有编辑草图。

离线检查使用 `PYTHONPATH=src:tests python -m unittest test_flange_chamfer_probe test_flanged_hub_sdk test_disk_grid_sdk test_hub_sdk test_grid_sdk test_hub_pitch_sdk test_hub_orthogonal_sdk`。
