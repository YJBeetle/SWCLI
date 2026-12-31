# SWCLI 开发版操作盘点

以下统计开发版 的公开操作。历史统计基线 [8a94c1e4](https://github.com/YJBeetle/SWCLI/tree/8a94c1e4b3d63f21d64731429fa7d4ae84ea7a0d)，目标为 SOLIDWORKS 2025。按 [操作目录](../src/swcli/operation_schemas.py)的唯一操作名统计。客户端本地命令（升级、离线计划、预览等）不单独累计。

## 先看结论

安装 [v0.5.0](https://github.com/YJBeetle/SWCLI/blob/v0.5.0/docs/operations.zh-CN.md) 的用户可查该版本的 209 项操作。[v0.6.0](https://github.com/YJBeetle/SWCLI/blob/v0.6.0/docs/operations.zh-CN.md) 新增 24 项。v0.6.1 沿用全部 233 个操作名和 221 个直接 CLI 命令，为打开与诊断新增可选参数。开发版新增只读 `entity.face-trace`、`document.equations` 和限定写入 `document.set-equation`。近期变更和专项验证见[建模路线](modeling-roadmap.zh-CN.md)与[开发进度](status.md)。切换版本前请向当前 daemon 查询操作及参数。

| 分组 | 通用 | 限定 | 只读 | 写入关闭 | 合计 |
| --- | ---: | ---: | ---: | ---: | ---: |
| assembly | 1 | 5 | 12 | 0 | 18 |
| daemon | 1 | 0 | 3 | 0 | 4 |
| dimension | 0 | 2 | 4 | 0 | 6 |
| document | 15 | 29 | 30 | 0 | 74 |
| drawing | 1 | 17 | 11 | 0 | 29 |
| entity | 0 | 0 | 14 | 0 | 14 |
| feature | 0 | 42 | 7 | 0 | 49 |
| part | 0 | 1 | 0 | 0 | 1 |
| plane | 0 | 3 | 4 | 0 | 7 |
| sketch | 0 | 20 | 6 | 0 | 26 |
| workspace | 7 | 0 | 1 | 0 | 8 |
| 合计 | 25 | 119 | 92 | 0 | 236 |

- 通用指不绑定特定试件的日常操作，仍受格式、状态、配置和权限限制。限定包括固定参数、拓扑、平台或模板要求，以及会触发临时回滚的显式核验。只读以不提交模型或文件修改为口径，允许在会话内分配句柄和快照。写入关闭表示实质变更被拒绝。
- 三位上下文依次为文档 ID、预期更新戳、租约 ID。必、可、禁取自请求 schema。具体参数组合或宿主可以更严格。使用 `swcli capabilities --operation 操作名 --json` 查询运行版本，写前重新确认上下文。
- [生成 SDK](../src/swcli/sdk/_generated.py)覆盖全部 236 项。224 项有点号直接换空格的 CLI 命令路径，其余为 4 项服务操作及 8 项工作区传输协议。服务使用 capabilities 和 daemon 子命令，分块传输由客户端封装。MCP 通用 execute 对关机禁用，须用 daemon_stop。静态路径不表示在 Windows 上实跑过所有参数或客户端。
- [完整回归 #1077](https://github.com/YJBeetle/SWCLI/actions/runs/49745849200)列只计成功且已完成的事件报告，要求清理无错、结果 ok、操作名匹配。CLI 要求命令含 swcli 且退出 0，协议要求外层 success。用 `python scripts/ci/check_operation_inventory.py 解压后的报告目录` 可逐行比对。共命中 53 项，其中 CLI 46 项、直接协议 22 项、重叠 15 项。协议不能推定 SDK 或 MCP。空栏表示此口径没有证据，不能据此判定失败。
- 专项列补充[历次实测](status.md)，包括与发布版不同提交上的窄范围验证。P7 三入口为 CLI、SDK 和 MCP DaemonBridge，未覆盖 stdio。重开补证保留原写入轮失败。未列出的入口、反例和跨进程身份均不推定通过。部分文档属性操作与平台细则见[产品路线](roadmap.md)。

## assembly

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `assembly.add-component` | 通用 | 可可可 | 按文件与配置插入零件，要求目标装配及引用可解析 | CLI | — |
| `assembly.mates.configurations` | 只读 | 必必可 | 读取双配置装配的平行配合压缩状态 | — | — |
| `assembly.mates.create` | 限定 | 必必必 | 按目标快照创建配合，支持空配合组反向同心及距离配合同心导向 | — | [反向同心](verification/concentric-alignment.md) |
| `assembly.mates.delete` | 限定 | 必必必 | 仅删除快照内可识别的配合 | — | — |
| `assembly.mates.edit` | 限定 | 必必必 | 复核面索引替换、同源双实例对齐距离或同心导向下的距离驱动，保护方向 | — | [距离驱动](verification/mechanism-130.md) |
| `assembly.mates.list` | 只读 | 必必可 | 枚举配合与状态，编辑前刷新快照 | — | [同源双实例的同向和反向圆柱同心](verification/concentric-alignment.md) |
| `assembly.mates.suppress` | 限定 | 必必必 | 限定平面平行配合，仅指定非活动配置 | — | — |
| `assembly.mates.suppression-targets` | 只读 | 必必必 | 双配置装配中的平行配合压缩快照 | — | — |
| `assembly.mates.targets` | 只读 | 必必必 | 检查配合端点与候选目标 | — | — |
| `assembly.pose.move` | 限定 | 必必必 | 指定双圆柱组件位姿，含固定偏心 X 轴，拒绝任意预旋转 | — | SDK 保存重开 |
| `assembly.pose.preview` | 只读 | 必必必 | 预演支持的位姿变换，不提交变换 | — | — |
| `assembly.reference-compare` | 只读 | 可可禁 | 比较装配引用，组件变化须核实 | — | — |
| `assembly.reference-snapshot` | 只读 | 可可禁 | 捕获装配引用快照，不保证跨重建唯一 | — | — |
| `assembly.scan-cylinders` | 只读 | 必必禁 | 同源或双源 X24 双圆柱副本扫描交叠体积，支持指定实例、双轴比例联动、采样间隙及最近点 | — | [宿主验证](verification/assembly-motion.md) |
| `assembly.scan-preflight` | 只读 | 必必禁 | 活动装配的选区数、重建及读写状态，最多 64 个顶层实例的源件与组件面数、单体原始标志。配置不符时仍查实例，不判定能否扫描 | — | [装配预检](verification/assembly-motion.md#装配预检) |
| `assembly.scan-solids` | 只读 | 必必禁 | 两个单实体副本按装配轴旋转，[源体和组件体各最多 2048 面](verification/assembly-motion.md#大件输入核验)，支持[当前姿态快照](verification/assembly-pairs.md#当前姿态快照)、[显式指定加工体标志](verification/assembly-pairs.md#按实例实体标志扫描)、[按实例引用配置扫描](verification/assembly-pairs.md#按实例引用配置扫描)及[保留普通选区](verification/assembly-pairs.md#保留普通选区)、[指定两件扫描](verification/assembly-pairs.md#指定两件扫描)或[显式排除同源的第三实例](verification/assembly-pairs.md)，可[逐点指定从动角](verification/assembly-motion.md#逐点指定从动角)、[固定平移](verification/assembly-motion.md#旋转后平移移动件)、[逐点平移](verification/assembly-motion.md#逐点指定主动件平移)、[往返与停留](verification/assembly-motion.md#直线往返与主动件停留)或[沿从动轴偏移](verification/assembly-motion.md#沿从动轴偏移)，或按[成对局部轴与齿数](verification/gear-motion.md)联动，逐姿态测量交叠体积，可选[干涉面的面积与坐标](verification/assembly-motion.md#干涉面的面积与坐标)、[干涉采样点的源特征](verification/tracefaces.md)、[分块与质心](verification/assembly-motion.md#干涉分块与质心)和[原生点对距离](verification/assembly-motion.md#原生点对距离) | — | [偏心双实体](verification/assembly-motion.md#偏心双实体) |
| `assembly.targets.list` | 只读 | 必必可 | 按组件清单枚举装配目标 | — | — |
| `assembly.targets.validate` | 只读 | 必必必 | 校验目标身份与上下文，歧义拒绝 | — | — |

## daemon

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `daemon.capabilities` | 只读 | 禁禁禁 | 查询当前服务操作与可选 schema | — | — |
| `daemon.health` | 只读 | 禁禁禁 | 查询服务及宿主连接，不能证明模型可编辑 | — | — |
| `daemon.runtime-status` | 只读 | 禁禁禁 | 查询运行状态和当前进程信息 | — | — |
| `daemon.shutdown` | 通用 | 禁禁禁 | 请求停止服务，活动文档可能阻止停止 | — | — |

## dimension

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `dimension.discover-circle-position` | 只读 | 必必禁 | 识别受支持圆心定位尺寸 | — | — |
| `dimension.discover-diameter` | 只读 | 可可禁 | 查找指定圆的直径驱动尺寸 | 协议 | — |
| `dimension.discover-rectangle` | 只读 | 可可禁 | 识别受支持矩形的驱动尺寸 | 协议 | — |
| `dimension.inspect` | 只读 | 可可禁 | 读取已注册尺寸，句柄限当前文档 | 协议 | — |
| `dimension.set` | 限定 | 可可可 | 修改受支持驱动尺寸。已绑定中心距须传 `from_distance_mm`、文档 ID、更新戳和租约，重建后重读 | 协议 | [驱动距离](verification/constraints-130.md) |
| `dimension.set-circle-position` | 限定 | 必必可 | 沿指定轴修改圆心定位，依赖对应草图 | — | — |

## document

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `document.annotation-font` | 只读 | 可可禁 | 读取文档注解字体 | CLI | — |
| `document.annotation-font-set` | 限定 | 可必必 | 按旧值修改支持的注解字体字段 | CLI | — |
| `document.annotation-option-set` | 限定 | 可可可 | 校验预期值后修改单个注解选项 | CLI | — |
| `document.annotation-options` | 只读 | 可可禁 | 返回支持的注解选项 | CLI | — |
| `document.close` | 通用 | 可可可 | 关闭目标文档，未保存变更须明确处理 | CLI、协议 | — |
| `document.create` | 通用 | 禁禁禁 | 新建零件、装配或工程图，工程图需模板与投影法 | CLI、协议 | — |
| `document.detailing-assembly-option-set` | 限定 | 必必必 | 仅装配体出详图选项，核对原选项 | — | — |
| `document.detailing-line-option-set` | 限定 | 必必必 | 仅支持的线条字段，核对原选项 | — | — |
| `document.detailing-line-options` | 只读 | 可可禁 | 读取出详图线条选项 | — | — |
| `document.detailing-option-set` | 限定 | 必必必 | 仅出详图白名单字段，核对原选项 | — | — |
| `document.detailing-options` | 只读 | 可可禁 | 枚举支持的出详图字段 | — | — |
| `document.detailing-part-slot-option-set` | 限定 | 必必必 | 空白第一角 GB A4 背景图，校验八项旧值 | — | — |
| `document.detailing-part-slot-options` | 只读 | 可可禁 | 读取零件槽选项 | — | — |
| `document.equations` | 只读 | 必必必 | 持租约读取活动零件或装配当前配置的方程原文、求值、全局变量标志和配置选项 | — | [单行方程](verification/equation-edit.md) |
| `document.diagnose` | 只读 | 可可禁 | 诊断文档状态，可用 `--assembly-references` 查活动装配各实例和指定组件对的加载情况，不检查干涉 | CLI、协议 | [整机与组件对](verification/assembly-reference-diagnostics.md) |
| `document.diameter-precision` | 只读 | 必可禁 | Windows 33.5.0 零件直径主精度 | — | — |
| `document.diameter-precision-profile` | 只读 | 必可禁 | 读取直径精度配置及相关字段 | — | — |
| `document.diameter-precision-set` | 限定 | 必必必 | 后台零件直径主精度 3→7，另有同值检查 | — | — |
| `document.dimension-format` | 只读 | 可可禁 | 读取尺寸格式字段 | — | — |
| `document.dimension-format-set` | 限定 | 必必必 | 按文档类型和字段范围修改尺寸格式 | — | — |
| `document.dimxpert-features` | 只读 | 可可禁 | 枚举已有 DimXpert 特征 | — | — |
| `document.dimxpert-flatness` | 只读 | 可可禁 | 读取 DimXpert 平面度信息 | — | — |
| `document.display-option-set` | 限定 | 可必必 | 修改白名单显示字段，保留其他值 | CLI | — |
| `document.display-options` | 只读 | 可可禁 | 读取文档显示选项 | CLI | — |
| `document.drafting-standard` | 只读 | 可可禁 | 读取制图标准 | CLI | — |
| `document.drafting-standard-identity` | 只读 | 可可禁 | 核对制图标准身份 | — | — |
| `document.drafting-standard-set` | 限定 | 可必必 | 在允许的标准之间切换，须核验相关字段 | CLI | — |
| `document.export` | 通用 | 可可可 | 按文档类型导出，严格 STEP 放宽值 1 仅适用已保存且未修改的普通零件 | CLI | — |
| `document.font-scope-set` | 限定 | 必必必 | 指定字体作用域与字段，匹配预期字体及相关快照 | — | — |
| `document.font-scopes` | 只读 | 可可禁 | 读取支持的字体作用域 | — | — |
| `document.hole-table-option-set` | 限定 | 必必必 | 修改孔表默认字段，不编辑现有孔表 | — | — |
| `document.hole-table-options` | 只读 | 可可禁 | 读取孔表默认选项 | — | — |
| `document.image-quality` | 只读 | 可可禁 | 读取图像质量设置 | — | — |
| `document.image-quality-set` | 限定 | 可必必 | 逐字段更新，要求原质量快照 | — | — |
| `document.inspect` | 只读 | 可可禁 | 返回文档状态及更新戳 | CLI、协议 | — |
| `document.lease.acquire` | 通用 | 可禁禁 | 为当前会话取得文档租约 | CLI、协议 | — |
| `document.lease.release` | 通用 | 禁禁必 | 释放持有的文档租约 | CLI | — |
| `document.lease.renew` | 通用 | 禁禁必 | 续期有效租约 | CLI、协议 | — |
| `document.lease.status` | 只读 | 可禁禁 | 查询当前租约状态 | CLI | — |
| `document.line-font` | 只读 | 可可禁 | 读取线型与线宽等受支持设置 | — | — |
| `document.line-font-set` | 限定 | 可可可 | 修改指定线型字段 | — | — |
| `document.list` | 只读 | 禁禁禁 | 列举当前宿主文档及活动状态 | CLI、协议 | — |
| `document.measure` | 只读 | 可可禁 | 读取几何测量，精度依赖模型和原生接口 | CLI、协议 | — |
| `document.open` | 通用 | 禁禁禁 | 打开文件并核查实际只读及解析模式，`--explain-load` 分开解码原生错误和警告，引用另查 | CLI、协议 | [错误位与打开模式](verification/assembly-reference-diagnostics.md) |
| `document.properties` | 只读 | 可可禁 | 读取文档或配置自定义属性 | CLI | — |
| `document.property-add` | 通用 | 可可可 | 新增指定类型的自定义属性 | CLI | — |
| `document.property-delete` | 通用 | 可可可 | 删除已存在的指定属性 | CLI | — |
| `document.property-set` | 通用 | 可可可 | 修改已有属性，可要求原类型为文本 | CLI | — |
| `document.property-summary` | 只读 | 可可禁 | 读取属性摘要 | CLI | — |
| `document.verify-loft-scope` | 限定 | 必必必 | 核对 2 至 8 个平行单圆截面、一至两条引导线和唯一作用实体，多实体时指定原快照和目标索引，释放选择访问后返回新戳。[显式零计数](verification/parametric-diagnostics.md#显式零计数的诊断)只补诊断，仍拒绝 | — | [放样截面与双实体目标](verification/parametric-diagnostics.md) |
| `document.check-rollback` | 限定 | 必必必 | 临时移至末尾并重建，检查后恢复原回退位置 | — | 受控双配置件 |
| `document.apply-variables` | 限定 | 必必必 | 凭一次性预览 ID 重放同一变量计划并核对体积，不保存 | — | [四孔板、重复凭据与冲突](verification/variable-preview.md#用一次性凭据应用预览) |
| `document.preview-variables` | 限定 | 必必必 | 在临时副本上预览变量变更并比较体积，随后丢弃 | — | 隐藏实例中的单配置只读零件 |
| `document.set-variables` | 限定 | 必必必 | 全配置数值常量，逐项核对原文，强制重建当前配置 | — | 受控双配置件 |
| `document.set-equation` | 限定 | 必必必 | 已保存、未修改的单配置零件或装配，指定无依赖方程引用的全局变量名，用完整旧方程匹配后替换完整表达式，重建并核对目标求值与其他行，不保存 | — | [单行方程](verification/equation-edit.md) |
| `document.set-curve` | 限定 | 必必必 | 原位改 XYZ、多项式和三角函数，单次改参数域或端点锁定，核对变量与下游引用 | — | [双引导线](verification/equation-curve-130.md) |
| `document.rebuild` | 通用 | 可可可 | 触发重建，可能改变更新戳及几何 | — | — |
| `document.render` | 通用 | 可可可 | 输出渲染图像，受宿主图形环境影响 | — | — |
| `document.save` | 通用 | 可可可 | 原位保存，检查 document_after 及错误警告 | CLI | — |
| `document.save-as` | 通用 | 可可可 | 原生另存，确认目标路径和保存后身份 | CLI、协议 | — |
| `document.summary` | 只读 | 可可禁 | 读取摘要信息 | CLI | — |
| `document.summary-set` | 限定 | 可可可 | 修改支持的摘要字段 | CLI | — |
| `document.table-option-set` | 限定 | 必必必 | 仅表格默认选项，不改表内单元格 | — | — |
| `document.table-options` | 只读 | 可可禁 | 查询表格默认选项 | — | — |
| `document.tolerance-set` | 限定 | 必必必 | 修改默认公差白名单字段，核对旧值 | — | — |
| `document.tolerances` | 只读 | 可可禁 | 读取默认公差 | — | — |
| `document.unit-profile` | 只读 | 可可禁 | 读取完整支持范围的单位快照 | — | — |
| `document.unit-profile-set` | 限定 | 可必必 | 用预期快照修改特定单位字段 | — | — |
| `document.units` | 只读 | 可可禁 | 读取单位设置 | CLI | — |
| `document.units-set` | 限定 | 可可可 | 按允许组合更改单位 | CLI | — |
| `document.use` | 通用 | 必禁禁 | 选择会话当前文档，要求精确文档 ID | — | — |
| `document.edit-loft` | 限定 | 必必必 | 回退条位于末端时核验或替换放样切除的截面或引导线，开发版可按序增减引导线，单独设置显式目标。双配置需显式列全，可按序增补或移除引导线，也可一次按原位置等量替换多个截面，增减引导线另行提交。开口重叠或壁点归属不唯一时拒绝。可传 `expected_downstream_pattern` 核验双配置下游圆周阵列，替换截面可另传编辑后壁点与开口点。另可用 `expected_downstream_through_cut` 核验同体下游贯穿孔，嵌套 `mouth` 可检查一个孔口的[圆角或倒角](verification/loft-edit-130.md#贯穿孔的单端圆角与倒角)。v0.6.0 的 `repair-auto` 在选择访问前拒绝，不自动改用显式目标 | — | [放样编辑](verification/loft-edit-130.md) |
| `document.preview-experiment` | 限定 | 必必必 | 在独占隐藏实例中从活动零件内存生成临时副本，试改并比较几何，按需登记一次性应用凭据 | — | [隔离试改](verification/live-experiments.md) |
| `document.apply-experiment` | 限定 | 必必必 | 核对文档、活动配置、更新戳、租约与原计划，消耗凭据后在原件内存重放，不自动保存 | — | [隔离试改](verification/live-experiments.md) |

## drawing

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `drawing.bom.edit` | 限定 | 必必必 | 仅目标 BOM 单元格，校验旧文本 | — | — |
| `drawing.bom.insert` | 限定 | 必必必 | 按装配、视图、配置及模板插入 BOM | — | — |
| `drawing.bom.list` | 只读 | 必必可 | 枚举已有 BOM | — | — |
| `drawing.detail` | 只读 | 必必禁 | 按页、父视图及标签核对局部视图 | — | — |
| `drawing.detail-create` | 限定 | 必必必 | 使用限定父视图、圆及落点创建局部视图 | — | — |
| `drawing.detail-label-set` | 限定 | 必必必 | 校验原标签后修改指定局部视图标签 | — | — |
| `drawing.dimension.create` | 限定 | 必必必 | 独占单页横向 A4 前视图，对模型 X 向可见直边创建关联水平尺寸，自定图纸内落点 | — | [实测与限制](verification/drawing-dimension-130.md) |
| `drawing.dimension.preflight` | 只读 | 必必必 | 复核模型边和视图投影、可见性及落点，创建时重新检查 | — | [可见边](verification/drawing-dimension-130.md) |
| `drawing.hole-table.insert` | 限定 | 必必必 | 已核钻孔板前视图的简体中文 IPS 孔表 | — | — |
| `drawing.hole-table.inspect` | 只读 | 必必可 | 核查受支持孔表 | — | — |
| `drawing.projected-view.create` | 限定 | 必必必 | A4 单 Named 前视图生成对齐上视，限定比例和偏距 | — | SDK 保存、重开补证 |
| `drawing.projected-view.inspect` | 只读 | 必必必 | 检查前视、上视及父子关系 | — | SDK 读 |
| `drawing.revision-table.edit` | 限定 | 必必必 | 修订表指定文本替换，核对原文 | — | — |
| `drawing.revision-table.insert` | 限定 | 必必必 | 按图页及模板插入修订表 | — | — |
| `drawing.revision-table.inspect` | 只读 | 必必可 | 读取指定修订表 | — | — |
| `drawing.revision-table.print-pdf` | 限定 | 必必可 | 指定修订表场景打印 PDF，依赖打印环境 | — | — |
| `drawing.section` | 只读 | 必必禁 | 按父视图、配置与标签检查剖视 | — | — |
| `drawing.section-create` | 限定 | 必必必 | 在受支持父视图上创建指定剖视 | — | — |
| `drawing.sheet.activate` | 通用 | 必必必 | 按页序和当前状态切换图页 | — | — |
| `drawing.sheet.current` | 只读 | 必必禁 | 读取活动图页 | — | — |
| `drawing.sheet.edit-inspect` | 只读 | 必必禁 | 读取页序、名称和活动页 ID，可显式允许有修改标志的只读副本 | — | [图页核验](design/drawing-sheet-edits.md) |
| `drawing.sheet.list` | 只读 | 必必禁 | 读取图页清单 | — | — |
| `drawing.sheet.rename` | 限定 | 必必必 | 仅两份已核空白图的独立副本，活动页一次改名 | — | SDK 保存重开 |
| `drawing.sheet.reorder` | 限定 | 必必必 | 同序无操作，2–16 页无格式空白 A4 图的独立副本可按 ID 重排并可选逐页重建 | — | [重排与重开](design/drawing-sheet-edits.md#空白图页重排开发版) |
| `drawing.standard-views` | 限定 | 可可可 | 指定源与配置生成标准三视图 | CLI | — |
| `drawing.view.insert` | 限定 | 必必必 | 插入受支持的独立右视图 | — | — |
| `drawing.view.move` | 限定 | 必必必 | 指定右视图沿 X 移 1 mm，与比例修改共用一次机会 | — | — |
| `drawing.view.position` | 只读 | 必必必 | 读取视图位置及布局 | — | — |
| `drawing.view.scale` | 限定 | 必必必 | 指定右视图从 2:1 改为 1:1 | — | — |

## entity

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `entity.volume-diff` | 只读 | 必必禁 | 临时实体交集与新增、移除体积，可按每对实体和整体复核反序求交差值。交集超过任一侧输入体积上限时[拒绝并报告具体读数](verification/volume-diff.md#交集超过输入体积的诊断) | — | 四孔板移孔及平移 |
| `entity.compare-samples` | 只读 | 必必禁 | 两个已对齐单实体零件的指定面双向采样偏差 | — | 20 实例放样、同件对照与[等体积移槽](verification/mixed-contours.md#等体积移槽与逐面偏差) |
| `entity.closest-points` | 只读 | 可可禁 | 批量最近点和 UV，可选[并列最近面](verification/mixed-contours.md#并列最近面)和法向投影，单实体可限定候选面 | — | 四孔板与 20 实例放样 |
| `entity.counts` | 只读 | 可可禁 | 当前配置下 1 至 4 个实体、无曲面体，仅读取面数和边数，按默认上限检查数量 | — | [三份零件 SDK 实测](verification/entity-counts.md) |
| `entity.surface-page` | 只读 | 必必禁 | 每页 1 至 64 个面，按类型筛选，可选小面、批量最近点或面对应的显示网格 | — | [分页最近点](verification/entity-counts.md#分页最近点)和[网格遗漏](verification/surface-tessellation.md) |
| `entity.surfaces` | 只读 | 可可禁 | 当前配置按实体读取面面积及平面、圆柱面参数，无编辑句柄 | — | 双实体 18 面只读复核 |
| `entity.face-trace` | 只读 | 必必禁 | 显式指定 `projection_limit_mm` 可在双曲率形变模式下核验三点微小位移。两个模型空间内部点追溯单实体矩形面的分裂或合并，传 `bridge_mm` 改为曲面三点采样，可选 `require_double_curvature` 核对两个主曲率及原生曲面类型，另报原生引用命中，局部见证偏移或曲率不符时报告首个失败点，可显式启用[形变后只读重定位](verification/entity-counts.md#局部形变后显式重定位) | — | [见证点](verification/entity-counts.md) |
| `entity.inspect` | 只读 | 可可禁 | 按类型与句柄检查实体 | CLI | — |
| `entity.list` | 只读 | 可可禁 | 单实体完整枚举面或边，每类最多 64 项，重建后重新发现 | CLI | [面数限制](verification/profile-extrusion.md#只读复核完整面数上限) |
| `entity.reference-compare` | 只读 | 可可禁 | 比较持久引用和当前实体，开发版大件模式可显式报告新增面边，失败时可诊断数量变化与引用冲突 | — | [增量比对](verification/entity-counts.md#局部新增面边后的引用重定位) |
| `entity.reference-create` | 只读 | 可可禁 | 创建引用令牌，不修改模型几何 | — | — |
| `entity.reference-resolve` | 只读 | 可可禁 | 从引用重新定位，歧义时拒绝 | — | — |
| `entity.reference-snapshot` | 只读 | 可可禁 | 记录实体引用快照 | — | — |
| `entity.edge-page` | 只读 | 必必禁 | 按页核对裁剪边长和邻面，可指定局部面或标记短边和小面 | — | [边分页](verification/edge-pages.md) |

## feature

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `feature.chamfer` | 限定 | 必必必 | 指定竖边等距 2 mm 或 2.54 mm / 45°，[轮毂上端](verification/mixed-contours.md#轮毂外圆倒角)或[简单圆柱及圆管两端逐次加工](verification/mixed-contours.md#简单圆柱和圆管外圆倒角)外圆等距 2 mm | — | — |
| `feature.full-circle-pattern` | 限定 | 必必必 | 圆盘外圆柱面定轴，默认 Z，可指定 X 或 Y，单个轴向贯穿孔，整周等距 2 至 60 个实例（含种子） | — | [SDK 20/30 实例，原生重开](verification/full-circle.md) |
| `feature.set-circle-count` | 限定 | 必必必 | 创建后显式保存或重开并提供文件 SHA-256，按原主轴和旧数量单次修改整周实例数，2 至 60 含种子 | — | [阵列改数](verification/full-circle.md) |
| `feature.circular-pattern` | 限定 | 必必必 | 指定种子与轴，仅 25°×3、30°×3、45°×2 | — | SDK 25°×3 重开几何 |
| `feature.cut-extrude` | 限定 | 可可可 | 受支持草图盲切或贯穿，核对母体 | CLI | — |
| `feature.extrude` | 限定 | 可可可 | 受支持闭合草图的凸台拉伸 | CLI、协议 | — |
| `feature.extrude-profile` | 限定 | 必必必 | 按材料区创建首个盲凸台，或在已有单实体上增料、切除。含偏置距离 | — | [选择和成品核验](verification/profile-extrusion.md) |
| `feature.fillet` | 限定 | 可可可 | 单边或[长方体任意两条不同竖边](design/fillet-radius-edit.md#双边选边顺序开发版)恒定半径圆角，双边须显式指定文档、戳和租约，R2 返回七条引用 | CLI | 单边 CLI，双边另见专项记录 |
| `feature.inspect` | 只读 | 可可禁 | 按注册 ID 检查特征 | CLI | — |
| `feature.inspect-shell` | 只读 | 必必必 | 被动读取抽壳，开口证明不足时拒绝 | — | — |
| `feature.linear-pattern` | 限定 | 必必必 | 三实例直线阵列，节距 6、8、10 或 12 mm，可用 `--include-references` 返回阵列、种子与方向边引用 | — | [四档宿主创建和独立重开](design/fixed-linear-pattern.md#references-on-creation) |
| `feature.linear-pattern-inspect` | 只读 | 必禁禁 | 被动读取，方向轴不可见时拒绝 | — | — |
| `feature.linear-pattern-set-pitch` | 限定 | 必必必 | 创建会话或重开后显式准备的三孔阵列可改至 6、10 或 12 mm，显式保存后可[连续改距](design/linear-pattern-edit-a12.md#同一会话连续改距) | — | 三档宿主保存、独立重开核原阵列、种子和方向 |
| `feature.linear-pattern-verify-axis` | 限定 | 必必必 | 选择访问核轴并释放，更新戳推进。可写件可凭文件摘要和三条引用[准备一次改距](design/linear-pattern-edit-a12.md#重开后显式准备改距) | — | SDK 核验 |
| `feature.list` | 只读 | 可可禁 | 按族枚举特征，可选圆角、圆周阵列、基准轴和简单孔（开发版 `--simple-holes`），另可用 `--loft-cuts` 登记直接放样切除 | CLI | [多种子](verification/radial-pattern.md) |
| `feature.loft` | 限定 | 必必必 | 两个受支持截面，无通用引导线 | — | — |
| `feature.mirror` | 限定 | 必必必 | 受支持种子绕 Right 面镜向 | — | — |
| `feature.revolve` | 限定 | 必必可 | 限定轮廓、构造轴与旋转角 | — | — |
| `feature.revolve-cut` | 限定 | 必必必 | 已保存单圆柱、固定矩形和构造轴，切除 90° | — | SDK 创建保存 |
| `feature.set-chamfer-width` | 限定 | 必必必 | 指定单边倒角 2→3 mm | — | — |
| `feature.set-cut-end` | 限定 | 必必必 | 单圆贯穿切除改为到指定背面或相对背面偏移，按预期旧值重设偏移 | — | [终止面](design/cut-end.md) |
| `feature.set-depth` | 限定 | 可可可 | 单配置、单实体、受支持轮廓的单向盲凸台或盲切除。须核对轮廓和深度控制 | CLI | [矩形凸台 3→5 mm](verification/projected-follow.md) |
| `feature.set-fillet-radius` | 限定 | 必必必 | 单边或[重开后的任意两条竖边](design/fillet-radius-edit.md#双边选边顺序开发版)圆角可改为 0.1–0.3、1.5、2.5 或 3 mm，可[重开后单次改径](design/fillet-radius-edit.md#重开后单次改径)，创建会话显式保存后可[继续改径](design/fillet-radius-edit.md#同一创建会话连续改径) | — | 三档宿主保存及 SDK 0.2 mm 独立重开核几何 |
| `feature.set-mirror-seed-depth` | 限定 | 必必必 | 镜向种子深度 4 与 6 mm 间切换，逆向仍待补证 | — | SDK 4→6 重开几何 |
| `feature.set-revolve-angle` | 限定 | 必必必 | 指定旋转特征改至 90° | — | — |
| `feature.set-shell-thickness` | 限定 | 必必必 | 本会话受支持抽壳 2→3 mm | — | SDK 编辑保存 |
| `feature.sheet-metal-base-flange` | 限定 | 必必必 | GB 模板 Front 居中 80×40 mm 矩形 | — | — |
| `feature.shell` | 限定 | 必必必 | 40×30×10 mm 盒，顶面开口、向内 2 mm | — | — |
| `feature.simple-hole` | 限定 | 必必必 | 单体指定面，直径 6 mm 贯穿，原生 SketchHole | — | CLI、SDK、stdio 创建，SDK 重开几何 |
| `feature.simple-hole-inspect` | 只读 | 必必禁 | 被动作用域计数为 -1 时拒绝 | — | SDK 计数拒绝 |
| `feature.simple-hole-verify-scope` | 限定 | 必必必 | 显式访问选择核实唯一作用域，更新戳可变化 | — | SDK 核验 |
| `feature.subtract` | 限定 | 必必必 | 独占 x64 宿主，已核双盒固定源文件，需准备票据 | — | SDK 固定样件未保存 |
| `feature.subtract-prepare` | 只读 | 必必必 | 绑定主实体和工具体，生成一次性票据，未切除 | — | SDK 准备 |
| `feature.sweep` | 限定 | 必必可 | 指定截面和路径，非任意曲线 | — | — |
| `feature.sweep-cut` | 限定 | 必必必 | x64 隐藏独占实例，R3 截面、20 mm 直线和 R30 相切四分之一圆弧 | — | SDK 保存重开 |
| `feature.three-hole-plate` | 限定 | 必必必 | 固定 40×30×10 mm 三孔四环拉伸 | — | SDK 保存重开 |
| `feature.three-hole-plate-inspect` | 只读 | 必可禁 | 核对三孔板轮廓和贯穿几何 | — | SDK 重开 |
| `feature.two-hole-plate` | 限定 | 必必必 | 受支持矩形双孔板 | — | — |
| `feature.verify-shell-opening` | 限定 | 必必必 | 访问选择核验原开口并释放，更新戳可变化 | — | SDK 核验 |
| `feature.weldment` | 限定 | 必必必 | 200 mm 路径及指定 AL CHANNEL 型材 | — | — |
| `feature.verify-cut-end` | 限定 | 必必必 | 显式核对原切除及背面引用、偏移和真实孔深，临时选择访问会改变更新戳 | — | 见[终止面](design/cut-end.md) |
| `feature.radial-pattern` | 限定 | 必必必 | 开发版另支持[非圆贯穿与放样组合](verification/radial-pattern.md#非圆组合阵列公开接口)（`--combo`，贯穿切除三至六壁）。按已登记的基准轴或外圆柱面，用贯穿切除种子创建整周等距阵列，开发版可在外圆柱面定轴且启用几何体阵列时显式加入一个简单孔，或对 1–8 个贯穿切除种子显式指定上缘倒角与恒半径圆角各自所属的不同切除，孔口组合最多 64 面 | — | [多种子](verification/radial-pattern.md) |
| `feature.verify-radial-pattern` | 限定 | 必必必 | 开发版另支持[非圆贯穿与放样组合](verification/radial-pattern.md#非圆组合阵列公开接口)（`--combo`，贯穿切除三至六壁）。核验现有末端整周阵列的原生轴、种子和选项，开发版支持只读核验简单孔、孔口倒角、圆角及两类孔口混合阵列，临时选择访问可能推进戳 | — | [保存重开](verification/radial-pattern.md) |
| `feature.lifecycle` | 限定 | 必必必 | 检查依赖后压缩或解除压缩，显式确认后删除不含吸收子项的特征 | — | [特征变更](verification/feature-lifecycle.md) |
| `feature.fillet-edges` | 限定 | 必必必 | 按当前边 ID 创建等半径圆角，按持久引用增删边、改径和切换切线传播，inspect 需要租约 | — | [多边圆角](design/fillet-edges.md) |
| `feature.move-face` | 限定 | 必必必 | 空选区，按当前 `face_id` 偏移平面。盲平移或绕直边旋转另传 `direction_id` | — | [移动面](verification/move-face-130.md) |
| `feature.set-move-face` | 限定 | 必必必 | 核对原引用和旧值后修改驱动量。通常限末端，+Z 外偏长方体可带一个独立 Front 中心矩形草图 | — | [原位编辑](verification/move-face-130.md) |
| `feature.verify-move-face` | 限定 | 必必必 | 访问定义核验原平面、方向、驱动量和几何，使用返回的新戳 | — | [重开核验](verification/move-face-130.md) |
| `feature.guided-loft` | 限定 | 必必必 | 2–8 个平行于 Top 的圆或凸多边形截面与 1–2 条方程引导线。首个凸台或指定目标切除，单实体切除须传 `target_body_index=0` | — | [引导放样](verification/guided-loft.md) |

## part

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `part.create-box` | 限定 | 禁禁禁 | 按支持的尺寸创建长方体零件 | — | — |

## plane

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `plane.inspect` | 只读 | 必必可 | 核验偏置面定义 | — | P7 三入口 |
| `plane.offset` | 限定 | 必必必 | Top 沿 +Y 偏置 30 mm | — | P7 三入口 |
| `plane.reference-create` | 只读 | 必必可 | 生成保存件的平面快照引用 | — | P7 三入口 |
| `plane.reference-resolve` | 只读 | 必必可 | 解析原平面引用并核实支撑 | — | P7 三入口 |
| `plane.list` | 只读 | 必必可 | 当前零件的标准面、用户基准面、坐标变换及会话 ID | — | [基准面](verification/datum-planes.md) |
| `plane.create` | 限定 | 必必必 | 沿基准面法向按有符号距离创建偏置面，或在两个平行面之间创建中面 | — | [基准面](verification/datum-planes.md) |
| `plane.set-offset` | 限定 | 必必必 | 核对基准面引用和原有符号距离后修改无下游依赖的偏置面，变号翻转 | — | [基准面](verification/datum-planes.md) |

## sketch

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `sketch.circle` | 限定 | 可可可 | Front、Top 或 Right 面圆 | CLI、协议 | — |
| `sketch.circle-on-face` | 限定 | 必必必 | 在未保存零件的实心或环形圆端面上建立同心圆 | — | [双端沉孔](verification/mixed-contours.md#双端沉孔) |
| `sketch.circle-on-plane` | 限定 | 必必必 | 指定偏置面原点 R5 圆 | — | P7 三入口 |
| `sketch.contour` | 限定 | 必必必 | 默认 Front 水平长圆，mixed 三标准面直线、圆心弧与三点弧，可加 1 至 16 个圆孔 | — | 宿主保存重开及前视四孔拉伸、盲切 |
| `sketch.dimension-circle-position` | 限定 | 必必可 | 在已标直径的圆上定位圆心 | — | — |
| `sketch.dimension-diameter` | 限定 | 可可可 | 为指定圆添加直径驱动尺寸 | 协议 | — |
| `sketch.dimension-rectangle` | 限定 | 可可可 | 为指定矩形添加驱动尺寸 | 协议 | — |
| `sketch.fix-center` | 限定 | 可可可 | 固定指定矩形的中心点 | 协议 | — |
| `sketch.inspect` | 只读 | 可可禁 | 草图几何与约束，可选开口或构造段引用、闭环元素引用、整圆关系或材料区清单 | CLI、协议 | [单段引用](verification/sketch-segment-edit.md) |
| `sketch.line-constraints` | 限定 | 必必必 | 生成受支持的水平和垂直约束 | — | — |
| `sketch.line-constraints-inspect` | 只读 | 必可禁 | 核查直线约束 | — | — |
| `sketch.line-length` | 限定 | 必必必 | 指定两线草图添加 11 mm 水平驱动尺寸 | — | — |
| `sketch.line-length-inspect` | 只读 | 必可禁 | 核查长度约束和驱动值 | — | — |
| `sketch.dimension-pitch` | 限定 | 必必必 | 为等径四孔添加原点定位尺寸、行列约束及孔距驱动 | — | 宿主创建、单轴改距与独立重开 |
| `sketch.set-grid` | 限定 | 必必必 | 修改定位四孔的孔径和孔距，每轴改距后恢复组中心 | — | 宿主联动修改与独立只读重开 |
| `sketch.set-pitch` | 限定 | 必必必 | 修改原点定位四孔草图的已有横纵孔距驱动 | — | 宿主两轴改距与独立只读重开 |
| `sketch.link-diameter` | 限定 | 必必必 | 为整张草图或指定材料区的全部圆建立等径和直径驱动，或修改原驱动 | — | [SDK 与 CLI、MCP 跨客户端改径和重开](verification/mixed-contours.md#只联动一个外环内的圆孔) |
| `sketch.loops` | 限定 | 必必必 | 标准面、实体平面或基准面，1 至 16 个分离外环，每环可带内圆。求解后核对各轮廓成员 | — | [SDK 保存重开，CLI 与 MCP 标准流创建](verification/disjoint-loops.md) |
| `sketch.list` | 只读 | 可可禁 | 枚举草图 | CLI、协议 | — |
| `sketch.perpendicular-lines` | 限定 | 必必必 | 原生 AMD64 Windows 两线垂直约束 | — | SDK 保存重开 |
| `sketch.perpendicular-lines-inspect` | 只读 | 必可禁 | 以端点、草图与持久引用核验垂直关系 | — | SDK 重开 |
| `sketch.plane-inspect` | 只读 | 必必可 | 检查草图支撑面 | — | P7 三入口 |
| `sketch.polygon` | 限定 | 可可可 | 标准面上的合法多边形 | CLI | — |
| `sketch.rectangle` | 限定 | 可可可 | 标准面矩形 | CLI、协议 | — |
| `sketch.constrain` | 限定 | 必必必 | 对当前草图元素增删或核验重合、相切、对称、穿透。水平和垂直驱动距离仅可添加或核验 | — | [关系及驱动](verification/constraints-130.md) |
| `sketch.edit-segment` | 限定 | 必必必 | 逐次增加直线、圆弧或整圆，删除可独立移除的段或切换构造状态 | — | [单段编辑](verification/sketch-segment-edit.md) |

## workspace

| 操作 | 范围 | 上下文 | 条件与边界 | #1077 | 专项 |
| --- | --- | --- | --- | --- | --- |
| `workspace.download-begin` | 通用 | 禁禁禁 | 初始化受限工作区下载 | — | — |
| `workspace.download-chunk` | 通用 | 禁禁禁 | 按偏移读取分块 | — | — |
| `workspace.download-end` | 通用 | 禁禁禁 | 结束下载会话 | — | — |
| `workspace.upload-abort` | 通用 | 禁禁禁 | 中止上传 | — | — |
| `workspace.upload-begin` | 通用 | 禁禁禁 | 初始化上传，核对目标路径 | — | — |
| `workspace.upload-chunk` | 通用 | 禁禁禁 | 写入上传分块 | — | — |
| `workspace.upload-commit` | 通用 | 禁禁禁 | 核对摘要后提交文件 | — | — |
| `workspace.upload-status` | 只读 | 禁禁禁 | 查询上传进度 | — | — |
