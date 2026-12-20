# 十二次引导线变量联动的公开 SDK 验收入口

[脚本](../../scripts/ci/verify_twelfth_variable_sdk.py)以 [0571 保存件](guide-twelfth-sdk-replay.md)为唯一写入来源。源 SHA256 为 `03394437c5dd659e28ab3a8f7f5006802cd811ce8e8098ef231949331e540464`。外层在写入、关闭并清场后，才允许独立只读宿主开始。两阶段各用空的独占 SOLIDWORKS 宿主，记录实际进程与退出。调用端使用公开 SDK。

```python
from verify_twelfth_variable_sdk import SOURCE, run_stage

saved_sha = run_stage(writer, path, SOURCE, record, source=original)
# Writer 已清场，reader 使用独立的新宿主。
checked_sha = run_stage(reader, path, saved_sha, record)
```

写阶段用独占创建方式复制文件，只允许当前租约下一次修改 `bulge` 从 2 到 1.5。核对公式、段 [1,2]、锁定和参数范围、端点、三处原生分位点、完整特征布局、量测后的文档戳及健康。首次写后检查读取同一文档，要求曲线变短、戳改变且文档已修改。检查写入回执与独立请求获得的结果一致。

各阶段枚举单体 23 面。三个截面各查 20 个角度，目标命中 20 个不同面，误差小于 0.01 mm，旧半径或新半径对照距离大于 0.05 mm。写阶段另将修改前实测最近点与修改后实测点比较，实际径向位移与解析预期相差小于 0.02 mm。中截面半径预期为 3.185 → 3.06375 mm。

写阶段仅在全部验证成功后显式保存一次，检查保存前和保存后文档各自的状态，确认源文件不变及副本哈希改变。读阶段核对保存摘要，以 resolved、只读、非 view-only 打开，检查同一几何和公式，关闭后再次核对摘要。首错终止，保留已接收的原始 SDK 回执。失败后外层按已确认的进程身份清理，不能把部分写入视作回滚。

原生联动证据见[先前私有试验](guide-twelfth-variable.md)。Windows 组合提交 ca77c818 通过公开 SDK 实测。一次 set_variables 将 bulge 从 2 改到 1.5，回执完成 bulge 和 ForceRebuild3，更新戳 307。保存后在独立进程只读重开，三处截面各 20 个面复核通过。保存件 SHA256 为 103af32e668b005f4b6d60d73ab0988cd006ab6e579227448d4e8e4328735eae。源件未变，两轮 CAD 与守护进程正常退出。本次未实跑 CLI 或 MCP。三处公开分位点和截面样本的范围不覆盖私有探针的全部九站、跨进程持久引用或整个表面。

```sh
PYTHONPATH=src:tests python -m unittest test_twelfth_variable_sdk test_quartic_sdk test_guide_twelfth_variable test_guide_twelfth
```
