# 在原草图段上修改三维方程曲线

本批扩展 `document.set-curve` 的显式计划。旧调用维持原有的系数、限定引导线和 [0, 1] 内裁剪规则。新版已做本地契约和模拟宿主测试，尚待 Windows 原生 SDK 写入及独立重开验证。既往[延伸区间的私有重开](guide-domain-reopen.md)和[十二次曲线的公开检验](guide-twelfth-public.md)各自只覆盖其记录的输入。

## 使用方式

先用 `document.diagnose(parametric=True)` 读活动配置、特征名、段 ID、XYZ 原文、参数区间、锁定标志和更新戳。持有该文档的租约，按返回原文构造计划。以下示例要求模型已有全局变量 rise。

```python
plan = dict(
    configuration=frame["configuration"], sketch=feature["name"],
    segment_id=segment["segment_id"],
    expected_xyz=segment["xyz"], xyz=['"rise"*sin(t)+t^4', '23*t', '2*cos(t)+0.2*t^12'],
    expected_range=segment["parameter_range"], parameter_range=segment["parameter_range"],
    expected_locked=segment["locked"], locked=segment["locked"],
)
reply = client.document.set_curve(
    document_id=document_id, expected_update_stamp=frame["update_stamp"],
    lease_id=lease_id, **plan)
```

CLI 用 `document set-curve --plan <JSON> --document <ID> --if-update-stamp <戳> --lease <租约>`。MCP 通过 `execute` 传同一操作和参数。每次读回后再构造下一次计划，显式提供两组区间和两组布尔锁定标志，数组顺序为起点、终点。三类变化分开提交。

- 替换 XYZ 时两组区间和锁定值分别相等。保留引用的全局变量集合和锁定端点位置。
- 修改区间时原文和锁定值不变。例如把 [0, 1] 延为 [−0.01, 1]。不得移动已锁定参数。
- 单独更改参数锁时，原文与区间不变。重建后检查原生采样和长度不变。草图点自身的关系另行检查，两个端点均须无关系。

## 支持范围与失败处理

- 当前活动的可写零件处于树末端，更新戳和租约匹配，未进入草图编辑且选择为空。单个草图仅一段非角度、无旋转偏移的三维方程样条。禁用方程或链接外部方程文件时拒绝。全局变量必须唯一、同名、全配置有效。检查活动配置，其他配置没有逐一重建验证。
- 表达式单位为 mm，允许十进制常数、`t`、双引号全局变量、括号、四则、正整数幂 1–16、`sin` 和 `cos`。按弧度求值，拒绝含 t 的分母、零或近零除数。每轴至多 512 字符、128 个词法单元，参数域在 [−1000, 1000] 内严格递增。原生返回 0/0 时无法确认区间，拒绝修改，不据此推断曲线长度为零。
- 至少一个坐标须能唯一反求 t，支持非恒定一次表达式，或对一次表达式取整数幂、单调分支上的正弦或余弦。写前检查 17 个方程采样，写前和写后核对原生端点与三个样条参数四分位点，位置容差分别为 0.000001 和 0.0005 mm。有限采样不能证明全域误差上界。
- 可处理末端独立草图，或后接一个放样切除和可选圆周阵列的受限特征树。放样须有 2–8 个平行于 Top 的单圆截面和一至两条三维父草图。目标曲线的 Y 坐标须可唯一反求参数。对每个截面检查计划交点、原生平面交点、曲线回代和次序，允许延伸后原交点落到曲线内部。保留特征 ID、亲子引用、其他曲线、方程和树结构。未验证任意非圆截面、范围修复、阵列全部实例或工作面的全局偏差。
- 单次选择并核对选中对象，调用一次 `SetEquationParameters2`，退出自有编辑后 `ForceRebuild3(False)`。失败查看 `attempted`、`may_have_changed`、`completed`、`cleanup_errors` 和原生错误。开始选取即可能改变现场。禁止据失败推定回滚或自动重发。操作不保存。

## 独立验收

监督程序提供空闲、隔离的 SOLIDWORKS 2025 SP5 Windows x64 进程和独立目录。记录函数接受关键字事件。无须用户零件，禁止使用用户打开的实例。

1. 在空目录调用 [direct_curve_130.run](../../scripts/ci/direct_curve_130.py) 的 `run("fixture", app, base, record)`。自建变量和单段草图并保存 `curve.SLDPRT`。另一组使用 `"dual"` 和同目录的 [make_loft_three_sections.py](../../scripts/ci/make_loft_three_sections.py)，从仓库根导入 `scripts.ci`，创建两实体、三截面、双引导线放样。
2. 监督方校验哈希，仅把该零件的可写副本放进新目录。用 [verify_curve_130.run](../../scripts/ci/verify_curve_130.py) 调用 `run("write", endpoint, base, record)`。独立曲线依次替换 XYZ、延伸区间、锁定起点。另一组使用 `"dual-write"` 修改一条引导线再延伸，保持三个交点。每步只提交一次，全部成功才显式保存并关闭，生成 `curve.json`。
3. 独立宿主的新目录接收保存件的同字节副本和原 `curve.json`，调用 `"read"` 或 `"dual-read"`。以 resolved 只读方式打开，检查原段 ID、特征名、配置、定义、采样、诊断及关闭后文件摘要。重开阶段不再次写入。首错由监督方保全原始记录和清理结果。

本地定向测试使用 `PYTHONPATH=src:tests:. python -m unittest test_curve_130 test_parametric_edits test_parametric_flange_api test_equation_guides`。
