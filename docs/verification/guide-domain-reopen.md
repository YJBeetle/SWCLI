# 延伸后的放样引导线及阵列面复核

基线 b87d9907，分支 `codex/curve-domain-051`。已在 Windows 独立宿主完成两阶段私有验证。[domain0501](guide-domain-probe.md) 未保存模型，独立重开需要新建一轮受监督的 ring02 副本。不得把未保存的旧回执当作本轮写后基准。

## 同一函数用于写后与重开

在原生 STA 加载 `scripts/diagnostics/guide_domain.py`。监督程序负责原件及副本 SHA-256、进程持柄和独占、文档注册及租约、resolved 打开、显式保存、关闭和独立重开。复核函数只读，不启动 CAD，不取得其他实例，不保存或关闭。

1. 在新副本按[原位延伸入口](guide-domain-probe.md)运行一次 `run`。只有返回 `ok=true`、`stage=complete`、无清理错误才进入写后复核。保存原配置名、三维草图名和本次 `report["after"]`。在保存前对同一脏副本调用以下函数。
2. 仅在写后复核成功时由监督程序显式保存。核对 `api_saved`、错误和警告、`document_after.modified`、关闭后的文件摘要和宿主实际退出。
3. 由独立新宿主只读打开与保存件逐字节相同的新副本。用原写入阶段记录的配置、草图和 after 回执再次调用同一函数。切勿从重开后的新观察反推基准。核对检查前后及关闭后的文件摘要。

```python
check = guide_domain.verify_extended(
    app, doc, pid=owned_pid, copy=opened_copy, configuration=original_configuration,
    sketch=original_sketch, reference=report["after"], reopened=is_reader)
record(check=check)
if not check["ok"]:
    raise RuntimeError(check["error"])
```

`reopened=False` 要求副本可写、脏、更新戳等于本轮 after；`True` 要求只读、干净，允许新进程的初始更新戳不同。两阶段均要求隐藏单文档、路径匹配、无选择和活动草图、诊断完整健康、无需重建、检查前后配置和更新戳及修改标记不变。返回 `stage` 标识失败位置。保留首错、已采样行及 `cleanup_errors`，失败不重试、不保存，由监督方负责清场和分别记录实际退出。

## 判据与边界

- 复用 `_observe`，强制检查原段 ID、未锁端点、XYZ 和参数域 [−0.01, 1]，从原生曲线求值恢复 t，复核两个原圆截面和三个中间位置。比较两阶段的引导线、放样、阵列及两截面特征 ID、圆几何和引导线长度。容差分别为 1e-6 mm 和 1e-9 m。参考回执可经 JSON 传递。
- 单实体完整枚举 23 个面。取 t 为 0.25、0.5、0.75，Y 为 30t mm，绕 Y 轴每 18° 一个位置。每个位置分别以半径 2.7 + b·t·(1−t) mm、b 为 2 和 1 对全部面求最近点。每阶段共 2760 次原生查询，任意一个面返回不完整或非有限值均拒绝。
- `samples` 按截面记录 `hits` 和 `control`，每项依次为距离（mm）和本轮面下标，`points` 及 `control_points` 记录模型坐标系的查询点和最近点（m）。正例距离均须小于 0.01 mm，每截面命中 20 个不同面，三截面同一角度命中同一面。对照距离均须大于 0.05 mm。各宿主独立枚举，跨进程不比较面下标。
- 这是指定截面的有限采样。即使通过，`native_acceptance=false` 仍保留。未证明持久引用、作用范围或整个工作面的最大偏差，未开放负参数域的公开接口。

离线检查运行 `PYTHONPATH=src:tests python -m unittest test_guide_domain_reopen test_guide_domain_probe test_parametric_edits test_equation_guides test_parametric_diagnostics`。

## 实测结果

domainpersist0511 对全新副本延伸后强制重建，写后复核通过才保存。domainread0511 在新进程只读打开保存件的同字节副本。两阶段分别检查 20 个面在三个截面上的 60 个正例和 60 个反例，正例均低于 0.01 mm，反例的最小距离为 0.15 mm。两阶段更新戳均为 254，保存前为已修改，重开后为未修改。保存件与副本摘要均为 `0fe4f9b9bab88a4323bb2117ce1ff37938feffe4d22f0e9961a5b0bcbf50a7d2`。两个独立 CAD 进程及任务自然退出 0。
