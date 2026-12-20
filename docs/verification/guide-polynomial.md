# 原位替换放样引导线的四次多项式

基线 59a8aebc，分支 `codex/curve-domain-052`。私有探针已在 winWorkspace 完成写入和独立只读重开。随后[受限公开入口](guide-quartic-public.md)也已完成 SDK 保存重开。

## 输入及公式

使用[原始 ring02](guide-domain-probe.md) 的全新独立可写副本，SHA-256 为 `2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6`。不复用已经延伸或改变 bulge 的模型。参数始终为 [0, 1]，bulge 为 2，保留原 XYZ 中的 Y 和 Z。

| 坐标 | 写前 | 写后 |
| --- | --- | --- |
| X | `2.7+"bulge"*t*(1-t)` | `2.7+"bulge"*t*(1-t)*(1-t*(1-t))` |
| Y | `30*t` | `30*t` |
| Z | `0*t` | `0*t` |

探针单独用展开式 2.7 + 2(t − 2t² + 2t³ − t⁴) mm 求期望 X，从原生 Evaluate2 结果的 Y 恢复 t。原始段 ID、引导线与放样父引用、两个圆截面和阵列特征 ID、未锁定状态、特征树和方程序列须保持，两个端点位移均不得超过 1e-9 m。曲线长度应缩短。

## 在独占宿主中运行

沿用[延伸试验的持柄和租约准备](guide-domain-probe.md)以及[独立重开流程](guide-domain-reopen.md)，在同一 STA 中加载 `scripts/diagnostics/guide_domain.py`。监督方负责独占隐藏实例、新文件、解析模式、文件摘要、保存、关闭和清场。

```python
report = guide_domain.run_polynomial(
    context, source=source, copy=copy, pid=owned_pid, configuration=original_configuration,
    sketch=original_sketch, segment_id=original_segment_id)
record(report=report)
if not report["ok"]:
    raise RuntimeError(report["error"])
reference = report["after"]
```

原位写入一次，强制重建一次。将整个 `reference` 连同配置名、草图名归档，包括写前实测的 `baseline_m` 和写后 `equations`。先在原写入进程、保存前调用以下函数，`is_reader=False`。仅在检查成功后允许由外层显式保存并核实保存结果及关闭后的摘要。随后在另一个独立宿主只读打开保存件的同字节副本，使用原 `reference` 再次检查，`is_reader=True`。

```python
check = guide_domain.verify_polynomial(
    app, doc, pid=owned_pid, copy=opened_copy, configuration=original_configuration,
    sketch=original_sketch, reference=reference, reopened=is_reader)
record(verification=check)
if not check["ok"]:
    raise RuntimeError(check["error"])
```

每阶段须保留首错、部分采样、操作状态与清场结果。写前基线缺失、选择或编辑状态异常、租约过期时拒绝写入。若已进入编辑，沿用宿主自有草图退出和清选择逻辑。失败不得重试或保存。校验阶段不进入编辑。外层只清理本轮自有资源。

## 工作面变化的判据

写前、写后、独立重开各在 3 个截面和 20 个角度上检查 60 个正例与 60 个对照点。每个点遍历单实体的 23 个面，取原生最近点。三个截面同一角度在本阶段须命中同一面，20 个角度须命中 20 个不同面。跨宿主按角度和截面配对，不复用面下标。

- 写前的 `baseline_samples` 用原式为正例，四次式为反例。写后及重开时，`samples` 用四次式为正例，写前实际最近点为反例。正例均小于 0.01 mm，反例均大于 0.05 mm。
- `drift_mm` 是新旧正例最近点的径向坐标之差。t 为 0.25、0.5、0.75 时理论值分别为 −0.0703125、−0.125、−0.0703125 mm。两次采样各有 0.01 mm 的位置误差限，合计要求绝对误差小于 0.02 mm。
- `control` 记录各反例点到当次实体表面的无符号最近距离及本轮面下标。它与有符号径向变化含义不同。有限采样不能证明全工作面偏差上界。未核验全局变量再次编辑、作用范围、跨进程持久引用或任意 XYZ 输入，`native_acceptance=false`。

离线检查运行 `PYTHONPATH=src:tests python -m unittest test_guide_polynomial test_guide_domain_reopen test_guide_domain_probe test_parametric_edits test_equation_guides test_parametric_diagnostics`。

## 合成件实测

使用源文件同字节副本。保存件 SHA-256 为 `dc9b24e6a84b5883d8c06523cba12b65c1a76c569244abf9712a05f77caf4d9f`。
实际写后和独立宿主只读重开的 60 个采样结果一致。源文件未改，两个进程均自然退出。

| t | 实测径向变化 mm | 新公式点到表面最大距离 mm | 旧点到表面最小距离 mm |
| --- | ---: | ---: | ---: |
| 0.25 | −0.062503 | 0.007811 | 0.062486 |
| 0.50 | −0.125000 | 0 | 0.125000 |
| 0.75 | −0.062503 | 0.007811 | 0.062486 |

两个四分位截面的实际表面与解析引导线有可测差异。保留既有误差限及各自观测值，不能据此认为引导线上的每个点都精确落在放样面上。
