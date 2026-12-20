# 057 公开 set-curve 的四次到十二次替换

基线 4e568878。本次将[056 校验](guide-twelfth-contract.md)接入 `document.set-curve`。本轮只完成离线测试，[055 私有探针](guide-twelfth.md)的原生记录仅给出合成件和容差依据。公开入口的实机编辑、保存和独立重开仍需单独验证。

## 输入

使用 quartic0531 原保存件的独占可写副本，源 SHA256 为 `a4b9d680750210ff6a2ba7e88a63d1c74512c28b4dce2d35165a376ea1b7a4ff`。排除已把 bulge 改成 1.5 的副本。读取当前文档的参数诊断，取配置、草图名、段 ID 和原式并逐项比对。按现有写入流程提供目标文档、租约和当前更新戳。CLI 计划、SDK 参数和 MCP 操作使用同一组业务字段。

```python
client.document.set_curve(
    configuration=configuration, sketch=sketch, segment_id=segment_id,
    expected_xyz=['2.7+"bulge"*t*(1-t)*(1-t*(1-t))', '30*t', '0*t'],
    xyz=['2.7+"bulge"*t*(1-t)*(1-0.03*(4*t*(1-t))^5)', '30*t', '0*t'],
    **ctx, **write,
)
```

限定原段、唯一全配置字面量 bulge=2、无锁无约束、域 [0,1]、原始两圆截面和健康的树末端放样切除及圆周阵列。不带参数域或回退选项。拒绝其他表达式结构和十二次式后的变量联动写入。

## 断言与失败处理

- 核对原段和依赖、配置、特征身份及曲线长度增加。每次重新读取原生曲线参数域，写前五站、写后九站，依据 Y 定位各参数点。端点及四次采样容差 1e-9 m，十二次内部采样容差 5e-7 m。
- 单实体完整枚举 23 面。在 t=0.25、0.5、0.75，四次半径约为 3.00469、3.075、3.00469 mm，十二次约为 3.07233、3.185、3.07233 mm。每站 20 个角度须对应 20 个不同面，同一角度在本次枚举内跨站一致。目标最近点距离小于 0.01 mm，对照距离大于 0.05 mm。写前以新式位置为对照，写后以写前实测点为对照，径向位移误差小于 0.02 mm。有限采样不证明全表面误差上界，枚举序号也不能跨进程标识面。
- 成功时依次完成 SetEquationParameters2、ForceRebuild3 并读回，保留修改状态。失败检查 attempted、may_have_changed、completed 和 cleanup_errors，保留首错，禁止自动重试或假定回滚。操作不保存。实机验收须另行保存，在新宿主只读重开后重新核对公式、变量、截面、曲线采样和 20 面，核对文件摘要与清场。

离线运行 `PYTHONPATH=src:tests python -m unittest test_guide_twelfth test_twelfth_contract test_parametric_edits test_equation_guides`。
