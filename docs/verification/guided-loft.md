# 有序引导放样创建

开发分支新增 `feature.guided-loft`，保留原 `feature.loft` 双圆接口。现有验证为离线契约、模拟宿主与失败路径，尚无本入口的 Windows 创建或重开通过记录。

## 输入

先用 `document.diagnose` 的 `parametric=true` 结果读取当前配置、特征名称和更新戳。仅接受活动、可写、未进入草图编辑的单配置零件，要求位于树末端、诊断健康、无需重建、无选择、持有该文档租约。目标宿主为 Windows SOLIDWORKS 2025 SP5。

* `profiles` 从首截面到末截面列出 2–8 个不同的未吸收二维草图名。平行于上视基准面，沿模型 Y 单调排列。每个草图限一个完整圆或 3–32 条直线组成的严格凸闭环。拒绝辅助线、凹多边形、多个轮廓和混合圆弧。
* `guides` 按原生选择顺序列出 1–2 个未吸收的三维草图名，每个含一条方程样条。每条曲线在每个截面上须有唯一交点，交点落在轮廓边界，首末交点为引导线两端。允许参数方向与截面顺序相反。两条曲线不得在截面处重合。
* `kind=boss` 创建首个实体，输入零件须无实体。禁止传作用实体参数。
* `kind=cut` 必须给出 `target_body_index`。单实体指定 0，多实体另传本次同一配置、同一更新戳下 `entity.reference-snapshot` 的 `reference` 作为 `target_reference`。索引从 0 起，按快照顺序。沿用快照的 2–4 实体及面、边总数限制。只允许一个明确目标。引导线交点必须落在目标近似包围盒内，该条件仅用于提前排除明显错误。实际身份由双向原生比较确认。

## 调用

下列名称为示例，使用前替换为当前零件的实际名称。SDK 的 `ctx` 含 `document_id`、`expected_update_stamp`，`target_index` 需依据快照中的几何确定。

```python
plan = dict(configuration="默认", profiles=["截面一", "截面二", "截面三"],
            guides=["引导甲", "引导乙"], kind="cut")
snap = client.entity.reference_snapshot(**ctx).require_result()
plan.update(target_reference=snap["reference"], target_body_index=target_index)
reply = client.feature.guided_loft(**plan, **ctx, lease_id=lease_id)
```

CLI 接受 `swcli feature guided-loft --plan "$PLAN" --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" --json`。将上述 `plan` 序列化为 JSON 对象。MCP 通过 `execute` 指定相同操作及参数，文档、更新戳和租约单独传递。每次建模只调用一个入口。

原生创建后强制重建，读取定义并验证有序来源、非薄壁和显式切除范围，释放选择访问，再核对目标体积方向、非目标实体身份、面边数量和质量属性。操作不保存。以返回的 `stamp_after` 继续。失败保留 `stage`、`attempted`、`creation_returned`、`may_have_changed`、`released` 和清理错误。若有修改可能，重新读取文档和实体，不自动重试或丢弃。

## 原生专项入口

分别在独占空宿主运行，手动交接同字节副本并校验上一轮 SHA-256。每个阶段使用新目录。

1. `scripts/ci/direct_loftwrite_130.py` 的 `run(mode, app, base, record)` 接受 `boss` 或 `cut`。只建三个矩形截面、两条方程引导线和可选双体母件，保存为 `boss.SLDPRT` 或 `cut.SLDPRT`。
2. 将上一步文件复制到新根。调用 `scripts/ci/verify_loftwrite_130.py` 的 `run(mode, endpoint, base, record)`，模式 `writeboss` 或 `writecut`，公开 SDK 一次创建并显式保存。首错停止，保留 SDK 原始响应。
3. 将保存件复制到独立新宿主根目录，调用同一验证脚本的 `readboss` 或 `readcut`。只读重开检查特征、重建状态、体积范围和对照实体。此阶段未重新访问放样定义，不能替代跨进程引用核验。

切除阶段的实体选择标记 8、关闭自动选择后的实际作用范围、重建前后实体身份及生成表面精度均需原生实测。若拒绝，不回退到自动选取所有实体。


### Windows 首轮凸台与选区诊断

首轮三矩形、双引导线样件中，原生凸台创建返回了对象，更新戳从 168 到 170，文档已修改。创建后选区与写前的五项输入不符，未重建、未访问定义、未保存。监督进程强制回收了本轮实例。该轮没有记录选区的实际数量、标记或类型，无法据此判断是否自动选中了新特征。

后续候选在创建后单列 `post-selection` 阶段。允许选区为空、原输入完整保留，或仅选中刚返回的特征。后一种情况要求类型 22、标记 0、无输入标记残留，通过全选区和未标记两种方式取得的对象均与返回特征双向同一。清理前复核文档、租约、更新戳并再次核验选区。未知、部分替换或身份不对称时保留选区并报告首错。该路径已做离线对照，待实机确认。
