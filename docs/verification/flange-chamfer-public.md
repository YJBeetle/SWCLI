# 联动法兰上外圆的公开倒角

[法兰](flanged-hub-sdk.md)在四孔驱动回到 10 × 10 mm、孔径 Ø3 mm 的状态保存。此前已完成[私有倒角](flange-chamfer-probe.md)与[独立只读重开](flange-reopen.md)。已接入结果契约与生成模型，公开 SDK 原生验收限下述样件。

## 调用

仅在原生 Windows SOLIDWORKS 33.5.0 上打开一份独立可写、干净的法兰副本。验收时由监督程序核实源和初始副本 SHA-256 为 `40109621ce062f722e427cc04b6d79865b4fa7d615b6bffbf535614a9e95afcd`。宿主依据实时几何和对象身份判定。要求单体、单文档、单配置、无活动草图或命令、选择为空。

用公开 SDK 的 `client.entity.list(kind="edge", document_id=doc_id, expected_update_stamp=stamp)` 获取当前边列表。仅选择圆心 (20,20,6) mm、半径 15 mm、轴平行 Z、参数跨度 2π、两端重合的唯一圆边。在同一文档和戳下持租约调用一次。

```python
reply = client.feature.chamfer(
    document_id=doc_id, expected_update_stamp=stamp, lease_id=lease_id,
    entity_id=edge_id, distance_mm=2,
)
```

检查原始回执和请求关联。成功时 `verification.target` 必须为 `flanged-hub-outer-rim`，两个距离均为 2 mm，关闭切线传播。确认健康、无清理错误、修改标志和新戳。仅在上述检查全部成功后，外层才可另行按新戳保存副本、关闭、记录摘要和清场。重开可沿用独立私有 reader，须单独标明证据范围。

## 校验边界

[宿主](../../src/swcli/hosts/windows_flange_chamfer.py)检查上平面、外壁和目标圆边的双向原生身份，核对四个安装孔、正交横孔、轴孔、沉孔、轴台以及五处端面或肩面的方向和面积。严格限定写前体积 4337.145311 mm³，绝差不超过 0.00001 mm³。选择后核对 mark 0 和持久引用，再单次插入。进入定义选择访问，核对被选边引用并释放。重建后重新枚举，要求 R13 上缘、R15 侧缘、原底缘、45° 锥面和唯一生成面的身份吻合，原孔系检查仍通过，去料量与 4π(15−2/3) mm³ 的绝差不超过 0.0001 mm³。

不支持分段外缘、其他孔距或多个目标。失败时保留 mutation、原生错误和清理错误。已尝试写入后不得自动重试或推断已回滚。此操作不添加永久对轴约束。

离线测试使用 `PYTHONPATH=src:tests python -m unittest test_flange_chamfer test_flange_reopen test_flange_chamfer_probe test_windows_fillets test_hub_chamfer test_cylinder_chamfer test_chamfer_contract test_chamfer_width_edit test_flanged_hub_sdk`。

## 公开 SDK 实测

[两阶段脚本](../../scripts/ci/verify_flange_chamfer_sdk.py) 以独立副本单次调用，回执目标为 `flanged-hub-outer-rim`，两侧均 2 mm，关闭切线传播。体积 4337.145311 → 4157.027332 mm³。保存错误及警告均为 0。独立新宿主只读重开，核对锥面面积、孔系、单体体积和健康状态，保存件 SHA256 `0cd4ca745a9345d30e50eade2f7f02d003981567bbaf61b50c87631c4231fdb6` 不变。两阶段均自然退出。未实跑 CLI/MCP，未证明跨进程原边引用。
