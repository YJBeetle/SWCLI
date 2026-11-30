# 工程图 Custom 质量属性组合候选

基线为 SWCLI `30ea9f204baaafaf8403d706b9c7b83c6f6ff131`。已有 [原生验收 42935636514](https://github.com/YJBeetle/SWCLI/actions/runs/42935636514) 在 SOLIDWORKS 33.5.0 上证明三条公共通路各完成 139 步，每条通路覆盖同一份 137 个精确准入域。零件、装配、工程图分别有 45、45、47 个不同域，工程图的质量属性长度和质量单位各有两个精确来源/目标域，尚不能据此承认两个字段的交叉组合。具体原件与复核方法见 [原生验收记录](units-public-success-42935636514-review.md)。

第一批选工程图 Custom 的质量属性长度 `mm/m` 和质量 `g/kg`。这是既有枚举值的来源组合增量。每条边只写一个字段，按 `(mm,g) → (m,g) → (m,kg) → (mm,kg) → (mm,g)` 顺序执行。SOLIDWORKS API 对两个质量属性字段均要求 Custom，当前候选仍使用现有单字段 setter。 [SOLIDWORKS 2025 Document Properties > Units](https://help.solidworks.com/2025/english/api/swconst/dp_units.htm?format=P&value=)

## Fixture 与验收入口

候选创建一份 first-angle 工程图和一个作为前台对照的空白零件。只接受上次审计使用的安装目录 `data/templates/gb.drwdot`，SHA-256 为 `8662d4f8719a39fb18ebdc9e1cf363a71162c1c0c6d660db5ce04fe118d25783`。保存后的工程图必须读到完整 IPS 指纹 `e0e8dd1ba1ea97695218c12d989d6e1e57a52bb9727c77a3ee0352d83adcbb99`。两次 system 准备按已审核的 `IPS → MMGS → Custom` 完整 before/after 指纹执行。若 Custom 的质量属性长度或质量尚未处于 `mm/g`，先逐项原生保存并只读重开来建立锚点。报告区分两条已审核的 system 准备、最多两条锚点准备和四条组合边。

在统筹安排的 Windows 窗口，从候选提交的仓库根目录运行。Python 环境应已安装同一候选源码（隔离模式可导入）及该项目的 Windows 依赖。使用新的输出目录，保留完整输出。

```powershell
$sw = 'C:\Program Files\SOLIDWORKS'
$evidence = Join-Path $PWD 'evidence\units-drawing-mass-combinations-native'
$env:GITHUB_SHA = (git rev-parse HEAD).Trim()
$template = & python -I scripts/ci/gate_support/drawing_template.py --program-data $env:ProgramData --installation $sw
if ($LASTEXITCODE -ne 0) { throw 'Drawing template discovery failed' }
python -I scripts/ci/calibrate-document-unit-profile.py `
  --swconst (Join-Path $sw 'swconst.tlb') `
  --drawing-template $template `
  --output-dir $evidence `
  --drawing-mass-combinations
if ($LASTEXITCODE -ne 0) { throw "Unit candidate failed. Preserve $evidence" }
```

先核实际 swconst 类型库的字段和目标值、SOLIDWORKS 33.5.0 与工程图上下文。读到审核过的 Custom 后一次冻结整条候选计划。每条候选边记录完整 9 字段、原始 GetUnits 5 值和 19 项联动的前后快照及来源指纹，和生产准入表逐条比对。若四边已全部准入，停止并报告候选没有增量。

每条未准入边先用实际 DocumentRegistry、租约和 stamp 经公开操作分派验证 `UnitProfileCalibrationRequired`、零 mutation，重读完整快照、上下文与源文件哈希。随后私有 setter 只运行一次。每条边保存一份独立 `.SLDDRW`，关闭后只读重开，要求完整快照与预期一致。四条组合边的只读负控使用该字段的反向值，要求真正会改变值的请求在写前被拒绝。只读负控后重读完整快照并再次核源/目标哈希，再按原流程以可写方式重开继续下一边。最后必须回到完整 `mm/g` 锚点，目录为空，正常退出被持有句柄确认，前后 PID 清单一致。

保留 `report.json`、`trace.jsonl`、`worker.stdout`、`worker.stderr`、初始工程图和所有 `kind-3/step-*/source.SLDDRW`、`target.SLDDRW`。每次调用仍受 600 秒、整组 1800 秒约束。首处失败保留原始回执，终止该轮候选。候选的 macOS 定向测试和未来 Windows 私有原件分别记录。生产准入仍需审核精确域并执行公共验收。

本地验证运行了 138 项单位相关测试，其中 137 项通过，1 项 Windows 专用测试跳过。覆盖新增入口的单 worker 分派、四条边的完整值与回环、公开拒写后的只读核对、首错停止、非目标漂移拒绝保存及真正反向只读负控。Python 3.9 语法和 diff 检查通过。Windows 原生保存重开待执行。
