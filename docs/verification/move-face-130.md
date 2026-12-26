# 单平面移动与原位改量

当前为开发候选。Windows 33.5.0 的 SDK 已实测一次偏移创建，改量后核验失败。显式属性写入修正、保存和独立重开均待原生验证。三个入口共用操作契约，CLI 子命令为下表操作名去掉 `feature.` 前缀后接在 `swcli feature` 后面，SDK 把连字符换成下划线，MCP 使用 `execute`。

| 操作 | 输入及效果 |
| --- | --- |
| `feature.move-face` | 传入当前 `face_id`，平移和旋转另传 `direction_id`。新建一个特征并返回 `references`。 |
| `feature.set-move-face` | 传回原始 `references` 和 `expected_amount`。仅修改末端移动面特征的幅值，模式、方向引用、反向状态和面保持不变。 |
| `feature.verify-move-face` | 传回 `references`，临时访问定义并验证选择和几何，可用于只读重开。此操作改变更新戳，旧实体 ID 失效。 |

三者都要求明确的活动文档 ID、当前更新戳和本会话租约。SDK 需显式传 `reverse` 布尔值，CLI 的 `--reverse` 默认关闭。每次完成后使用响应里新的更新戳。引用只在对应文档或确认同源的副本中使用，原生身份靠解析和双向比较确认。调用者须独立确认副本来源。

| `move_type` | `amount` | 范围与方向 |
| --- | --- | --- |
| `offset` | mm | 沿面法向偏移，不接受方向边 |
| `translate` | mm | 沿与平面垂直的直边，盲平移 |
| `rotate` | ° | 绕位于平面内的直边，角度小于 90° |

数值必须有限且大于 0.0001，编辑要求新旧幅值之差大于 0.00002。方向遵循 SOLIDWORKS 的原生方向及反向开关。几何读回比对平面偏移或夹角的绝对值，编辑还要求物理位移方向与编辑前相同。例子中 `$DOC`、`$STAMP`、`$LEASE`、`$FACE`、`$EDGE` 都要换成当前值，`$REFS` 为首个回执的 `references` JSON。

```sh
swcli feature move-face --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" \
  --face-id "$FACE" --move-type translate --direction-id "$EDGE" --amount 1 --json
swcli feature set-move-face --document "$DOC" --if-update-stamp "$NEXT_STAMP" --lease "$LEASE" \
  --references "$REFS" --move-type translate --expected-amount 1 --amount 2 --json
```

限单配置、无方程与设计表、一个原生实体、无曲面体、4 至 64 个不同平面。方向边发现受完整边枚举上限约束。拒绝非空选择、草图编辑、待重建或诊断不健康、受保护的目标。使用 [InsertMoveFace3](https://help.solidworks.com/2024/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~InsertMoveFace3.html) 的面标记 1、平移标记 2 或旋转标记 4，逐项核对选择，核验 [IMoveFaceFeatureData](https://help.solidworks.com/2026/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IMoveFaceFeatureData_members.html) 的原面、方向、数值、布尔标志和平移终止条件。重新检查其他支撑平面没有增加、消失或改变。未验证每个面的裁剪区域完全相同。

不自动保存或重试。发生错误时先看 `mutation`、`error`、`cleanup_errors`。选择访问异常可能已经影响文档，提交结果未知时不重复释放或提交。失败回执中的 `inputs.references` 仅回显来参，不提供新的可信引用。

## 现场脚本

使用 `scripts/ci/verify_moveface_130.py` 的 `run(mode, endpoint, base, record)`。外层负责提供空且独占的宿主、收集进程退出码及清理。写入使用新目录，读回使用另一新进程和已核对的同字节副本。每个脚本阶段保留公开 SDK 请求参数和原始响应，首错停止。

- 分组执行 `writeoffset` → `readoffset`，`writetranslate` → `readtranslate`，`writerotate` → `readrotate`。读回根中放入 `move-<模式>.SLDPRT` 与 `move-<模式>.json`。也支持 `write` 和 `read` 各跑三个模式。
- 每个模式分别新建 40 × 30 × 10 mm 长方体，移动 +Z 面，偏移或平移 1 → 2 mm，旋转 3 → 5°。体积变化分别核对底面积乘位移或三角楔体积。编辑后显式另存并关闭，独立只读重开验证原始引用、定义、几何和文件摘要。
- 失败时不要继续对失败样件写入。整组能否通过需另核原始业务记录、自然退出和清理结果。

## 首次偏移试验

公开 SDK 单件从更新戳 144 创建偏移 1 mm，重建、身份、6 面及几何检查通过，体积约 13200 mm³，更新戳 148。原位改到 2 mm 的 setter 和提交均已调用，提交与重建均返回成功。重新访问定义时幅值不符，已释放选择访问，最终戳 155、modified=true。旧错误没有包含实际读数，无法据此认定距离保持在 1 mm。没有保存或重开，停止时存在打开的文档，监督强制退出，原轮失败。

针对该路径，使用宿主安装的类型库查询 IMoveFaceFeatureData 并精确分派 VT_R8 属性写入。偏移及盲平移用 [Distance](https://help.solidworks.com/2024/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IMoveFaceFeatureData~Distance.html)，旋转用 Angle。写入一次后，暂存定义只允许精确读到原值或目标值。重建后的新定义必须读到目标值，同时仍要求原面、方向、完整支撑平面与实际几何都通过。首次失败原因尚未由原生对照证实。
