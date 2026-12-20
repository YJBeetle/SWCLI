# 十二次引导线和法兰倒角的公开传输测试

基线 `d16f6a3e`。合成回执经 CLI 命令、Python SDK 和 MCP DaemonBridge 三条入口。测试检查每条入口只发送一次，操作、参数、会话、请求 ID、文档、更新戳和租约一致，并展示预期的成功回执。

- `document.set-curve` 传递限定的四次到十二次替换计划。成功回执包含更新后的曲线表达式和依次完成的原生写入、强制重建。将表达式中的五次幂改为六次的变体在请求校验边界被拒。SDK 拒绝缺少完成步骤或恢复标志为假的伪造成功回执。
- `feature.chamfer` 传递边句柄和 2 mm 距离。成功回执包含 `flanged-hub-outer-rim`、双侧距离和体积变化。2.1 mm 输入在请求校验边界被拒。SDK 拒绝把同一回执改成其他轮毂目标的伪造成功回执。

CLI 和 MCP 的输入负控在模拟 daemon 上运行实际请求校验并回传拒绝，SDK 在发送前拒绝。基线的 CLI 和 MCP 未为这两项操作接入请求绑定的回执校验，模拟成功覆盖透传和呈现。原生 SDK 证据见[引导线](guide-twelfth-public.md)及[法兰倒角](flange-chamfer-public.md)。本轮只运行模拟传输，没有运行 SOLIDWORKS。

```sh
PYTHONPATH=src:tests python -m unittest test_parametric_flange_api
```
