# 已有单圆切除的终止面

在一块 10 mm 厚的板上，把圆孔改成距背面 2 mm 处停止。板厚改成 25 mm 时，预期孔深从 8 mm 变为 23 mm。需要贯穿到这一面时，显式传 0。两种情况都保留对指定背面的原生引用。

## 输入和作用范围

- Windows SOLIDWORKS 2025 SP5。活动零件已保存、未修改，单配置、单实体、无方程或设计表、无活动编辑或选择。写入需要可写，核验允许只读。两者都要求同一会话的文档、更新戳和租约。
- 支持前视面上的居中矩形向 +Z 单向盲拉伸，随后是同一基准面上独立单圆草图的贯穿切除。该切除须为最后的实体特征。依靠完整特征树、定义、轮廓、原生身份和实体边界共同核对。不能套用于任意外来模型、斜孔或多实体。
- 通过 `feature.list` 和面枚举取得当前切除及背面标识。选择 +Z 端的平面，不能用名称、上次的面 ID 或单独的法向代替身份核对。偏移量用毫米，取 0 或大于 0.00001，剩余孔深须大于 0.00001。
- 首次修改前必须是贯穿全部。修改已有偏移需要原始引用和预期旧值。`feature.set-depth` 的盲切规则不变。

## 调用顺序

下列大写变量代表当前会话的真实输入。重开后重新枚举并获取新租约，从第一次成功回执保留原始 `references` JSON。

```sh
swcli --session "$SESSION" feature set-cut-end "$CUT" --face-id "$FACE" --offset-mm 2 \
  --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" --json
# 调用方确认结果后显式保存。在新会话中打开并重新取得各 ID 和更新戳。
swcli --session "$NEW_SESSION" feature verify-cut-end "$NEW_CUT" --face-id "$NEW_FACE" \
  --expected-offset-mm 2 --references "$REFS" --document "$NEW_DOC" \
  --if-update-stamp "$NEW_STAMP" --lease "$NEW_LEASE" --json
```

Python SDK 对应 `client.feature.set_cut_end` 和 `client.feature.verify_cut_end`。MCP 可通过 `execute` 使用同名点号操作。参见[两阶段 SDK 例程](../../scripts/ci/verify_cut_end_sdk.py)。

`offset_mm` 为相对背面的距离，`geometry.depth_mm` 才是核对实体后得到的孔深。默认原生[终止条件](https://help.solidworks.com/2025/English/api/swconst/SolidWorks.Interop.swconst~SolidWorks.Interop.swconst.swEndConditions_e.html)取 5，偏移用 [SetDepth](https://help.solidworks.com/2025/english/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IExtrudeFeatureData2~SetDepth.html) 写入。必须从新定义读回类型 3 的同一张面。试验中条件 10 在提交后未返回可验证的面引用，未开放。

写入只提交一次，核对定义、重建、选择、实体和文档状态，不自动保存。显式核验使用临时选择访问，可能改变更新戳，即便只读打开也要采用最终更新戳并重新取得面 ID。出错先读 `mutation`、`cleanup_errors` 和最新文档状态，可能已有变化时不要重放写入。

## 新增终止条件和二次编辑（待现场验证）

- 直接终止于面时，写入传 `--end-condition up-to-face --offset-mm 0`，核验传 `--end-condition up-to-face --expected-offset-mm 0` 和原始引用。请求原生条件 4，省略深度写入。暂存定义和重建后重新取得的定义均须返回条件 4、零距离及同一目标面。若宿主改写条件或丢失引用则拒绝。原有零偏移依然使用条件 5。
- 要把已保存的偏移从 2 mm 改到 1.25 mm，重新取得当前标识、租约和更新戳，调用 `feature set-cut-end` 时加 `--offset-mm 1.25 --expected-offset-mm 2 --references "$REFS"`。这两个保护参数必须同时提供。新旧偏移量之差必须大于 0.00001 mm。对已有偏移仅修改深度，保留目标面。写前核对原切除、原背面、旧定义及旧孔深，写后从新定义复核面引用，再核验孔深、体积和面积。成功回执含 `previous_offset_mm`，需要持久化时再单独保存。
- [SDK 脚本](../../scripts/ci/verify_cutend_130.py) 每阶段在独立空宿主运行。按 `write`、`read` 传递 `offset.SLDPRT` 和 `offset.json`。直接终止于面用 `write-face`、`read-face` 传递 `face.SLDPRT` 和 `face.json`。只读重开时比对摘要和原始持久引用。下表仅覆盖原默认模式。

## 公开 SDK 原生验证

使用自建 40 × 30 mm 矩形板和半径 3 mm 圆孔。首次写入、独立只读重开、只改原凸台厚度并保存、再次独立只读重开分别使用四个 SOLIDWORKS 进程。

| 背面偏移 mm | 10 mm 板孔深 mm | 25 mm 板孔深 mm | 面数 | 25 mm 板剩余体积 mm³ |
| --- | --- | --- | --- | --- |
| 2 | 8 | 23 | 8 | 29349.690321 |
| 0 | 10 | 25 | 7 | 29293.141653 |

原切除和背面的持久引用重开后仍解析到各自目标。两次独立核验的更新戳分别为 154 → 156、163 → 165，文档均未修改，副本摘要不变。错面、错误偏移和互换引用均在写入前拒绝，核验前的旧面 ID 返回 `EntityReferenceStale`。四次执行均正常退出，未强制清理。另用 CLI 和 MCP 在各自的 10 mm 厚板上改终止面，再用另一种客户端只读重开并核对原始引用。见[跨客户端实测](../verification/scope-050.md#最终版本的跨客户端复核)。

按上述顺序，四份原始记录的 SHA-256 为

```text
06bffdffc28e8a437c501ad632363b879eac46141fd66b86f0e59b9a19138432
a5561ca21724db5e332d41c26bc8ad9c4d72929061ac92a6e8069a8c48a6b21d
5bb1cc4df74d9473cf297287e937f7316be4d0822143d01acbbafc83a6b0600f
2d2d04ca30d888e9683c3e37edd2fdaaa228fc710c402f3dfc717b16f28c1066
```

## 再次修改偏移和直接终止到面

[公开 SDK 专项](../../scripts/ci/verify_cutend_130.py)在 Windows 33.5.0 上从贯穿改为偏移 2 mm，按原切除、背面持久引用和预期旧值再次改为 1.25 mm。首次独立只读核验在选择访问后逐项精确比较几何时失败，未记录字段差异，监督回收本轮进程。改为对长度和中心使用 10⁻⁹ mm 绝对容差，面积和体积另允许 10⁻¹² 相对误差，保持身份、面数和更新戳检查。原保存件重开核验通过，未重做写入。另一个新件按原生终止条件 4 直接到指定背面，成功保存并独立重开。两个读端均正常退出。两种方式要求显式指定模式，偏移零和到面在特征定义上仍有区别。
