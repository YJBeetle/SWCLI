# SDK 十二次引导线 0571 归档复核

执行 `python scripts/diagnostics/review_twelfth_sdk.py quartic0571.zip.evidence quarticread0571.zip.evidence`。只读本地 ZIP，检查脚本中固定的 SHA256、成员、CRC、任务退出码及完整 SDK 响应顺序。测试运行 `python -m unittest discover -s tests -p test_review_twelfth_sdk.py`。

复核实录中 SOLIDWORKS 33.5.0 的两个独占进程 PID 为 3728 和 1592，创建时间递增，会话和路径不同。写入前戳 254，取得租约后 set-curve 回报 SetEquationParameters2 和 ForceRebuild3 已完成，戳 283，保存时 modified 由 true 变为 false，错误与警告均为零。新进程实际 resolved、只读、非 view-only，回执中没有写入。两组关闭后文档列表均空，worker、CAD、任务退出均为 0。

检查[固定表达式](guide-twelfth-public.md)、全配置 bulge=2、段 ID、无锁端点、域、三处原生分位点、树及健康状态。每阶段按模型坐标复算三个截面、20 个角度，目标 60 点的最大距离 0.00831335 mm，原四次式对照 60 点的最小距离 0.06726517 mm。逐点复算输入及最近点距离，要求目标小于 0.01 mm、对照大于 0.05 mm，并检查本阶段面序号分配。局部序号不证明跨宿主身份，有限采样不能限定整面误差。

两包均只含 status.jsonl 与 task.exit。关闭后报告的 SHA256 均为 `03394437c5dd659e28ab3a8f7f5006802cd811ce8e8098ef231949331e540464`。无模型字节、打开前摘要、构建清单、原始请求或完整原生调用轨迹，无法独立证明复制链、产品提交、请求所带租约、原生调用次数及内部九站的所有实值。本次仅复核 SDK 回执，不覆盖 CLI 或 MCP。
