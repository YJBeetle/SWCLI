# 十二次引导线原位替换试验

基线 0aeffd16，分支 `codex/curve-domain-055`。本轮限私有试验。此阶段未开放写入，后续见[公开 SDK 实测](guide-twelfth-public.md)。

## 固定输入和解析判据

使用[四次式写入](guide-quartic-public.md)的 quartic0531 保存件，SHA-256 为 `a4b9d680750210ff6a2ba7e88a63d1c74512c28b4dce2d35165a376ea1b7a4ff`。全配置唯一全局变量为 `"bulge"= 2`，不使用降到 1.5 的版本。只允许下面这一组 X 表达式，在原有三维方程曲线段上单次替换。

| 阶段 | X 公式 |
| --- | --- |
| 写前 | `2.7+"bulge"*t*(1-t)*(1-t*(1-t))` |
| 写后 | `2.7+"bulge"*t*(1-t)*(1-0.03*(4*t*(1-t))^5)` |

Y 和 Z 保持 `30*t` 和 `0*t`，参数域 [0, 1]。新 X 的毫米数等于 2.7 + 2t − 2t² − 61.44 t⁶(1−t)⁶，最高项为 −61.44 t¹²。独立计算时按二项式展开末项，避免复用写入表达式。高次项在中央使半径比去掉它时小 0.015 mm。

原生曲线 u 与方程 t 可不同。由实测 Y 恢复 t，二分定位新曲线的 9 个八等分位置，含两个原截面。十二次曲线两端按原截面位置独立核对，误差限 1e-9 m。内部拟合点误差限 0.5 µm，取下游面误差预算的 1/20。定位参数误差限 1e-10。要求原段、原变量及配置、无旋转偏移、端点未锁且无约束、两个圆截面和父引用保持，轴与阵列等特征 ID 不变，长度应增加。未证明跨进程持久引用或再改变量后的行为。

| t | 原解析半径 mm | 新解析半径 mm | 解析径向增量 mm |
| --- | ---: | ---: | ---: |
| 0.25 | 3.0046875 | 3.072330322265625 | 0.067642822265625 |
| 0.50 | 3.075 | 3.185 | 0.110 |
| 0.75 | 3.0046875 | 3.072330322265625 | 0.067642822265625 |

写前、写后和独立重开各查询 23 面、20 个角度、3 个截面的正反样本。每阶段共 2760 次最近点调用。正例必须小于 0.01 mm，反例必须大于 0.05 mm，各站一一命中相同的 20 个面。写前对照十二次解析位置，写后及重开对照写前实际最近点。同角度的最近点实测径向增量相对表中增量偏差须小于 0.02 mm。跨宿主不复用面下标。有限采样不保证全局面偏差。

## 调度与清场

按[原位试验的独占宿主要求](guide-domain-probe.md)准备隐藏、单文档、已留柄的测试实例。在 STA 内打开全新同字节可写副本，取得文档注册项、有效租约、配置、原三维草图名、段 ID 和当前更新戳，加载 `scripts/diagnostics/guide_domain.py`。

```python
report = guide_domain.run_twelfth(
    context, source=source, copy=copy, pid=owned_pid, configuration=original_configuration,
    sketch=original_sketch, segment_id=original_segment_id)
record(report=report)
if not report["ok"]:
    raise RuntimeError(report["error"])
reference = report["after"]
```

保留完整的 reference，含 60 个写前实测点、方程、曲线和特征绑定。先在同一进程保存前调用以下函数，is_reader 为 False。通过后才由监督方显式保存、核对 API 结果与摘要、关闭并清场。另起独立宿主，以 resolved 只读方式打开保存件的同字节新副本，传入原 reference 和 is_reader=True。

```python
check = guide_domain.verify_twelfth(
    app, doc, pid=owned_pid, copy=opened_copy, configuration=original_configuration,
    sketch=original_sketch, reference=reference, reopened=is_reader)
record(verification=check)
if not check["ok"]:
    raise RuntimeError(check["error"])
```

两个入口都不执行保存。任何失败均保留首错及写入阶段，不重试、不自动保存。若结果可能已变，按监督方留柄流程处理自有资源，单列业务及清场结果。即使私有对照通过，`native_acceptance=false` 仍保持。

离线运行 `PYTHONPATH=src:tests python -m unittest test_guide_twelfth test_guide_polynomial test_guide_domain_reopen test_guide_domain_probe test_parametric_edits test_equation_guides test_parametric_diagnostics`。

## 原生试验

首次副本在改式后拒绝，原生端点 Y 为 −7.37×10⁻¹⁴ m，反算 t 越过原检查范围。未保存。修正检查后在新副本单次替换，重建并核对后保存，独立 CAD 只读重开，文件 SHA256 为 `6d628cc5392ae7fe9d40b18d21da2643f5caf93218a22d922396834fe86c47d0`，读前读后相同。两个进程均正常退出。

9 个位置、两个截面连接和 20 个实例的三个截面通过。重开后按 t 为 0.25、0.5、0.75 的顺序，各截面实测径向移动约 0.059491、0.118313、0.059695 mm，相对解析目标点的最大最近面距离分别约 0.000343、0.008313、0.000139 mm。此处面距离包含放样结果，不能当作曲线求值误差。只验证固定表达式，未开放任意 XYZ 替换。
