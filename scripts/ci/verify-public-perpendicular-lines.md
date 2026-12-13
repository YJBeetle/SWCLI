# G19 Windows 专项候选脚本（待 Codex 调度）

入口：`verify-public-perpendicular-lines.py`。此轮只实现和离线测试，**没有执行原生、没有派发工作流、没有 Windows 成功证据**。不要将文件存在、普通 CI 绿色或 fixture 合成解记成 native verified。

## 前置准入

由 Codex 统一分配独占、可丢弃的 native AMD64 Windows / SOLIDWORKS 2025 SP5（33.5.0），检查无既有 CAD/用户文档。安装这个候选完整 SHA 构建的 wheel；必须另外记录 wheel SHA256、installed distribution/version/location、Python/OS/CAD 架构。`--expected-head` 只是写入证据的声明，不校验安装包来源，不能替代 wheel/source 对应性复核。

共享 `verify-cli-batch.run_host` 核对 owned hidden native host 的 PID、架构、版本、空文档、零退出及清理；本脚本不弱化、不替换准入，也不加环境开关绕过产品策略。使用隔离 Python。输出目录必须是 RUNNER_TEMP 下尚不存在的直接子目录。保留全部输出，不预先删除已有目录重跑。

协调者核准后的命令模板（不是本轮执行授权，也不由本轮自动运行）：

```powershell
python -I scripts/ci/verify-public-perpendicular-lines.py --coordinator-approved --expected-head <完整40位候选SHA> --output "$env:RUNNER_TEMP\g19-perpendicular-unique"
```

脚本本身不接入 workflow，不自动派发，不合 main，不发版。测试模型的正常关闭/owned harness 收尾仅在协调者运行专项时发生，本轮没有执行这些动作。

## 脚本覆盖

- CLI、SDK、MCP 各创建一个独立空白零件：两条非垂直自由斜线 -> 恰好一次类型 8 AddRelation -> 实际解、重建与二元绑定回执。
- SDK 只读检查；旧 stamp、相同图上的新 stamp 重复请求、错误 lease 均拒绝；通过 native trace 确认总共只有三个成功 AddRelation，负控不偷偷重试。
- 保存原件 SHA256，正常关闭，实际只读重新打开并重新发现唯一 sketch ID，MCP 检查关系/几何。旧 document/sketch ID 与只读写入拒绝。
- 重开后的结果不允许 dirty/stamp 漂移，关闭 reader 后原件摘要不变、文档归零。
- 单独生成旧 H/V 草图，二元 perpendicular-inspect 必须拒绝。这不是二元垂直正例。
- 每次调用留下 intent、JSON 回执、MCP presentation、stderr；daemon native-call trace 以 request/sequence/PID 配对 begin/end。report 中保留首错、清理错、是否强制退出和 CAD/daemon exit code。
- 即使专项脚本候选检查通过，`g19-candidate.json` 仍 `native_verified=false`、`full_acceptance_eligible=false`，等协调者审阅完整原件后决定下一阶段。`report.json` 的 success 只表示 harness/候选练习成功，不是验收认证。

## 不在脚本中虚构的证据

本地单元测试覆盖错误数组、重复关系、替换同坐标对象、错误 owner、shared/extra points、构造线/弧/退化/NaN、图异常、lease 到期、登记失败、退出清理失败、AddToDB 恢复失败等合成负控。脚本不把这些测试改称 Windows 原生负控；更广泛的原生冲突/外部/过定义/同坐标替身场景仍待协调者排程。

原生接口形态、四端点枚举、AddRelation 返回身份、求解状态 2、5 mm 移动窗口和保存重开都尚待真实观察。未知行为按设计拒绝；不得 monkeypatch 产品 guards、使用 H/V、SetCoords、Fix、角度尺寸或 retry 来“通过”。

脚本源码与验收资料不可含用户模型、令牌、私人线程号或个人绝对路径。完整状态写在协调者指定的私有 G19-status 文件，仓库仅留可移植合同与测试。
