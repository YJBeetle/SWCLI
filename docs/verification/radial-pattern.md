# 任意朝向圆盘的多种子整周阵列

开发版，Windows 原生验证待执行。现有 [full-circle-pattern 与 set-circle-count](full-circle.md) 的请求、回执和编辑权限保持原样。新增操作不会授予改数权限。

## 创建与核验

先从同一活动零件的 `feature list` 取得所有贯穿切除特征 ID。从 `feature list --reference-axes` 取得基准轴 ID，也可以用 `entity list --kind face` 返回的外圆柱面 ID。轴由原生对象身份确定，不能用名称、坐标或其他同轴面替代。每次操作都必须显式提供文档 ID、当前更新戳和本会话租约。

```sh
swcli feature radial-pattern --axis-id "$axis" --seed-id "$cut1" --seed-id "$cut2" \
  --total-instances 7 --geometry-pattern on \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

创建返回顶层 `feature_id`，不自动保存。已有阵列由 `feature list --circular-patterns` 重新登记，重开后轴和种子也要重新发现。用同样的参数和预期设置执行 `feature verify-radial-pattern "$pattern"`。该操作可在只读零件上进行，调用原生选择访问但不提交定义、不重建、不保存。访问可能推进更新戳，调用后重新获取面 ID。核验要求唯一末尾圆周阵列，核对定义的轴、全部种子、实例数、整周等距、几何体阵列开关和无跳过，任何不一致都拒绝。

SDK 为 `client.feature.radial_pattern` 和 `client.feature.verify_radial_pattern`。MCP 的 `execute` 分别使用 `feature.radial-pattern` 和 `feature.verify-radial-pattern`。两者都传 `axis_id`、`seed_ids`、`total_instances`、布尔值 `geometry_pattern`；核验另传 `feature_id`。

- 限 Windows SOLIDWORKS 33.5.0、单配置、单实体圆盘、无活动编辑和选区。拒绝方程、设计表、目标已压缩、冻结或回退等情况。
- 基准轴可偏心，方向可相对全局坐标倾斜，但必须平行于盘轴。1 至 8 个不同的单向贯穿 Cut，每个特征独占一个圆柱孔壁。各孔可不同径。2 至 60 个位置，含原种子所在位置，总孔数不超过 60。不支持任意形状特征、局部角度、跳过实例、跨实体阵列或阵列编辑。
- 写前基于当前完整面集合按空间旋转预测所有孔位，拒绝与外壁相切或越界、孔间相切或重叠。写后强制重建，读回完整孔位、两端面积、各圆柱壁面积及体积。回执为模型坐标，中心均取轴与同一端面的交点，长度 mm，体积 mm³。法向最大绝对分量取正，选择沿该法向投影较低的端面。
- `mutation.attempted` 专指创建调用，`selection_access_attempted` 单列定义访问。若 `may_have_changed` 为真或通道中断，停止写入并重新观察。保留首错和 `cleanup_errors`，不自动重试。

## 隔离验收

每阶段在独立空宿主执行，传入绝对路径和空输出目录，仅放入指定输入副本，先比对上一阶段 SHA-256。SDK 入口为 `scripts/ci/verify_pattern_130.py` 的 `run(mode, endpoint, base, record)`。不得在用户文档上执行。

| 路线 | 阶段与输入 | 输出或断言 |
| --- | --- | --- |
| 外圆柱面 | SDK `write`，空目录 | 自建偏心盘、两个不同半径的贯穿切除，几何体阵列开启，7 位置、14 孔，保存 pattern.SLDPRT |
| 外圆柱面 | SDK `read`，上行 pattern.SLDPRT 副本 | 已解析只读，重查定义、孔位和体积，关闭后摘要不变 |
| 基准轴 | SDK `stock`，空目录 | 保存双种子 stock.SLDPRT |
| 基准轴 | 独立 `scripts/ci/direct_pattern_130.py` 的 `run("axis", app, base, record)`，stock.SLDPRT 副本 | 仅制样，选外壁建独立 RefAxis，另存 axis.SLDPRT |
| 基准轴 | SDK `axis-write`，axis.SLDPRT 副本 | 注册 RefAxis，几何体阵列关闭，7 位置、14 孔，另存 pattern.SLDPRT |
| 基准轴 | SDK `axis-read`，上行 pattern.SLDPRT 副本 | 已解析只读，按重新注册的轴和两种子核验 |

SDK 记录请求与原始回执。上述样件仅覆盖全局 Z 向，斜向和偏心基准轴另需原生样件。离线测试覆盖偏心旋转、双种子、身份冲突、释放异常、外来选择、旧戳和错误回执。CLI 与 MCP 的模拟传输不计原生验收。
