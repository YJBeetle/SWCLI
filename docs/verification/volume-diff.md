# 临时实体与体积差异

开发版 `entity.volume-diff` 对比两个已打开的零件。A 为基准，B 为待比较件。把 B 的临时副本沿零件模型坐标轴平移后，测量两件的公共材料、增加量和移除量。无需选择、激活、重建或保存。平移不会改变零件或装配体中的实际位置。

```sh
swcli --session modeler entity volume-diff \
  --document "$A" --if-update-stamp "$SA" \
  --other-document "$B" --other-update-stamp "$SB" \
  --translation-mm '[0,0,0]' --json
```

SDK 调用示例

```python
diff = client.entity.volume_diff(
    document_id=a, expected_update_stamp=stamp_a,
    other_document_id=b, other_update_stamp=stamp_b,
    translation_mm=[0., 0., 0.],
).require_result()
print(diff["added_mm3"], diff["removed_mm3"], diff["net_mm3"])
```

MCP 通过 `execute` 传入相同操作名，首个文档和更新戳放在请求上下文，`other_document_id`、`other_update_stamp`、`translation_mm` 放在 `parameters`。

## 读数与限制

- 两件必须为同会话的不同文档，使用当前配置。每件 1 至 4 个实体，合计每件最多 64 面。包含隐藏实体，拒绝曲面体混入、草图编辑中、更新戳失效和同一零件内部的体积重叠。
- `bodies` 和 `translated_bodies` 为本次计算的两组实体。每个交集分块记录两侧从零开始的索引、体积和质心。索引只用于本次结果。坐标为 mm，体积为 mm³。副本仅用于本次请求。
- 用 SOLIDWORKS 原生 `CheckInterferenceBetweenTwoBodies` 对临时副本逐对求交，排除重合面接触。交集体积为所有分块之和。新增量为 B 减交集，移除量为 A 减交集，净变化为 B 减 A。零体积交集不能区分相切和分离。净变化为零也不能证明两件相同。
- 任何单个实体参与的交集体积之和超出其体积的相对偏差大于 1e-9 时拒绝。微小负余量按零报告。调用方须按模型精度判读微小正余量。最多返回 256 个交集分块。未提供自动配准、差集几何、可复用实体句柄或正式布尔特征。

## 指定旋转

仅平移时省略所有旋转参数。需要旋转时同时传入以下三个选项。

```sh
swcli --session modeler entity volume-diff \
  --document "$A" --if-update-stamp "$SA" \
  --other-document "$B" --other-update-stamp "$SB" \
  --rotation-axis '[0,0,1]' --pivot-mm '[1,2,0]' --angle-deg 90 \
  --translation-mm '[1,0,0]' --json
```

B 的所有实体副本先绕穿过指定点的单位轴按右手规则旋转，再沿原模型坐标轴平移。SDK 和 MCP 参数名为 `rotation_axis`、`pivot_mm`、`angle_deg`，角度范围为 −360 至 360 度。上例将原点移到 (4,1,0) mm。返回的 `translated_bodies` 为完成全部变换后的结果。宿主核对原生矩阵、刚体体积及变换后的质心，拒绝不一致的变换。

## Windows 宿主验证

在 `e0e79517` 上用公开 SDK 对比 463 面与 762 面的两个只读台阶件。第一件返回 `PersistentReferenceUnsupportedScope`，提示 `actual=463, limit=64`。操作在读取面数组前停止，没有求交结果。两份文件的摘要均未变化。即使[装配扫描](assembly-motion.md#两个-2048-面实例)能处理这两种规模，也要先按体积差异操作自身的上限检查输入。

临时长方体对照使用 10 × 6 × 3 mm 实体。沿 Z 平移 0、1、3、4 mm 后，交集分别为 180、120、0、0 mm³。1 mm 对照的交集质心 Z 为 2 mm。

宿主操作入口复用[两组等径四孔板](mixed-contours.md)，每件还含独立的 180 mm³ 长方体。用同件副本平移 0、1、10、11 mm，分别验证完全重合、两块交集、相切和分离。两块交集分别为 2794.181484 和 120 mm³。

孔距从 9 × 6 改为 12 × 8 mm，半径均为 2 mm，板厚 10 mm。两孔中心各移动 √2 mm，另两孔各移动 √5 mm。用两等圆相交面积独立计算单侧材料变化为 279.807715 mm³。交换基准和待比较件后再次核对，两次新增和移除量均符合该值，净变化绝对值均小于 1e-9 mm³。

独立旋转组保持两份同件副本只读。绕原点 Z 轴 90° 交集为 108 mm³，上述偏心旋转并平移后为 72 mm³，交集质心 (3,0,1.5) mm。绕 X 轴 ±90° 均为 90 mm³，交集质心 Y 分别为 −1.5 和 1.5 mm。绕 Y 轴 −90° 为 54 mm³。另用空间对角线 (1,1,1)/√3 过原点旋转 ±120°。两次交集均为 54 mm³，正向质心 (1.5,0,1.5) mm，反向质心 (0,1.5,1.5) mm。循环置换坐标可独立验证方向。

所有只读副本的更新戳、修改状态及文件哈希保持不变。各组 CAD 及任务自然退出 0。用 `python scripts/ci/check_volume_diff.py <证据目录>` 核对归档。三入口做便携契约测试。异常返回另有模拟测试。

内部重叠反例在独立可写副本中临时插入沿 Z 偏移 1 mm 的长方体，得到 3 个实体。制样后文档已修改，更新戳 301。将该文档分别作为 A 和 B，操作均拒绝重复计数，不发布部分结果。两次拒绝后实体包围盒、更新戳和修改标志与制样后相同。关闭时放弃制样改动，源文件与两份副本哈希保持一致。

## 同形放样件的求交限制

[变量预览](variable-preview.md)遇到初始求交超过实体体积的情形。独立对照只打开一个只读放样件，直接取同一实体的两个内存副本，不改参数或位置。原实体、两个副本和操作后原实体的体积均约 2280.721295 mm³，求交输出的唯一实体约 2280.806881 mm³，多出 0.085586 mm³。原件更新戳保持 225。该差异在求交结果的质量属性读数中出现，尚不能区分几何构造与数值积分的影响。继续拒绝汇总，避免把无效交集解释为零差异。
