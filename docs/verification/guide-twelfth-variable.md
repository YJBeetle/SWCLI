# 059 十二次引导线的变量联动私有试验

基线 470976f8。Windows 私有探针已完成 bulge 从 2 改为 1.5、强制重建、保存和独立只读重开。九站及 20 个实例各三处截面检查通过，保存件 SHA256 为 ecc27bd70f5de4e037a7c1048183e8769b01bfaf00f23bbe48ac2102c4018ee2。当时公开入口仍拒绝该写入。后续见[受限公开操作](guide-twelfth-variable-public.md)。

首轮注册表刷新包装对象导致预检失败，未写入。新副本要求不同包装对象双向原生身份相同。首次重开因等号前一个空格消失被拒。保留原始表达式，仅对该固定公式接受两种实测写法，其余字段严格比较。复验只读使用同一保存件，未重复写入。

## 受监督调用

由外层准备两个独占隐藏的 SOLIDWORKS 进程，按写入、关闭、重开顺序串行运行。在 STA 中加载 `scripts/diagnostics/guide_twelfth_variable.py`，使用与脚本同版的 src。输入限定 [0571 保存件](guide-twelfth-sdk-replay.md)，固定 SHA256 为 `03394437c5dd659e28ab3a8f7f5006802cd811ce8e8098ef231949331e540464`。外层应校验源文件与新副本，不附着用户实例。

```python
writer = probe.run(context, source=source, copy=copy, pid=pid,
                   configuration=configuration, sketch=sketch, segment_id=[1, 2])
```

context 与 055 相同，提供 app、documents、entry、document_id、session_id、lease_id 和 expected_update_stamp。配置与草图名取自刚打开的独占可写副本。只在 ok 为真、清理无错且文档绑定仍一致时由外层另行保存，核对保存返回值、错误、警告、修改状态与关闭后的文件摘要。原件保持不变。保留完整回执，向新进程交接 JSON 格式的 reference 与保存件摘要。检查同字节新副本实际只读、resolved，使用另一个 PID。

```python
reader = probe.verify(app, doc, pid=pid, copy=copy, configuration=configuration,
                      sketch=sketch, reference=writer["reference"], saved_sha256=sha)
```

脚本不保存、关闭、重试或回滚。任一步失败均停止，保留 stage、error、attempted、may_have_changed、completed、cleanup_errors 及已有实测值。若尝试写入，不能推断未修改。外层只回收经确认属于本轮的资源，记录实际退出与强制清理。两阶段 native_acceptance 均为 false。

## 核验范围

写前要求唯一全配置字面量 bulge=2、原十二次式、无锁无约束、原两圆截面与树末端依赖、有效租约和干净副本。仅一次 Equation 属性写入 1.5，回读后一次 ForceRebuild3(False)。核对原段、特征与截面 ID、变量、健康状态、曲线变短、更新戳改变且文档变脏。独立只读阶段再次核对保存结果，要求文档状态与摘要不变。

每阶段从原生参数域按 Y 反查九站，端点限 1e-9 m、内部限 5e-7 m。枚举单体全部 23 面，按 20 个角度和三处截面分别查目标与对照最近点。各站需要 20 个不同面，目标误差小于 0.01 mm，对照距离大于 0.05 mm。写前以新公式位置作对照，写后和重开以写前实测最近点作对照，径向变化与解析值的差须小于 0.02 mm。中截面半径预期从 3.185 变为 3.06375 mm。有限采样与局部 ID 无法证明全局面误差或跨宿主持久引用。

离线运行 `PYTHONPATH=src:tests python -m unittest test_guide_twelfth_variable test_guide_twelfth test_guide_polynomial`。
