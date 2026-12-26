# 在原草图段上修改三维方程曲线

本批扩展 `document.set-curve` 的显式计划。旧调用维持原有的系数、限定引导线和 [0, 1] 内裁剪规则。Windows 公开 SDK 已对独立曲线和双引导线放样分别完成编辑、显式保存及独立只读重开。独立曲线首轮脚本在保存后检查失败，后续只读补证单列。既往[延伸区间的私有重开](guide-domain-reopen.md)和[十二次曲线的公开检验](guide-twelfth-public.md)各自只覆盖其记录的输入。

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

## 首轮保存后失败与只读补证

独立曲线 writer 原始归档 SHA-256 为 `3db8df1eefd6503a8caed121dfc3cf2540dbd48ef42643e51cea8f0da1996548`。同一会话中段 ID [1, 2]、配置、草图名、全局变量 rise=3 一致。初始和三次编辑后更新戳依次为 156、172、188、204。XYZ 替换、参数域延伸至 [−0.01, 1]、起点锁定各自的 SDK 回执均记录 setter 和强制重建完成。按 Y 反推 t 核对三处内部采样，四帧最大偏差约 0.00003137 mm。锁前后长度约 23.52662408 mm，原生端点和内点在 1e−9 m 内一致。

保存返回成功，错误与警告为 0，保存前 `document` 含文档 ID，`modified=true`。保存后 `document_after` 记录相同路径、标题、类型和更新戳，`modified=false`，不含文档 ID。旧脚本误索引该字段导致 KeyError。停止请求因活动文档被拒，监督强制清理，CAD 退出 1，原轮失败。两种 writer 现在均从保存前记录核对注册身份，并核对保存后原生状态和路径。

只读补证使用 [recover_curve_130.py](../../scripts/ci/recover_curve_130.py)。从仓库根运行 `python -m scripts.ci.recover_curve_130 <原归档> <已核定的原归档SHA256> <新目录/curve.json>`。脚本按原始请求、响应、文档、租约和几何复核完整序列，只创建元数据文件，保留 `writer_passed=false`。由监督方把原归档中 48,739 字节的 `specimen/curve.SLDPRT` 同字节副本放进新目录，SHA-256 为 `0277a39302132d0fd4feb3bb8976199e6331d0de872d166b4860021a0833d97b`。不要复制锁文件。仅执行 `read`，核对保存前末帧的长度、两端和三个内部采样。此步骤不重复执行 writer。

## 原生补证与双引导线实测

以下四份原始归档属于监督记录中的构建 157。每份归档的 CRC 均通过，任务退出值与对应 SOLIDWORKS 进程退出值均为 0，无强制清理记录。三个 SDK 阶段的宿主版本均为 33.5.0，停止请求成功，worker 退出 0。两组 reader 都是新进程，实际以 resolved、只读、非 view-only 方式打开，SDK 仅调用文档列表、打开、诊断、关闭和再次列举。诊断完整健康，`needs_rebuild=0`，文档未修改，关闭后列表为空。

| 阶段 | 原始归档 SHA-256 |
| --- | --- |
| 独立曲线补证 curveback1571 | `52d73c277c7cff9dfda7494647c622292d08d97bfb8ba399f1db09efd899ab54` |
| 双引导线制样 directcurvedual1572 | `38b632219471b926308767a9399223f11037d8bd144b65d193de0fe2f73bcacb` |
| 双引导线写入 dualw1573 | `216fd8ba6fab075e4f9b1a34ec64bf69ca3494a61b74ba2c2dc174425cba61b2` |
| 双引导线重开 dualr1574 | `fe52e63f4eaa6cdc00d22ceade1db3b3de641855a308225e8f4b78ad1bf8d325` |

### 独立曲线的补证范围

curveback1571 使用原 writer 保存件的同字节副本和从原回执恢复的 `curve.json`，元数据 SHA-256 为 `f1caa0d776515d9c1b0ba1e1960c3f226db9d4d8ce963e6b1ca77fb88e763382`。重开后完整 `parametric` 对象与保存前末帧相等，包括默认配置、3D草图1 的局部段 ID [1, 2]、变量表达式、三个坐标表达式、区间 [−0.01, 1]、锁定 [true, false]、长度、端点、三个内部样点和戳 204。关闭后的零件与原保存件逐字节相同。

这证明独立单段曲线的写入结果已持久化。原 writer 的脚本错误、强制清理和退出 1 保留，未重做三次编辑。该样件没有下游放样，不能作为单引导线放样验收。原 writer 的调用完成情况依据 SDK 回执，缺少单独的原生逐调用追踪。

### 双引导线只修改其中一条

directcurvedual1572 通过独立原生夹具创建目标实体和对照实体，三个半径 0.7 mm 的圆截面分别位于 Y 为 0、15、30 mm 的平面。两条引导线各有三个实测交点，第一条的 X 依次为 2.7、2.9、2.7 mm，第二条为 1.3、1.5、1.3 mm。制样阶段核实放样作用范围、三个截面和两条引导线，释放选择访问并复核恢复状态。保存错误、警告均为 0。输入件 SHA-256 为 `4b033872838bbd73fb793290511d7dcade81f1ddf3573129a132262700c92a5b`。制样属于原生夹具，公开 SDK 从已保存件的独立副本开始。

dualw1573 的两张三维草图内段 ID 均为 [1, 2]。请求绑定同一文档、租约、配置、3D草图1、段 ID 和逐步更新的戳。第一次在原 X 表达式 `2.7+0.8*t*(1-t)` 上增加 `0.1*t*(1-t)*(t-0.5)`，Y 与 Z 保持 `30*t` 和 `0`。第二次将参数域从 [0, 1] 延至 [−0.01, 1]。戳从 181 到 210 再到 239。每个请求的原生追踪均有一对 `SetEquationParameters2`、一对 `ForceRebuild3` 和六对 `ISurface.IntersectCurve2` 起止记录。后者对应写前、写后各三个截面。新起点为 (2.6924351, −0.3, 0) mm，原 Y=0 的交点落在延伸后的曲线内部。第二条引导线的完整观察结果在初始、两次编辑和重开时相同。

显式保存成功，错误、警告均为 0，保存后文档干净，戳为 239。dualr1574 打开的副本与 writer 保存件逐字节相同，零件 SHA-256 为 `c3e28e2a5f474060625466701145af2c326641ccbc7eeb1caccbf0c17199ae54`。重开时完整 `parametric` 对象与 writer 末帧相等，目标曲线长约 30.30365887 mm，两个参数锁均为 false。

原生求交发生在写入宿主，追踪没有逐项返回坐标。reader 未重新求交或重新访问放样定义。此轮没有测量整个放样面、对照实体编辑后的几何差异或跨进程持久引用，也没有修改第二条引导线。不能据此推断非圆截面、通用放样创建、作用范围修复或错误 71 的成因。公开客户端实机证据仅覆盖 SDK，CLI 和 MCP 仍为本地传输测试。
