# 自定义绘图标准：单一原件的私有导入与重放记录

这是对旧候选 `3547c860d84aabf7411881d097bc374e45b461c3` 及后继 `5d2459237e84e898cffb18442c1c5e95b219df94` 的历史证据整理。它不注册原生业务操作，也不新增自定义 `.sldstd` 文件的公开加载、保存或写入能力。

SOLIDWORKS Windows 33.5.0 私有验证使用一份从一次性工程图经 UI 导出的真实原件。该原件的 SHA-256 为 `c158ba0270ae54dae73606254bf56850c20f919cfeaa52817023983f9a47d573`；UI 保存前显示的标准名为 `GB-修改`，而本次原件加载后的原生名称为 `SWCLI_UI_Seed`。不得从此单例推导文件名与原生名称的普遍规则。首次将 UI 名称作为加载后名称断言的尝试失败，原件保留。

独立 owned host 的两个工程图分别加载原件和第一次再导出的标准文件。对两次加载，原生注释大写见证从 `false` 变为 `true`；保存后和实际只读重新打开均读取为 `true`，名称均为 `SWCLI_UI_Seed`。第一次再导出的 SHA-256 为 `4dbe1154c6fd308afd1183529ba1f6106f0fa23fdfc0028a06d8cb78f0b7b055`。两个保存图纸的 SHA-256 分别为 `3e5304b31005ae7bd16175c42c3128a02c742105de91289c3888fe17e6d231d0` 和 `f2eab0ff05fb934af030be56087e772c7bb67ff0b20309bce1dd8f50cf774147`。

旧私有读取器在这个已加载自定义名称上仍观察到总体标准整数 `7`，并把该整数标成 `gb`。这个历史标签不能证明当前自定义标准是内置 GB；当前产品以名称与整数共同保护既有内置写入，并通过独立的 `document.drafting-standard-identity` 只读查询暴露原生身份。现有固定 snapshot 不含该大写开关，因此该次空 profile 差异不能替代实际大写见证。

原始证据保存在本地持久目录，不随仓库发布：

| 原件 | SHA-256 |
| --- | --- |
| `export-stable-3547c86-run1/original.zip` | `b603d7422cdf80dfbcaef4072b835fbeb9d9faddeebf8c8b13960f966057342b` |
| `uppercase-import-0b42eeb-run1/original.zip`（首次名称断言失败） | `d0e847e4fb15fc60e6146c9bc0f8cab2757ef1d73e8b041bdbef0d6cd4fb4cf3` |
| `uppercase-import-5d24592-run1/original.zip` | `2f079f87237ca88d27698d069489ba40818b53a9e083b70a01be920aed188c47` |
| `uppercase-import-5d24592-run1/independent-audit.json` | `bf9e0f1083c79548b642fda861b9823e3fe909c428e72161a6deddb623c6b8b2` |

这些相对路径均位于工作区 `.private/windows-validation/`。保留原始文件和失败记录；不要将验证用二进制作为伪造或通用夹具重新生成。

可以在不启动 SOLIDWORKS、不改原件的情况下复核第三个 ZIP：

```text
python scripts/ci/audit-custom-standard-uppercase-record.py --archive <原始 ZIP 的本地路径>
```

该只读审计固定验证原始 ZIP 摘要、两次加载和一次再导出的记录、成对原生 trace、大写见证、实际只读重开和四份文件的摘要；不是新的 SOLIDWORKS 实测。原始 driver 记录子进程退出码为 0，outer trace 记录 `ExitApp` 和 `WaitForOwnedProcess` 返回，但**没有保存 CAD 数值退出码**。本记录不升级为完整验收，不证明其他版本、任意自定义标准、公共 CLI/daemon 导入导出、任意字段联动或所有标准持久性。

与当前主线的关系：

| 旧候选中的范围 | 当前处理 |
| --- | --- |
| 原始整数和名称的公开只读观察 | 主线已有 `document.drafting-standard-identity`；这不等同公开导入。 |
| 不能把不匹配名称作为内置标准写入 | 主线的标准快照守卫和对应便携测试保留；不将本次原件加入写入白名单。 |
| `3547c860` 私有两段生成/导入 driver | 不移植。历史原始产物和首次失败保留在上述归档。 |
| `5d245923` 的两个输入、大写见证和实际只读重开 | 以前述固定 ZIP 的只读审计和便携正反例保留；不启动 CAD 或重放写入。 |
| CAD 进程数值退出状态 | 历史 trace 未记录数值，仍未知；不能从 wait 返回推定退出码为 0。 |
