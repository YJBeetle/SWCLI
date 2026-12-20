# 圆盘保护区公开 SDK 对照

使用已有 `cylpair0501` 圆盘的只读副本和 `diskexport0551` STL 原件。阶段脚本复用[圆盘网格入口](../../scripts/ci/verify_disk_mesh_sdk.py)的圆盘 SHA 校验、毫米 STL 读取和 STL 到模型的配准。脚本默认校验原始 STL SHA256 `ed65ef868971b700ddd0963ea6d6cb49bd11814d31d8bf026e0b41d1d4dd0d9b`。调用方提供空闲的专用 SWCLI daemon。脚本不启动或替换 daemon。

```powershell
python scripts/ci/verify_disk_protected_sdk.py disk.SLDPRT disk.stl --endpoint 127.0.0.1:8765
```

也可在现有监督阶段调用 `run_stage(client, part, path, record, expected_stl_sha256=...)`。两份路径应为本机 `Path`，且对应 daemon 可读路径，`record` 接收每次 SDK 原始回执和最终结构化结果。

先由已配准网格在上下端面各固定 12 个内区样本。公开 SDK 只读打开同一圆盘，两轮均查询完整五个候选面。第一轮按原始模型坐标查询，第二轮只将物理查询点沿 +Z 平移 0.1 mm。记录原始三角形号、固定样本坐标和实际查询坐标。在同一保护区的比较中，固定样本键不随模拟平移改变。每个原测量应距端面不超过 10⁻⁶ mm，平移后应读到 0.1 mm 偏差，两个保护区分别报告 12 个新增超差和 12 个退化，公差与退化阈值均为 0.02 mm。

独立负控将一个上端样本映射到下端，要求真实候选归属为下端且拒绝归入上端。其他无效配对，包括多候选并列、响应点不一致、非法候选范围及距离不符合返回点对，会直接终止对照。关闭后核对 daemon 无文档，以及原 SLDPRT 和 STL 摘要不变。

这是模拟已知参考网格平移的检查，SOLIDWORKS 零件全程只读。离线测试使用解析平面回执，覆盖同键、位移、保护区失败和误配拒绝。另从既有归档离线读取 464 三角形的真实 STL，与解析平面回执组合，对照两区各 12 个点全部新增超差。随后在 Windows 用公开 SDK 实测，同一 STL 两区各 12 点均检出新增超差，跨区误配被拒绝，关闭后源摘要不变。
