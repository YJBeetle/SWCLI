# 十二次式的离线校验

基线 8cc15d5e。独立模块 `swcli.guide_twelfth` 不依赖 COM，此阶段未开放写入，后续见[公开 SDK 实测](guide-twelfth-public.md)。以[055 私有试验](guide-twelfth.md)的固定表达式和米制容差为准。

- `matches_plan(data)` 只识别 configuration、sketch、segment_id、expected_xyz 和 xyz 五个参数。XYZ 必须从 `list(BEFORE)` 改到 `list(AFTER)`，不接受其他变量、回退或参数域字段。
- `verify_curve(curve, equations, segment_id, edited=False)` 检查写前快照。写后传 True。要求唯一全配置字面量 bulge=2、原段、无锁、无偏移、域 [0,1]、两个原端点与有序原生分位点。使用 `verify_transition(before, after, equations_before, equations_after, segment_id)` 比较两份曲线和方程，确认曲线变长。
- `sample_native(evaluate, lo, hi, edited=True)` 接收求值回调及当前曲线的原生参数域。传 False 检查原四次式的五站，True 检查新式九站。端点直接按截面位置检查，限 1e-9 m。内部由 Y 反求 t，二分定位，四次式误差限 1e-9 m，十二次式 5e-7 m。重开后重新取域，不能跨宿主比较 u。
- `point_m(t, edited=True)` 用独立展开式给出模型坐标。宿主仍需检查租约、原生身份与约束、截面、重建、阵列 20 面、文件和清场。有限曲线采样不能代替工作面检查。

离线运行 `PYTHONPATH=src:tests python -m unittest test_twelfth_contract test_guide_twelfth`。
