# 工程图 Custom 质量单位公开门禁

候选基于远端孔表集成 `3e2e2ed7b7d1e579b9b3d72b9a3decc614ca1f59`。原 137 个写入域和 26 个 system 写后指纹保留。新域绑定 SOLIDWORKS 33.5.0、正常工程图上下文、完整九字段、五个原始 short 和十九个联动值。其他来源、目标和同值请求继续应用原规则。

| 方向 | 字段与目标原值 | 完整来源 SHA-256 | 完整写后 SHA-256 |
| --- | --- | --- | --- |
| `m/kg → mm/kg` | `mass_properties.length_unit = 0` | `8d0382b8a75b14ff07a9c609a8e5e544ec0c34c50c16cc46928d78199cf13168` | `a3999251da8b5e4261af722e7fdcba3a71c7203d75423b9dbd82e95ad5ff1a02` |
| `mm/kg → mm/g` | `mass_properties.mass_unit = 2` | `a3999251da8b5e4261af722e7fdcba3a71c7203d75423b9dbd82e95ad5ff1a02` | `39a4ff70cdf8b698f40a56393e07c845555c003079eb3582030556d9956d0c0e` |

私有候选 `3db5583cba8bae087c3019e3a58af38a41d7a838` 的 Console 1 运行通过四条组合。逐请求核对了 18,869 对原生调用、7 次预期 setter、14 次显式 resolved 打开、负控零 setter、源与另存文件哈希和自有进程真实退出。`mm/g → m/g` 与 `m/g → m/kg` 已在原公开范围内。[原生报告摘要、四边哈希和两份完整快照](../evidence/units-profile/drawing-mass-console1-20261201.json)

## 公开验收结果

Console 1 使用门禁 `0a25036a4f44f44a2aa535bc5f8457a0a318ce92` 和产品 `e28b915b3b8af3d0da6bcc673f5ff5fb20c5c460` 的原始 wheel。wheel SHA-256 为 `d7f188b6831779b34a144120e0731a8f8e3d224273d65ef11f58aef4675daa06`，175 个安装条目逐字节核对。[产品标准 CI 46541467360](https://github.com/YJBeetle/SWCLI/actions/runs/46541467360) · [门禁标准 CI 46543071269](https://github.com/YJBeetle/SWCLI/actions/runs/46543071269)

两条方向在 CLI、SDK、MCP 各完成一次。13,963 对原生调用帧证实 6 次写入各调用一次 setter，36 个负控零 setter。12 次 `OpenDoc7` 均显式请求 resolved，其中 6 次确认实际只读。每例均核对完整来源、另存哈希及持久快照。来宾与 daemon 停止回执均为退出码 0，进程句柄确认自有 SOLIDWORKS 和 CLI helper 实际退出。MCP 已关闭。两次盘点均空，VM 以 `running`、`Pause idle: off` 交回。

首轮在进入例程前报 `CLI frontend identity mismatch`，覆盖 0/6。零 CAD 探针复现 Windows venv 启动器 PID 8084 与实际 helper PID 2044 的差异，CLI 文件哈希一致。修订后的门禁直启实际 Python 映像，并校验隔离 venv、helper PID 和 CLI 哈希后，用原产品 wheel 复验成功。

| 成功原件 | SHA-256 |
| --- | --- |
| `host-report.json` | `d379da35418c606b3b6d7f413e4da5c7a83b682931bd4b047a0bdad266268d38` |
| `cli/public-unit-profile.json` | `5e323debaff523ab7d1075a95ba1eb60eedc88a6842b9b16455a2dc5db3163ed` |
| `cli/transport-events.jsonl` | `8fa06a8393cd390f1295221cfd6bccb620091f39083b68a6fbf9060988245357` |
| `daemon.stderr` | `cd15d38a01c5820ffa1a1511582047564be65e5d66ffdd604578ca115109986f` |

[35 份成功原件的清单哈希、六例图档哈希和独立首错索引](../evidence/units-profile/drawing-mass-public-console1-20261201.json)

## Windows 重放

在获分配的 Windows 交互会话中检查空闲进程、磁盘和实际安装路径。在独立环境安装上述 wheel 的 `[mcp]` extra，从上述门禁 SHA 的源码目录执行以下命令。原始 fixture 目录需包含私有运行的 `report.json` 及 `kind-3/step-006`、`kind-3/step-007` 的源图和另存图。门禁在启动 daemon 前校验报告 SHA-256 和四份图档哈希。

```powershell
$env:GITHUB_SHA = '0a25036a4f44f44a2aa535bc5f8457a0a318ce92'
python -I scripts/ci/run-unit-profile-public.py `
  --drawing-mass-combinations `
  --expected-native-image 'C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\SLDWORKS.exe' `
  --fixture-dir $nativeOriginal `
  --output-dir $newOutput
```

门禁经 CLI、SDK、MCP 各跑两例，并额外用新 CLI 进程读一次。每例核对完整快照 CAS、租约、stamp、未准入拒写、原生写入、另存和真实只读重开。在可写状态先验证反向组合仍拒绝。只读重开对同一反向目标验证实际只读拒写。空工程图显式请求 resolved，核实三个模型视图统计为零、关闭 view-only 与 Detailing，并记录 SOLIDWORKS 返回的 `actual=unknown` 及实际只读标志。最后核实完整持久快照、源与另存哈希、文档清空和相同的自有 host。

保留 `host-report.json`、`cli/public-unit-profile.json`、传输请求回执、daemon 原始记录和图档。报告首个业务失败及独立清理错误，按已保存的进程句柄确认自有 SOLIDWORKS 退出。清点本组进程后以原电源和自动暂停状态交还 VM。
