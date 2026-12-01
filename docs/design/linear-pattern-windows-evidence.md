# 固定单方向直线阵列 Windows 公开验收

2026-12-01 在原生 Windows Console 1、简中 SOLIDWORKS 33.5.0 验收。
产品提交为 `ea83b304124ebba27c88e91a78af2228a5344d12`，基线为
`f79bdb63a83a953bde6b784288654af615cf0dea`。验收范围为 60 × 30 × 10 mm
单实体盒、中心处直径 4 mm／深 4 mm 的盲孔 Cut 种子，以及 Y=15、Z=0
的精确方向边。只有 +X、10 mm 节距和总数 3。
[公开门禁说明](fixed-linear-pattern.md) · [通过的标准 CI](https://github.com/YJBeetle/SWCLI/actions/runs/46568101029)

## 原件索引

原件位于候选工作树本地归档 `.task-evidence/public-console1/`。
`save/modeling.json`、`reopen/modeling.json` 及各自的 `modeling-events-*.jsonl`
保留 CLI 请求、原生回执和阶段终态。`NATIVE-SHA256SUMS` 涵盖原件、预检、
退出码和终态，已在宿主端逐项复验。
早期私有探针的 `ICE` 显示类型误判保留在
`.task-evidence/private-ICE-first-error.jsonl`，当时未调用阵列创建。

| 文件 | SHA-256 |
| --- | --- |
| 实际安装的候选 wheel | `5cea38863bf9817717f4a0da0e12dadf4b018d87078c193acb2a0b59951ac9e5` |
| 候选完整 Git bundle | `505f64bde5ec49164937f77d67ad4320b4ccc14c92f63aea8f46a5902dc25136` |
| `save/pattern.SLDPRT` | `f1f4ddfe68ce3f2dbb17937d5c36aa2309a65dbbecf9f35f993f2cdfee934fe9` |

## 拒绝与创建

| 对照 | 实际结果 | 请求 ID |
| --- | --- | --- |
| 非持有会话和无效租约 | 两次 `DocumentLeaseConflict` | `73aa9bea-d616-426b-9431-d2f348697030`、`de4937ee-34b2-475f-80df-58444eea0697` |
| 9 mm 节距 | `ValueError` | `918782cd-c203-4d01-ad65-ae7fe67206c9` |
| 总数 4 | `ValueError` | `cfbe45c3-7851-4e2d-b8ec-07e2302c2ac6` |
| 错种子 | `RuntimeError`，三项 mutation 标记均为 false | `2a66f690-4984-4f96-8093-1e293d0669ba` |
| 错方向边 | `RuntimeError`，三项 mutation 标记均为 false | `64354a5c-ac6e-43eb-805b-760a83a9a23e` |
| 过期 stamp | `DocumentUpdateConflict`，请求 147、实际 146 | `c5e3b696-f8a8-4c31-8fde-31d44f980ff5` |
| 创建后的旧方向边 ID | `EntityReferenceStale` | `dae3a02b-78e7-4f82-87b5-afbc7d31ed95` |

创建前拒绝均保持原 stamp 146。正控 `d088b09f-bd26-4adf-b681-5c85af05e86f`
返回原生 LPattern，读回精确种子和方向、10 mm 节距、总数 3，孔中心 X 为
0、10、20 mm，单实体体积为约 17849.20355 mm³。
SaveAs3 请求 `ef8aa1c8-b28b-4186-bdfd-29fec6c88699` 成功，原生错误和警告均为 0。

## 独立实际只读重开与交回

写入 SOLIDWORKS PID 10952 关闭测试件并退出，确认进程和监测端口为空后，
启动独立读取 PID 8912。OpenDoc7 由请求
`24ef5838-7db7-4c98-a5d7-272e6081d9d3` 发出，原生错误和警告均为 0。
实际模式为 resolved、`actual_read_only=true`、`view_only=false`。
重开后的种子与阵列特征树、三孔几何和单实体体积通过复核，文档保持未修改。
关闭后文件 SHA-256 与写入和归档副本一致。

保存和重开外层退出码均为 0，两个 daemon 停止回执均成功。
两阶段结束复查均确认 SOLIDWORKS 进程和监测端口为空。
Windows 以 `running`、`Pause idle: off` 状态交回。
