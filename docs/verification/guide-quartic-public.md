# 通过 document.set-curve 改写四次引导线

基线 1dec5ff7，分支 `codex/curve-domain-053`。本次完成公开参数转发和宿主离线测试。[原生私有探针](guide-polynomial.md)已有保存重开记录，开发分支的公开 SDK 已在 winWorkspace 实测。

## 使用范围

在活动零件的完整树末端，最后四个特征依次为未压缩的三维引导线草图、切除放样、三维草图和圆周阵列。引导线属于一个切除放样，两个圆截面半径为 0.2 mm，圆心为 (2.5, 0, 0) 和 (2.5, 30, 0) mm。只支持单实体 23 面、按 Y 轴周向分布的 20 个切除面。当前配置需健康且无需重建。

原 X 必须是 `2.7+"bulge"*t*(1-t)` 这种形式。引号中的名称可变，前后必须完全一致，引用值为 2 的全配置字面量全局变量，不允许方程禁用或链接外部文件。Y 固定为 `30*t`，Z 固定为 `0*t`，参数域为 [0, 1]。要求未锁、无约束的两个端点和唯一方程段。不传回退位置、expected_range 或 parameter_range。

```python
plan = dict(configuration=configuration, sketch=sketch, segment_id=segment_id,
            expected_xyz=['2.7+"bulge"*t*(1-t)', '30*t', '0*t'],
            xyz=['2.7+"bulge"*t*(1-t)*(1-t*(1-t))', '30*t', '0*t'])
result = client.document.set_curve(
    document_id=document_id, lease_id=lease_id, expected_update_stamp=stamp, **plan)
```

从本轮 `document.diagnose` 的参数快照取得配置、草图名、原段 ID 和原表达式，传入当前文档句柄、租约和更新戳。CLI 使用 `document set-curve --document … --if-update-stamp … --lease … --plan …`，plan 为同一份 JSON。MCP 使用 execute，operation 为 `document.set-curve`，parameters 为同一份 plan。

## 观测与失败

- 选择前及强制重建后核对引导线原生参数域分位样本。用 Y 恢复 t，再用独立展开的四次多项式检查 X。核对原段、原端点、原截面与父引用、树尾四项 ID、方程表及更新戳。原生样本的参数分位与固定 t 截面分开计算。
- 写前、写后各对三个截面、每圈 20 个位置遍历全部 23 个面。正例到最近面的距离须小于 0.01 mm。写前用四次式作反例，写后用原实际最近点作反例，距离须大于 0.05 mm。每站必须命中 20 个不同面，三站同一角度在同一次枚举中须命中同一面。公开回执保留原有结构，不附逐点数据。
- 写前拒绝应保留 `attempted=false` 和 `may_have_changed=false`。进入原生编辑路径后可能已修改，即使强制重建成功，几何失败仍返回错误。保留 `completed` 和 `cleanup_errors`，不自动重试或保存。后续 set-variables 仅开放[唯一变量 bulge 从 2 改到 1.5](guide-quartic-variable.md)。
- 原生验收应使用原始 ring02 新副本，以真实 SDK 发一次请求，记录会话、租约、原始回复、原生调用和清场。可另用私有探针的只读测量函数做写前后和独立重开检查，不重复调用探针的写入函数。公开命令不提供任意公式替换、持久引用证明或全表面偏差保证。

离线运行 `PYTHONPATH=src:tests python -m unittest test_guide_polynomial test_guide_domain_reopen test_guide_domain_probe test_parametric_edits test_equation_guides test_parametric_diagnostics test_operation_schemas test_generated_fingerprint test_variable_preview test_loft_scope`。

## SDK 验证

[两阶段脚本](../../scripts/ci/verify_quartic_sdk.py)调用公开 SDK。第一阶段传入原始 ring02 文件和未占用的副本路径。第二阶段使用独立宿主，将第一阶段的保存件作为输入并传入其摘要 `expected_digest`，在另一份同字节副本上只读检查。

一次 `document.set-curve` 返回 `SetEquationParameters2` 和 `ForceRebuild3` 完成，更新戳 254，清理错误为空。显式保存后摘要为 `a4b9d680750210ff6a2ba7e88a63d1c74512c28b4dce2d35165a376ea1b7a4ff`。写后与独立重开均另用公开最近点查询，三个截面的 60 个新公式采样点最大偏差 0.007811 mm，旧公式 60 个对照点的最小距离 0.062486 mm。源文件摘要保持不变，两次均正常关闭文档及进程。CLI 和 MCP 只核对离线转发。
