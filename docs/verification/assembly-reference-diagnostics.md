# 打开装配后，哪些组件已加载

在一个三实例装配里移走第三个实例的零件文件。指定的两个实例都能加载，整机缺一件。SOLIDWORKS 仍返回 `ok=true`、`actual=resolved`、`matches_request=true`，同时给出 `api_errors=2`。这几个字段回答的问题不同。

| 需要确认的事 | 此例的结果 |
| --- | --- |
| 是否拿到了装配文档，打开模式是否匹配 | 成功，且实际只读 |
| 打开时有无原生错误 | `swFileNotFoundError`，警告位为 0 |
| 当前配置有哪些实例 | 2 个已加载、1 个压缩。压缩状态本身不说明原因 |
| 加载范围 | 整机 `incomplete`，指定组件对 `loaded` |
| 是否检查过干涉 | `interference_checked=false`。要检查某个姿态，仍需另行预检并运行扫描 |

## 先读回执，再查引用

已有活动装配时，从 `document list` 取得文档 ID 和更新戳，直接做诊断。只有需要打开一个新文件时才执行第一条。把路径、ID、戳和实例名换成本轮实际值。在远程连接上，文件路径属于宿主。

```console
swcli --session review document open example.SLDASM --read-only --mode resolved --explain-load --json
swcli --session review document diagnose --document d-abcdef --if-update-stamp 412 --assembly-references --json
swcli --session review document diagnose --document d-abcdef --if-update-stamp 412 --reference-pair Base-1 Rotor-1 --check-reference-files --json
```

- `load_diagnostics` 将 `api_errors`、`api_warnings` 分开解码，保留未知位。两个掩码中的 2 分别表示找不到文件和只读警告。`references_checked=false`。打开后先核对实际路径、模式和修改标志。只读装配也可能在打开时已标记为修改。
- `assembly_references.components` 按当前配置的完整实例名返回。`reported_path` 来自组件，`loaded_path` 来自可读取的模型文档。两个同源实例分别计数。`referenced_configuration` 和 `loaded_configuration` 有差异时保留两者。文档清单差集不能判定丢件。
- 用返回的 `name` 原文指定两条不同实例，嵌套名称含父级。读不到指定名称时保留 `not_found` 并把组件对记为 `unknown`。整机 `coverage` 与 `pair.coverage` 分别报告加载情况。轻化、压缩、虚拟组件等限制都要随结果一起交代。主动压缩也会导致覆盖不完整。
- CLI 的 `--reference-pair` 或 `--check-reference-files` 自动启用引用检查。SDK 和 MCP 的 `document.diagnose` 须显式传 `assembly_references=true`，另传 `reference_pair` 和 `check_reference_files`。文档 ID、预期戳属于请求上下文。`parametric=true` 需另发请求。默认打开和诊断不增加这些字段。

## 证据与限制

诊断只观察活动的非纯查看装配。每轮最多 1024 个实例，使用 `GetComponents(False)` 枚举当前配置下宿主给出的各层实例。不会加载缺少的子装配再猜测其子件。两次检查数量、名称、引用及源对象身份、文档状态和可选文件观察，出现变化即拒绝。本操作不接管选择、不重建、不切配置、不保存。对压缩或轻化组件不请求模型文档。原生接口说明见 [GetModelDoc2](https://help.solidworks.com/2024/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks`SOLIDWORKS.Interop.sldworks.IComponent2`GetModelDoc2.html) 和 [组件状态](https://help.solidworks.com/2025/english/api/swconst/SolidWorks.Interop.swconst`SolidWorks.Interop.swconst.swComponentSuppressionState_e.html)。

文件检查默认关闭。开启后仅检查同目录、普通本地的零件或装配文件，每轮每条路径至多读取前 1024 字节，区分缺失、不可读、空文件、LFS 指针、冲突标记等。`present` 仅表示检查范围内未发现上述问题。对未加载且报告其他目录的实例，符合条件时单列同名文件线索 `sibling_candidate`，保留原路径和 `out_of_scope`。不会据同名推断引用身份、搜索外部目录、下载 LFS 对象或修复引用。外部库和 Toolbox 依赖未作专门归因。

## Windows x64 原生对照

在 SOLIDWORKS 2025 SP5（33.5.0）默认配置下使用独立空实例和自建副本。基础装配含同一零件的两个实例。原件的 SHA-256 为 `b737e9853596fb7aea5418f41cdb364719da1fa4fae9397ec459357e8f0b1e98`，零件为 `898299deb98fdccb41f64aeb43c4a3f06a97f5d74371ab75f403d65d137e552a`。三种损坏条件分别用新副本。恢复时重新放入原零件，换进程重开。

| 条件 | 打开错误 / 警告 | 模式 | 打开后已修改 | 整机 / 组件对 | 实际观察 |
| --- | --- | --- | --- | --- | --- |
| 正常、恢复 | 0 / 0 | resolved | 否 | loaded / loaded | 两实例均加载 |
| 移走零件 | 2 / 0 | unknown | 是 | incomplete / incomplete | 均压缩，同名路径 missing |
| LFS 指针 | 0 / 0 | unknown | 是 | incomplete / incomplete | 均压缩，lfs_pointer |
| 含合并冲突标记的文本 | 0 / 0 | unknown | 是 | incomplete / incomplete | 均压缩，conflict_marker |
| 主动压缩一个实例 | 0 / 0 | resolved | 否 | incomplete / incomplete | 一个加载，一个压缩，两条路径均 present |
| 嵌套子装配 | 0 / 0 | resolved | 否 | loaded / loaded | 子装配及两个子实例均加载 |
| 第三实例缺件 | 2 / 0 | resolved | 是 | incomplete / loaded | 两个指定实例正常，第三实例压缩、同名路径缺失 |

`seed22901` 用公开 SDK 建立基础装配。主动压缩、嵌套、混合缺件的制样使用独立原生程序。各组读取均经 SDK。混合缺件组又在同一会话用 CLI `main` 和 MCP 桥接层对同一个 daemon 发出独立诊断请求，三份引用结果完全一致。此处 MCP 使用 `DaemonBridge.call("execute", ...)`，未经过外部 stdio 服务。诊断前后文档清单、修改状态、更新戳及文件摘要一致。

首次缺件试验 `lost22903` 保留了打开时已经修改的文档，正常停机被拒绝，监督器强制回收自有进程。该轮失败。后续仅由测试程序在专用、隔离、只读副本上复核独占、修改来源和文件未变后丢弃该副本的内存状态。实际用户文档应保留现场，诊断不会代为丢弃修改。

## 回执索引

所有原件均核对 ZIP CRC 和摘要。下表列出本地专项对应的产品提交。每组程序使用从对应提交构建并核对过的 wheel。三份专项 wheel 的版本字段仍为 0.6.0，均未用于发布。发布包的验证另见其发布记录。

| 试验 | 提交 | CAD / 任务 | 原件 ZIP SHA-256 |
| --- | --- | --- | --- |
| `seed22901` | `6d7e27ce` | 0 / 0 | `8adaa2e2cea6713453eb50a9d9467ff23be0f098df8d0a7f90f51ccb20c78323` |
| `full22902` | `6d7e27ce` | 0 / 0 | `bad8d15fc8387db5cc06746993cbb2c153aab4dcdd3e8cbc2fb3cafdf21de43a` |
| `lost22903` | `6d7e27ce` | 1 / 1 | `a442d8f4ea5e5f34b37cdf5ae342cdc3df0c53e30eb2f59a646c0eb4625763cc` |
| `lost22911` | `d0383924` | 0 / 0 | `8bf3828b9b8621b4e72385ad4b57ed629de018e9684557fea271d4eed39e60e6` |
| `pointer22912` | `d0383924` | 0 / 0 | `c470d66d1b9c2258f150c143086c1b74aa0771daf2492cda20804165112546cf` |
| `conflict22913` | `d0383924` | 0 / 0 | `0ac1b390581514e50831f9b9856ddfacb6e4a1889c5d4833a7a61eaeb1b2edda` |
| `restore22914` | `d0383924` | 0 / 0 | `68239b62f3e39de5a3f520cd7157af7ad065a6be3ed6cc170d9a1a7903f633db` |
| `suppress22915` | `d0383924` | 0 / 0 | `19b963b632341665ba21cbc9985cf30034292e7f27da592909e57997f2a53c11` |
| `readsup22917` | `d0383924` | 0 / 0 | `6554ef3fb59479168b3618ed926ec6333ba8aa29a025213b8f062664810a7c72` |
| `nested22916` | `d0383924` | 0 / 0 | `7d5e308871cd1a541e1f1642addcc37c0ef375d3503e7c2ef11833865d4f0a5e` |
| `readnested22918` | `d0383924` | 0 / 0 | `3ce5c0e43f007bb9145627c753dfecce425d691b7b23f313a0ef9800afbad307` |
| `seedmix22919` | `9609cd9f` | 0 / 0 | `2612218f1061a2c66ff73fb471c22ef465218e5daa6d43c2bd6d749ead7742ff` |
| `readmix22920` | `9609cd9f` | 0 / 0 | `ed89aae92db86f9c68bb898c936e6081e5a5f0deb9171b41ec2cdbce17419750` |
