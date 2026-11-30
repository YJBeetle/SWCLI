# 自定义绘图标准的私有 Windows 候选

基于 SWCLI main `30ea9f204baaafaf8403d706b9c7b83c6f6ff131`，只验证一份真实 `.sldstd` 在 SOLIDWORKS 2025 revision `33.5.0` 工程图中的识别、加载、保存与重开。目前提供独立夹具生成与导入验收两段入口及便携反例。原生验证由主线统一排程。

官方 VBA 示例同时读取总体标准整数和 `swDetailingDimensionStandardName`。自定义标准加载后的整数可以描述它派生自哪个内置标准。因此 `8` 可以作为原有枚举观测，整数 `1` 至 `7` 本身不足以区分当前有效名称。`GetDraftingStandardNames` 的通用说明较宽，官方加载示例明确说该调用在示例里只列随软件提供的标准。验证记录实际返回的列表，在声明名称与列表冲突时停下。名称和 getter ID 均以原生观测为准，名称不从路径推断，ID 从实际安装的 `swconst.tlb` 提取。 [官方加载及名称示例](https://help.solidworks.com/2024/english/api/sldworksapi/Change_Drafting_Standard_to_Custom_Example_VB.htm) · [名称列表 API](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~GetDraftingStandardNames.html)

`LoadDraftingStandard` 以文件路径为参数并返回布尔值。`SaveDraftingStandard` 导出当前自定义标准到文件。验证分别要求严格 `True`，然后读取名称和固定关联 profile。两次成功返回也需要保存 `.SLDDRW`、关闭、只读重开后取到相同配置。 [加载 API](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~LoadDraftingStandard.html) · [导出 API](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~SaveDraftingStandard.html)

实际对照范围是已有 `drafting-defaults-v1` 的 A18 七项、总字体、长度单位、工程图五项显示设置及四个基础标准 option。记录其中所有差异，不用名义上的基准枚举代替实测设置，不把采样 profile 当作完整文件解析或全部细节联动。没有应用自定义文件的公共路径，也没有给旧命名转换添加新元组。原公共命名接口继续使用既有固定 profile 和数值逻辑。如果 Windows 证实自定义名称保留内置整数，应先验证公共写入怎样可靠区别两者，再开放自定义写入口。 [绘图标准联动说明](https://help.solidworks.com/2023/english/SolidWorks/sldworks/HIDD_OPTIONS_DRAFTING_STD.htm)

## 真实输入

使用已由 SOLIDWORKS 导出的自有自定义标准。在计划中的 Windows 会话准备一份对照文件时，在一次性工程图中复制或另存一个有明确名称的自定义标准。建议以 GB 为基准，调整一项按官方覆盖表可导出的注释设置，然后通过“保存到外部文件”导出。记录 UI 的完整标准名称、派生标准、改动字段、版本、文件名和 SHA256。测试中的不透明假字节只用于便携故障注入。

原件放到普通本地 `C:\Workspace` 子目录，例如 `C:\Workspace\SWCLI-inputs\SWCLI_Custom_GB.sldstd`。新文件名用 ASCII 字母、数字、点、横线或下划线。实际 UI 名称可为 Unicode。入口要求源文件是非重解析点的普通文件，1 字节至 16 MiB，精确 SHA256 与独立声明名称。报告目录不要存放私人样件。

## 第一阶段：生成可移交的真实夹具

在同一候选分支的干净检出使用下面的生成入口。它使用一个新建、空的 owned SOLIDWORKS 进程，创建并保留一份 GB 工程图基线。只翻转 `drafting-defaults-v1` 已可读、A18 已验过的 `bent_leader.enabled` 开关，使用安装 TLB 校核 `(375, 0)`。以注释设置作为导出可携带的见证字段，因为官方说明把注释列入标准文件，把其余部分设置留在图纸模板。 [标准文件覆盖和 UI 操作](https://help.solidworks.com/2024/english/SolidWorks/sldworks/HIDD_OPTIONS_DRAFTING_STD.htm)

先翻转开关是为了遵守 COM `CopyDraftingStandard` 的当前自定义标准前提。修改内置标准的细节可能使 SOLIDWORKS 自动产生修改后的名称。程序读回并要求当前名称已变成非内置名称，然后只调用一次 Copy，名称由入口为本次生成。官方 COM 文档未保证 Copy 会选中新名称。候选必须读回完全一致的新名称和保留的关联设置，才调用一次 `SaveDraftingStandard`。其后的完整原生名称、固定 profile、图纸状态均要与导出前一致。 [CopyDraftingStandard](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IModelDocExtension~CopyDraftingStandard.html) · [修改内置标准及导出说明](https://help.solidworks.com/2024/english/SolidWorks/sldworks/c_customizing_drafting_standards_oh.htm?format=P&value=)

```powershell
$head = (git rev-parse HEAD).Trim()  # 与交接的生成候选 SHA 核对
$tlb = 'C:\Program Files\SOLIDWORKS\swconst.tlb'
$template = 'C:\Program Files\SOLIDWORKS\data\templates\gb.drwdot'
$generation = 'C:\Workspace\swcli-custom-generation-r1'
python -I scripts/ci/verify-custom-drafting-standard.py `
  --expected-head $head --output-dir $generation `
  --swconst $tlb --drawing-template $template --generate-fixture
if ($LASTEXITCODE -ne 0) { throw 'Generation stopped. Retain its first failure and inspect the report.' }
$receipt = Get-Content -LiteralPath (Join-Path $generation 'fixture-receipt.json') -Raw | ConvertFrom-Json
```

成功后才会写 `fixture-receipt.json`，其中有导出路径、SHA256、原生名称、整份关联 profile、开关的前后值、版本和关闭后未变化的源图纸哈希。`custom/report.json` 还有原始 GB、修改后、复制后、导出后四份完整观测。失败时用 `report.json`、`custom/report.json`、trace、driver receipt 和 manifest 保存首因，不移交部分生成文件。阶段结束关闭一次性图纸和 owned 宿主。

如果改动后没有可确认的自定义名称，或 Copy 没有明确选中新名称，保留 COM 阶段证据。Windows 排程内另做一次 UI 生成。用相同 GB 模板新建一次性图纸，另存为本地基线并记录 SHA256。在 **文档属性 → 注释** 切换折弯引线，应用后在 **文档属性 → 绘图标准** 确认修改后的 GB，点击 **复制**，输入一个唯一名称，在总体标准列表明确选中新名称。确认折弯引线仍是所需值后，回到 **绘图标准 → 保存到外部文件** 导出一次。记录界面显示的完整名称、开关前后值、版本和 `.sldstd` 哈希。关闭图纸时丢弃文档修改，再核基线哈希。UI 导出的文件和 UI 观测可以交独立导入验证，整份原生 profile 由导入验收读取。

## 第二阶段：独立导入及持久化验收

先收尾生成阶段。可检出既有 `e4116c45a055339fe504b896df646794335b5555` 或使用生成候选的同一导入入口。生成阶段保留原件，第二段会自行校验并复制它。通过 COM 成功生成时，直接从 `$receipt` 取 `$fixture = $receipt.fixture.path`、`$sha = $receipt.fixture.sha256`、`$name = $receipt.native_name`。使用 UI 时从实际记录取三者。Windows 上为第二段分配新的空 owned host 和输出目录。

在精确候选提交的干净检出中运行，使用有 `pywin32` 的 Windows Python。先关闭 SOLIDWORKS，入口会拒绝已存在的 SLDWORKS 进程。只使用本次新建的空 owned host 和两个一次性工程图。以实际安装的 `.tlb`、GB drawing `.drwdot` 和真实 fixture 替换变量。

```powershell
$head = (git rev-parse HEAD).Trim()  # 与交接给出的候选 SHA 核对
$fixture = $receipt.fixture.path
$sha = $receipt.fixture.sha256
$name = $receipt.native_name
python -I scripts/ci/verify-custom-drafting-standard.py `
  --expected-head $head `
  --output-dir 'C:\Workspace\swcli-custom-standard-r1' `
  --swconst 'C:\Program Files\SOLIDWORKS\swconst.tlb' `
  --drawing-template 'C:\Program Files\SOLIDWORKS\data\templates\gb.drwdot' `
  --fixture $fixture --fixture-sha256 $sha --expected-name $name
```

`custom/` 保留已校验的加载副本、唯一导出的 `.sldstd`、两个保存图纸、报告和 trace。`custom-driver/` 保留子进程授权、限时、stdout 和 stderr；父级 `report.json` 记录 owned host 清理，`manifest.json` 绑定源码 SHA 和文件 SHA256。先加载原件的副本，导出到工作目录中的新文件，再在另一份新工程图中加载本次导出的同名文件。两次读回都要复现精确原生名称与同一固定 profile，并且和各自保存及只读重开结果一致。任何失败保留首因与已记录 mutation 意图，停止后续阶段。复用现有 600 秒单调用、1800 秒 worker 限时，使用父 STA 传入的 COM 能力。原件、安装模板和每次输出均列入哈希校验。

COM 生成成功后，在两个阶段都成功退出的前提下，可用下面的只读命令复核独立导入是否复现生成 profile。UI 路径用实际记录的开关值对照独立导入报告的同一字段。

```powershell
@'
import json
import sys
from pathlib import Path

def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)

gen, imported = (json.loads(Path(path).read_text(encoding="utf-8")) for path in sys.argv[1:])
if imported.get("success") is not True or len(imported.get("cases", [])) != 2:
    raise SystemExit("independent import did not complete")
first = imported["cases"][0]["custom"]
if first["input"]["sha256"] != gen["fixture"]["sha256"] or first["name"] != gen["native_name"]:
    raise SystemExit("generation and import fixture identity differ")
if canonical(first["readonly_profile"]) != canonical(gen["profile"]):
    raise SystemExit("generation and independent readonly profile differ")
print("fixture SHA256, native name and generation profile matched the independent readonly import")
'@ | python - (Join-Path $generation 'fixture-receipt.json') 'C:\Workspace\swcli-custom-standard-r1\custom\report.json'
```

便携验证只需运行下面几组。成功原生结果只适用于这一个文件、工程图类型、实际安装环境和记录的字段。零件、装配、其它版本、自定义标准管理及全面设置等同性另需证据。

```sh
PYTHONPATH=src python -m unittest discover -s tests -p 'test_custom_drafting_standard_calibration.py'
PYTHONPATH=src python -m unittest discover -s tests -p 'test_document_properties_calibration*.py'
PYTHONPATH=src python -m unittest discover -s tests -p 'test_document_drafting_standard*.py'
PYTHONPATH=src python -m unittest discover -s tests -p 'test_document_preferences_schemas.py'
```

本候选定向便携结果共 207 项通过。其中自定义生成及导入 12 项、原校准/worker/CI 149 项、标准适配器与 host 28 项、偏好 schema 18 项。生成反例分别覆盖名称不明确、复制或导出前停止、源图纸字节漂移与夹具替换。导入反例覆盖整数 GB7 与自定义名称并存、输入哈希、worker 参数绑定、`False`/非布尔返回、首错、只读名称漂移及导出重放。
