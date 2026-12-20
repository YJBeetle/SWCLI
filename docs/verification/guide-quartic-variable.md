# 四次引导线的变量联动

基线 44b0ba44，分支 `codex/curve-domain-054`。此次扩展[四次引导线改写](guide-quartic-public.md)之后的 `document.set-variables`。已在 winWorkspace 完成公开 SDK 改参、保存和独立重开。

## 入口和输入

使用 quartic0531 原生保存件的全新独立副本，SHA-256 为 `a4b9d680750210ff6a2ba7e88a63d1c74512c28b4dce2d35165a376ea1b7a4ff`。监督方核实输入摘要，打开模式为 resolved、可写，副本未修改。获取本轮文档句柄、参数诊断快照、当前戳及租约。

```python
row, = frame["equations"]
plan = dict(configuration=frame["configuration"], scope="all-configurations",
            changes=[dict(name="bulge", expected=row["expression"], value=1.5)])
reply = client.document.set_variables(
    document_id=document_id, lease_id=lease_id,
    expected_update_stamp=frame["update_stamp"], **plan)
```

原始回执的表达式是 `"bulge"= 2`，等号前无空格，应使用当前回执原文。CLI 的 `document set-variables` 通过 `--plan` 传同一 JSON，MCP 的 execute 使用 `document.set-variables` 和同一参数。CLI、SDK、MCP 的离线转发检查不代表已执行原生写入。

## 验证范围

仅支持唯一全配置全局变量 bulge 从字面值 2 改为 1.5。唯一方程段为 `2.7+"bulge"*t*(1-t)*(1-t*(1-t))`、`30*t`、`0*t`，域为 [0, 1]。限制为完整树末端、健康、无需重建的同族单实体环件。批量、其他目标值、系数替换、临时回退、额外方程及受约束端点均不得进入该变量写入。全配置是变量的作用范围，几何只验当前配置。

写前核实旧表达式、原段、端点、原圆截面、引导线父引用和阵列。单次修改方程并强制重建，要求 `completed` 为 `["bulge", "ForceRebuild3"]`。核实变量和配置范围、特征树及尾部四个原生 ID、原段 ID、XYZ、未锁端点、截面与新戳。引导线长度应减小。原生参数分位点用 Y 反算 t，独立代入展开式检查 X。

| t | 原解析半径 mm | 新解析半径 mm | 解析变化 mm |
| --- | ---: | ---: | ---: |
| 0.25 | 3.0046875 | 2.928515625 | −0.076171875 |
| 0.50 | 3.075 | 2.98125 | −0.09375 |
| 0.75 | 3.0046875 | 2.928515625 | −0.076171875 |

宿主在每个截面上按 18° 间隔检查 20 个位置，遍历全部 23 个面。写前用旧半径为正例、新半径为反例。写后按新半径复核，并把写前实测最近点作为反例。正例距离必须小于 0.01 mm，反例距离必须大于 0.05 mm。每个截面的正例须命中 20 个不同面，同一轮的同一角度跨截面面下标不变。表中是解析值，放样面实际位置可能与引导线存在偏差。

任一失败均保留首错及已完成步骤，按 `attempted` 和 `may_have_changed` 区分是否可能已写。拒绝后不重试、不自动保存。原生验收应另用公开最近点接口记录正反样本，通过后才显式保存并在新宿主只读重开相同字节副本，复核四次式、变量、端点、截面采样与文件摘要。跨进程不复用面下标。未覆盖任意公式或完整工作面偏差。

离线运行 `PYTHONPATH=src:tests python -m unittest test_guide_polynomial test_guide_domain_reopen test_guide_domain_probe test_parametric_edits test_equation_guides test_parametric_diagnostics test_operation_schemas test_variable_preview test_loft_scope`。

## 实测

使用[公开 SDK 两阶段脚本](../../scripts/ci/verify_quartic_sdk.py)的 `variable=True` 模式。
请求前从诊断快照读取完整原始表达式。写入后更新戳从 254 变为 278，段长从 30.014595 mm 缩短到 30.008212 mm。
在 20 个阵列面分别采三个截面，60 个新公式点距表面最大 0.005859 mm，60 个旧公式对照点距表面最小 0.070304 mm。

保存件 SHA-256 为 `89db38908a46be8f03a0d7f41a614595f451567b32d945848b7081a33196d4ee`。
新宿主打开独立只读副本，复核变量、锁定状态、曲线公式及采样，摘要不变。两个进程均正常退出。CLI 和 MCP 未在此样件上执行写入。
