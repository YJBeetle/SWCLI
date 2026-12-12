# OpenSCAD 矩形拉伸离线实验

从仓库根目录运行，标准输入是可选的毫米常量声明和一条 OpenSCAD 矩形拉伸语句，标准输出是可以独立检查的 SWCLI 批处理 JSON。

```sh
printf '%s\n' 'linear_extrude(height=10) square([40,30],center=true);' |
  python -I scripts/dev/scad-rectangle-batch.py --unit mm
```

这是开发用脚本。它只匹配输入字节，不调用 OpenSCAD、执行源代码、加载引用文件或连接 SOLIDWORKS。它没有增加公开 CLI、SDK 或 MCP 操作。

## 输入与映射

唯一几何语句为 `linear_extrude(height=D) square([W,H],center=true);`。D、W、H 均可填写正十进制字面量或已声明的常量名。允许标记间的 ASCII 空白。必须显式声明 `--unit mm`，表示每个源单位等于一毫米。源文件最多 4096 字节。

在拉伸前可写最多三个 `名称 = 数值;` 声明。名称区分大小写，以 ASCII 字母开头，后续只允许 ASCII 字母、数字或下划线，总长至多 32。保留字、重复声明、未定义或从未使用的名称均会报错。同一名称可用于多个尺寸。每个名称只能通过 `-D 名称=数值` 或 `--define 名称=数值` 覆盖一次，覆盖只对本次转换有效，不能引入新名称或掩盖无效默认值。

数值必须是正十进制字面量，小数点两侧均需数字，且可在 JSON 数值往返中保留十进制值。声明和覆盖中的值都不能引用另一常量。脚本拒绝单位后缀、指数、表达式、注释、额外参数、变换和多条几何语句。出错时退出码为 2，诊断写入标准错误，不输出部分计划。

- 第一步 `sketch.rectangle` 在前视面生成原点居中的 W × H 矩形。省略 `center=true` 会改变矩形的原点，因此不接受。
- 第二步 `feature.extrude` 通过 `{"$ref":{"step":1,"field":"sketch.sketch_id"}}` 引用第一步的草图，按默认方向单向拉伸 D。示例期望在标准空白零件中得到 X 范围 ±20 mm、Y 范围 ±15 mm、Z 范围 0–10 mm。

计划没有保存步骤，也没有创建驱动尺寸或完全约束。独立执行计划会修改目标零件，必须另行确认空白可写零件、标准前视面坐标方向、租约及更新戳。已有实体可能受默认合并行为影响。详见[矩形到拉伸的批处理契约](../../docs/design/batch-references.md#rectangle-to-blind-boss)。

## 离线检查

[完整参数化输入](scad-rectangle-40x30x10.scad) 的默认输出与开头的字面量示例逐字节一致。使用当前检出的开发环境运行以下命令，可在新临时目录里保留两份计划。

```sh
set -e
out=$(mktemp -d)
source_file=scripts/dev/scad-rectangle-40x30x10.scad
python -I scripts/dev/scad-rectangle-batch.py --unit mm < "$source_file" > "$out/default.json"
python -I scripts/dev/scad-rectangle-batch.py --unit mm -D depth_mm=2.5 --define width_mm=12.25 -D height_mm=7 < "$source_file" > "$out/override.json"
for plan in "$out/default.json" "$out/override.json"
do
  python -m swcli batch-check "$plan" --json
  python -I scripts/dev/estimate-batch.py "$plan"
done
```

默认 40 × 30 × 10 mm 的理论体积为 12000 mm³，表面积为 3800 mm²，质心为 (0, 0, 5) mm。覆盖后的理论体积为 214.375 mm³。估算器还会独立检查几何尺寸及容差。常量只用于生成数值，修改后需重新转换，不会在零件中建立同名变量。

运行 `python -m unittest discover -s tests -p 'test_scad_rectangle*.py'` 检查转换、参数覆盖、批处理校验、离线估算和模拟传输。这些检查不会建模或测量原生几何。下面的 Windows 入口默认使用字面量示例。

## 独立 Windows 验收入口

仅用于安装待验 wheel 的专用原生 AMD64 Windows 执行器，沿用 [CLI 批处理验收](../../docs/design/batch-references.md#rectangle-to-blind-boss) 的 SOLIDWORKS 33.5.0、独占隐藏进程及运行目录要求。此入口会创建并保存新的零件。PowerShell 示例中的输出目录必须尚不存在。

```powershell
python -I scripts/ci/verify-scad-rectangle.py --output "$env:RUNNER_TEMP\scad-rectangle"
```

如需单独验证上面的具名常量样例，显式添加 `--parameterized` 并指定另一个新目录。此模式只接受仓库中的固定样件，不接受外部路径或尺寸覆盖。

```powershell
python -I scripts/ci/verify-scad-rectangle.py --parameterized --output "$env:RUNNER_TEMP\scad-parameterized"
```

参数化模式在启动宿主前核对样件 SHA-256。发送批处理前及最终审计时再次核对样件。此模式的 `scad.intent.json`、`scad-hashes.json` 和 `scad-audit.json` 均记录 `fixture` 摘要，应与 `source` 对应的输入副本摘要相同。

验收器把固定示例写入 `prism.scad`，用隔离 Python 子进程运行本页转换器并保留原始 `scad-output.json`。验收器单独追加保存步骤得到 `scad-plan.json`，该路径应出现在 `batch.intent.json`。原有 `plan.json` 只作对照。发送前检查输入、转换器、输出和计划摘要，发送后按 `wire.json` 和原始请求、响应逐步比对操作、尺寸及第一步真实返回的草图 ID。

原批处理验收仍检查请求和回执、关闭重开、旧 ID 拒绝、草图归属、四边、拉伸定义、体积、面积、质心、诊断和只读关闭。业务完成后的 `scad-audit.json` 记录摘要及三步对应关系，整轮还须核 `report.json` 的成功状态、CAD 与 daemon 数值退出和清场。脚本存在或离线测试通过均不能证明 Windows 验收成功。
