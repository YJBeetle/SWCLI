# 固定直边倒角的 Windows 公开验收

## 2026-12-09 等距倒角及角度倒角回归

产品提交 `a1e95234cd714be595a20ecfb57208ea71e2c191`。验收在 Parallels 的
Windows ARM64 来宾中运行，使用 SOLIDWORKS 2025 SP5（33.5.0）和 AMD64 Python。
等距倒角使用的 wheel 与该提交的 CI wheel 内 197 个产品文件逐字节一致。
[候选 CI](https://github.com/YJBeetle/SWCLI/actions/runs/48306284702) ·
[主线 CI](https://github.com/YJBeetle/SWCLI/actions/runs/48308340673)

| 公开参数 | 原生创建与几何复核 | 保存件 SHA-256 |
| --- | --- | --- |
| `--distance-mm 2` | 一条目标边，两侧各 2 mm，无切线传播，单实体 11,980 mm³ | `80c69612d8ddcba0f8b9be5c9f83c33eed181ce1aeb7e3dd61ba8af3262d1f50` |
| `--distance-mm 2.54` | 一条目标边，2.54 mm／45°，开启切线传播，单实体 11,967.742 mm³ | `d7905fdeabb87a0dfca92d1db3e95fe2278cf00c06320d791bd07e1910dfdc55` |

两种模式均显式保存，再由另一个 SOLIDWORKS 进程实际以 resolved、只读、非
view-only 模式重开。只读重开后验证了 Chamfer 特征、斜面、单实体体积和文件
SHA-256。两次验收的写入端、读取端、各自 daemon 和外层进程均退出 0。

## 2026-12-01 角度倒角原验收

2026-12-01 在原生 Windows Console 1、简中 SOLIDWORKS 33.5.0 验收。
产品提交为 `4e099ecf05c2b967b42e10c8d375f9ecc928e35d`，基线为
`d3ab7177059b4943e878f3ffed93f1fda0cbe8bb`。验收范围是居中的
40 × 30 × 10 mm 盒，目标为 X=20、Y=15、Z=0..10 mm 的直边。
使用原生 angle-distance、mark 0、Options=4、2.54 mm 和 45°。
[公开门禁说明](edge-chamfer-creation.md) · [普通候选 CI](https://github.com/YJBeetle/SWCLI/actions/runs/46562483131)

## 原件索引

原件位于候选工作树的本地归档 `.task-evidence/public-console1/`。
`save/modeling.json`、`reopen/modeling.json` 及各自的 `modeling-events-*.jsonl`
保留原生宿主信息、CLI 请求及回执。`NATIVE-SHA256SUMS` 覆盖两个阶段的原件、
预检、终态和外层退出码。宿主端已逐项复算。

| 文件 | SHA-256 |
| --- | --- |
| 验收安装 wheel `swcli-0.2.8-py3-none-any.whl` | `0f2b419cac8c1c7a52966434c977c1236afeda01753c3c2dc6a2ca07b886ead7` |
| 候选完整 Git bundle | `515b39b77fda4135ebfadfb54aa44838af97a81610a95877840f114a102b9ce1` |
| `save/chamfer.SLDPRT` | `467f85154fc7b61c5516a166d938b84a74574b296f72807bdb3d9dfdb88ef923` |

## 拒绝与创建

| 类别 | 实际结果 | 请求 ID |
| --- | --- | --- |
| 租约 | 非持有会话及无效租约均为 `DocumentLeaseConflict` | `7d9e0c51-99f4-4d80-b9fb-946e76f7aca1`、`411912b8-25fd-4c97-b81d-eb3c6a5b6be3` |
| 旧 2 mm 宽度 | `ValueError` | `190a9eec-af31-47a8-aebe-ef2ec7f608e4` |
| 同盒错误边 | `RuntimeError`，三项 mutation 标记均为 false，stamp 保持 144 | `75943909-dbbe-4daa-b0e7-d61d348e6d1b` |
| 过期 stamp | `DocumentUpdateConflict`，请求 145、实际 144 | `7fc385b3-6049-434a-96b0-c10f75bcf4c0` |
| 创建后旧边 ID | `EntityReferenceStale` | `950ba1ec-f5ca-47e6-896c-01750cffcf4e` |

正控 `7f6875b8-3b04-4053-b14c-39890e620a20` 返回一个原生 Chamfer，
定义读回 2.54 mm、45°、单一原生边和开启的切线传播。独立几何量测验证
斜面与 11967.742 mm³ 的单实体体积。保存请求
`7b2ee639-80c0-40c6-b47c-9642ca12676c` 的 SaveAs3 回执为 true / 0 / 0。

## 独立重开与终态

写入 SOLIDWORKS PID 为 9280。写入阶段关闭两份测试件并停止自有 daemon，
复查进程和端口为空后启动独立读取 PID 7524。OpenDoc7 请求
`2b3dd4ec-9eb8-4550-b231-7d666e36956a` 返回原生错误／警告 0／0，
实际模式为 resolved、`actual_read_only=true`、`view_only=false`。
重开后复核原生特征树、斜面、单实体和 11967.742 mm³，文档保持未修改。
读取关闭后，SLDPRT 的 SHA-256 与写入阶段及归档副本一致。

保存和重开的实际外层退出码均为 0。两次 daemon 停止回执均成功，
两次结束预检的 SOLIDWORKS 进程和监测端口均为空。Windows 以
`running`、`Pause idle: off` 状态交回。
