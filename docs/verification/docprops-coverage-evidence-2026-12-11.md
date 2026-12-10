# 文档属性样件证据审计交接

以 `d1e42357ca90177585db6b968633733cf9242d14` 为比较基线。候选只更新现有 full 流程调用的 `scripts/ci/verify-properties-calibration.py`、它的结构审计器及便携回归。

| 旧分支关心的证据 | 当前消费者和本次增量 |
| --- | --- |
| trace 截断、缺边界 | `verify-through-all-calibration.py` 写逐调用 begin/end/error。样件准备原先依据 harness 返回码。本次在既有入口返回成功前校验完整、成对、严格按计划的 trace，覆盖准备、关闭、重开及进程退出。 |
| 保存副本摘要 | `verify-properties-calibration.py` 已比较保存与重开后 SHA-256，`verify-properties.py` 的公开 CLI 流程也比较源与副本。本次保留保存后及只读重开对象关闭、确认空目录后的摘要，并对归档内保存文件重新计算，核文件大小、原生保存回执和路径。文件容器类型由 SOLIDWORKS 重开确认。 |
| 独立只读重开 | `verify-properties.py` 现有公开流程已查 fresh ID、路径和原生错误码。内部准备的独立 registry 也会给 ID，但此前只有 OpenDoc 请求标志。本次在重开前记录原生文档目录确实为空，并从新打开的对象读取 `IsOpenedReadOnly`、路径、类型与修改标志，和保存回执对照。短文档 ID 按当前 registry 的字符集核对，避免旧审计只接收十六进制 ID。 |
| 清场与退出 | 共用 harness 已负责 CloseDoc、ExitApp、进程句柄等待、释放和 COM 清理。本次审计要求证据中每个边界完整，零件和装配体均有结束时的空目录回执。`owned_process_wait_recorded` 表示 trace 记录了进程句柄等待完成。共用 harness 等待进程结束，未采集数值退出码，结构报告固定 `process_exit_code_measured=false`。 |
| 首次错误 | 公开 CLI gate 的 `test_properties_smoke.py` 已覆盖首次失败、无重试及最终 checkpoint 失败。内部准备有一处 `finally` 关闭前台文档会覆盖原读取异常，本次保留原异常对象，关闭失败单列至 `cleanup_errors`。离线审计保留 producer 的首失败，trace 后续截断也不会覆盖它。 |

`verify-document-properties-public.py` 消费的 `scripts/dev/audit-document-properties-calibration.py` 属于绘图标准专项，继续使用自己的 manifest、SDK trace 与部分失败审计。现有包与发布验证器、workflow 和 routing 保持原样。

便携复现（仓库根运行）：`python -m unittest discover -s tests -p test_property_fixture_evidence.py -v`。检查已保存的同版本准备回执：`python scripts/ci/gate_support/property_fixture_evidence.py /path/to/properties-calibration`。样件准备成功时现有入口会输出 `structure-audit.json`，structure 不完整时返回非零。离线审计只读原报告、trace 和文件；`native_acceptance_verified`、`source_provenance_verified`、`full_acceptance_eligible` 始终为 false。普通 CI 可证明便携断言。原生结果需独立核对实际运行来源和原产物。

历史分支 `codex/docprops-coverage-ci` 的 `dcd6d3093db011b2324c925a77c4fa2055a2c99c` 与该提交下 `artifacts/docprops-coverage-ci/` 保留。旧运行 `42260050176` 已取消且零原生步骤，启动和运行元数据留作历史。旧原件仍应按其当时的证据合同审阅。以 `42405530053` 保留的真实旧准备回执离线试读，新审计准确拒绝缺少新增边界的旧结构。该结果不重判原运行。

## VM 首轮与显式模板复核

候选 `778a31d7` 的一次 Windows ARM64（Python win-amd64）／SOLIDWORKS 33.5.0 试验停在旧的五行列表断言。安装发现选择的 `gb_part.prtdot` 原带 28 项文档属性，列表完整返回 28+5 项。未进入保存或独立重开。原始 ZIP SHA‑256 为 `802602920f8f1b743f08f93780782ba17717c3b232250ed55470a90324e1ca0a`。清场和进程退出等待有原件，数值退出码未采集。

`42405530053` 的实际成功准备报告使用安装目录下 MBD 的 `part 0001mm and smaller.prtdot`、`assembly 0250mm and smaller.asmdot`，两件各只有已种入的五项。短验收可通过 `--part-template` 与 `--assembly-template` 同时显式使用这对模板。两种入口在任何种入前都确认文档级和活动配置级属性列表为空，带既有属性或同名种子则停止。保留公开流程的完整五行、配置遮蔽和完整只读重开比对。显式模板回执保留开始／结束摘要。
