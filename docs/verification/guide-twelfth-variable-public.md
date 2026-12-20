# 060 公开十二次式变量联动

基线 0dac7861。本次只开放[固定十二次引导线](guide-twelfth-public.md)的一次 bulge 变更，沿用已有 document.set-variables 计划与回执。前置依据为[私有变量试验](guide-twelfth-variable.md)。实测见[公开 SDK 保存重开](guide-twelfth-variable-sdk.md)。

## 验收输入

以 0571 保存件 SHA256 `03394437c5dd659e28ab3a8f7f5006802cd811ce8e8098ef231949331e540464` 的独占可写副本为正例。外层核文件摘要，宿主按结构、状态和几何判定。用隐藏的单文档实例，读取当前配置、文档 ID、更新戳和全配置方程原文，取得该文档的有效租约。

```python
client.document.set_variables(
    configuration=configuration, scope="all-configurations",
    changes=[dict(name="bulge", expected='"bulge"= 2', value=1.5)],
    **ctx, **write,
)
```

写前必须文档干净、树末端健康、无编辑和选择。限定唯一全配置变量、唯一三维方程曲线、原段 [1, 2]、域 [0, 1]、无偏移、两个端点未锁且无约束。拒绝回退选项、附加变量、预览副本及票据应用。写前逐字比对原方程。写后数值必须为 1.5，最终诊断只接受实测的 `"bulge" = 1.5` 或 `"bulge"= 1.5` 两种拼写。

## 写入与复核

- 一次 Equation 写入并读回，随后一次 ForceRebuild3(False)。成功时 completed 为 `["bulge", "ForceRebuild3"]`。要求更新戳变化、文档已修改且健康、曲线变短，原表达式、端点、段、特征树和双圆截面依赖保持。通过放样父引用双向身份检查，比较引导线、放样切除、轴、阵列和两截面的特征 ID。
- 每阶段在当前原生参数域内按 Y 反查九站，端点容差 1e-9 m，内部容差 5e-7 m。单实体 23 面全枚举。在 t 为 0.25、0.5、0.75 的三个截面比较 20 个角度。解析半径从 3.072330322、3.185、3.072330322 mm 变为 2.979247742、3.06375、2.979247742 mm。逐站必须对应 20 个不同面。目标距离小于 0.01 mm，对照距离大于 0.05 mm，写后相对原实测点的径向变化误差小于 0.02 mm。
- 任一步失败保留首错和 attempted、may_have_changed、completed、cleanup_errors。写入尝试后不保证回滚，不自动重试或保存。另行验收保存和独立只读重开时应重新枚举面，核对文件摘要和原几何。有限采样与本地 ID 不证明整面偏差上界或跨进程持久引用。

离线运行 `PYTHONPATH=src:tests python -m unittest test_twelfth_variable_public test_guide_twelfth_variable test_guide_twelfth test_guide_polynomial test_twelfth_contract`。
