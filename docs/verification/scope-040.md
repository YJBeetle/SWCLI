# v0.4.0 核心能力核对

本页基于 `2f6adbdd` 汇总当时的专项记录，各项的版本和入口单独注明。最终 [v0.4.0](https://github.com/YJBeetle/SWCLI/releases/tag/v0.4.0) 对应 `45c27338`，[标签运行 #1191](https://github.com/YJBeetle/SWCLI/actions/runs/50630718444) 复用了[完整回归 #1165](https://github.com/YJBeetle/SWCLI/actions/runs/50615537962) 的产物。

下表保留 v0.4.0 当时的边界。开发版的连续编辑和重开后单次编辑另见[单边圆角](../design/fillet-radius-edit.md)和[三孔阵列](../design/linear-pattern-edit-a12.md)。

[操作清单](../operations.zh-CN.md)列出参数及文档、更新戳、租约要求。下表的“宿主”指调用 Windows 操作处理器，CLI、SDK、MCP 的实际传输验证单独注明。保存重开只覆盖对应样件。

## 第一批

| 操作 | 已核实 | 使用限制 |
| --- | --- | --- |
| `sketch.dimension-circle-position`、`dimension.set-circle-position` | [CLI 建立 X/Y 驱动，SDK 与 MCP 分别改动一轴](public-modeling-sheets-2026-12-12.md)，重开均读到 (8, 7) mm | 指定贯穿孔。过期戳、碰边和只读写入均拒绝 |
| `sketch.contour` | [水平长圆](public-modeling-sheets-2026-12-12.md)三入口覆盖不同样件。[混合外环与内孔](mixed-contours.md)经宿主保存重开 | 三标准面。单个混合外环可带 1 至 16 个圆孔，不承诺多外环下游操作 |
| `drawing.sheet.activate`、`drawing.sheet.rename` | [三入口切页及同页请求](public-modeling-sheets-2026-12-12.md)，[SDK 改名](../design/drawing-sheet-edits.md) | 改名限两份核定空图副本，安装包不附样件。`drawing.sheet.reorder` 只接受顺序不变 |
| 反向同心 | [原生试验](public-modeling-sheets-2026-12-12.md)验证圆柱引用和轴向 | 不开放写入 |

## 第二批

| 操作 | 已核实 | 使用限制 |
| --- | --- | --- |
| `sketch.set-pitch`、`sketch.set-grid` | [四孔孔距、改径及恢复中心](mixed-contours.md#四孔联动修改并恢复中心)，宿主独立重开 | 既有定位与驱动关系须符合要求。修改后重新获取草图元素 ID |
| `document.set-variables`、`document.set-curve` | [双配置、强制重建、20 实例放样及独立重开](parametric-edits.md) | 变量按原文匹配，重建当前配置。单条引导线倍率不包括替换放样截面或修复作用范围 |
| `feature.linear-pattern`、`feature.linear-pattern-set-pitch` | [宿主直接创建](../design/fixed-linear-pattern.md#references-on-creation)和[改距](../design/linear-pattern-edit-a12.md)均有独立重开证据 | 直接创建 6、8、10、12 mm。仅 8 mm 可在创建会话改距一次。创建时请求三条引用，重开用 `feature.linear-pattern-verify-axis` |
| `feature.set-fillet-radius`、`feature.set-shell-thickness` | [圆角](../design/fillet-radius-edit.md)宿主重开核几何，[抽壳](../design/shell-edit-t18.md) SDK 重开核开口 | 均限创建会话一次修改。圆角 2→1.5、2.5 或 3 mm，专用程序已跨进程核实原边与两张支撑面，重开无编辑授权。抽壳 2→3 mm，显式核验开口后刷新更新戳 |
| `entity.reference-create`、`entity.reference-resolve` | [重建后找回指定面](mixed-contours.md#重建后找回指定面) | 可选面映射限已保存路径的单实体零件。不能唯一定位时停止依赖该面的写入 |
| `assembly.pose.move` | [SDK 偏心移动、保存及独立重开](pose-eccentric.md)核对两组件姿态矩阵 | 固定起点与轴。[宿主独立重开](pose-eccentric.md#移动前的组件引用与重开后的五点)核实原组件引用与五点，未验证连续运动干涉 |
| `drawing.dimension.create` | [操作范围](../operations.zh-CN.md)覆盖 SDK 指定前视标注。[改宽联动](linked-width.md)验证原边、图纸读数与导出 | [独占隐藏宿主](../design/drawing-dimension-candidate.md)临时关闭并恢复尺寸输入提示。限 A4、2:1、指定直边及落点。联动试验用专用程序改宽，不代表公开入口能编辑任意矩形 |

## 几何复核与试改

- [临时求交与体积差](volume-diff.md)用 `entity.volume-diff` 分别报告新增和移除。净变化接近零也可能移孔。实体内部重叠或交集超过原体积时拒绝汇总。
- [受保护面](mixed-contours.md#指定面双向采样偏差)用 `entity.compare-samples` 在对齐的单实体零件间双向采样。检查未匹配区域，不能把有限采样当作整面误差上界。
- [隔离试改](variable-preview.md)用 `document.preview-variables` 操作干净磁盘版的临时副本。单配置独立零件可凭一次性凭据调用 `document.apply-variables`。冲突时重新预览，成功后仍需显式保存。

完整装配运动分析归入 [v0.5.0](../modeling-roadmap.zh-CN.md)。本版不以任意放样修复、任意外来特征写入或全菜单通用化为交付条件。
