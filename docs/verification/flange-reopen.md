# 法兰倒角独立只读重开

[读回探针](../../scripts/ci/probe_flange_reopen.py)复用[单圆边探针](flange-chamfer-probe.md)的宿主和几何检查。仅适用于原生 SOLIDWORKS 2025 SP5 的独占 STA。已执行独立副本原生试验。

## 保存与交接

1. 监督程序新建 flange0541 的独立可写副本，原件 SHA-256 必须为 `40109621ce062f722e427cc04b6d79865b4fa7d615b6bffbf535614a9e95afcd`。在新宿主执行原单圆边探针。只有 ok、attempted、creation_returned、released、rebuilt 全为 true 且 cleanup_errors 为空才继续。
2. 保存由监督程序负责。再次确认唯一活动文档仍为该自有副本，路径、配置、更新戳、修改状态与写入后记录一致，无选中对象或活动编辑。仅对该副本执行一次 Save3，要求返回 true、错误和警告均为 0、保存后修改标记为 false。保存件摘要应与原件不同，关闭后复核两件摘要均未再变化。首错停止，不重试。
3. 第一阶段清场后，全新独立宿主只读打开保存件或同字节新副本。将本次保存件关闭后的摘要独立传入 reader。提供同版 probe_flange_chamfer.py 和该脚本全部依赖。

```python
from probe_flange_reopen import run

result = run(app, document, source, path, expected_digest, record)
```

source 为未倒角原件绝对路径，path 为当前只读打开的倒角件绝对路径，expected_digest 为上一步关闭后核实的小写 SHA-256。record 按关键字 `probe=字典` 接收事件。关闭及清场由监督程序负责。

## 通过条件

- 单文档、单配置、实际只读、非仅查看，未修改、无活动草图或命令、零选择、NeedsRebuild2 为 0。首尾状态含更新戳完全一致，两文件摘要不变。
- 完整特征树健康且仅有一个 Chamfer。唯一生成面对唯一锥面双向身份一致。核实上环、侧环、底环、锥角与面积、轴台、四安装孔、两横孔、轴孔、沉孔及单体体积，预期约 4157.026 mm³，容差 0.02 mm³。
- 被动读取定义类型 2、EqualDistance 布尔原值、切线传播关闭、两侧各 2 mm。不由 EqualDistance 单独推断侧距。不进入选择访问或重建，未核验跨进程原边引用。若某项不可读或不符，保留已有 geometry、definition、distance 事件并报错。
- 成功返回 ok 为 true、cleanup_errors 为空，附 before、after、settings、volume_mm3、source_sha256 和 copy_sha256。公开倒角合同未变。

离线检查使用 `PYTHONPATH=src:tests python -m unittest test_flange_reopen test_flange_chamfer_probe test_flanged_hub_sdk test_disk_grid_sdk test_hub_sdk test_grid_sdk test_hub_pitch_sdk test_hub_orthogonal_sdk`。

## 实测

自有副本倒角后单次 Save3 成功，错误和警告均为 0，修改标志清除。保存件 SHA256 为 `a17ebd842e6253c286fe9afaa3cfbacdd053964c45786e624934f680bdd1009b`。独立实例只读重开同字节副本，更新戳 247，重建标志 0，体积 4157.027332 mm³。两侧距离实测均为 2 mm，EqualDistance 原值为 false。锥面身份、孔系及前后状态通过，两进程正常退出。保存前外层复核了文档数量、路径及修改状态，配置、更新戳和选择状态沿用探针末次检查，未在调用 Save3 前逐项重读。
