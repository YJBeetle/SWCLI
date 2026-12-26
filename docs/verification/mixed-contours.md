# 标准平面混合轮廓

开发版沿用 `sketch.contour`。省略 profile 仍只接受原水平长圆。显式选择 mixed 后可在 front、top 或 right 平面按顺序提交 2 至 64 段，至少各有一条直线和一条圆弧。起点和后续端点均为草图局部毫米坐标，arc 还需圆心和方向 cw 或 ccw。arc3 使用经过点 through_mm，由当前起点、经过点和终点计算圆心及旋向，按经过点选择优弧或劣弧。拒绝重合、共线和数值不稳定的三点。最后一个端点必须精确回到起点，不自动补线。外轮廓仅允许一条闭环。

例如在已有可写零件上创建带半圆缺口的 20 × 20 mm 轮廓。DOC、LEASE、STAMP 应来自同一会话和文档。

```sh
swcli --session modeler sketch contour --plane front --profile mixed \
  --start-mm '{"x":0,"y":0}' \
  --segments '[
    {"kind":"line","end_mm":{"x":20,"y":0}},
    {"kind":"line","end_mm":{"x":20,"y":20}},
    {"kind":"line","end_mm":{"x":15,"y":20}},
    {"kind":"arc","end_mm":{"x":5,"y":20},"center_mm":{"x":10,"y":20},"direction":"cw"},
    {"kind":"line","end_mm":{"x":0,"y":20}},
    {"kind":"line","end_mm":{"x":0,"y":0}}
  ]' --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

SDK 使用 client.sketch.contour 的 profile="mixed" 参数，MCP execute 的 parameters 使用同名字段。请求会校验端点、半径、退化、自交和相切歧义，按完整圆包络保守限制在 ±1000000 mm。返回有符号面积、周长、草图 ID 和按请求顺序匹配的原生几何。检查 geometry_verification.native_closed 和新文档戳。失败后先读取当前模型，避免重复写入。

要在上例的同一张草图中加孔，可在命令中加入以下参数。SDK 和 MCP 传入同结构的 holes 数组。

```sh
--holes '[{"center_mm":{"x":4,"y":4},"radius_mm":1.5},
          {"center_mm":{"x":4,"y":12},"radius_mm":1.5},
          {"center_mm":{"x":16,"y":4},"radius_mm":1.5},
          {"center_mm":{"x":16,"y":12},"radius_mm":1.5}]'
```

仅 mixed 接受 1 至 16 个完整圆，圆心为草图局部坐标，半径以毫米计。无孔时省略该参数。整圆须严格位于外轮廓内，拒绝相切、交叠和嵌套。signed_area_mm2 扣除圆孔面积并保留外环方向，perimeter_mm 包含全部内环周长。geometry_verification.holes 按请求顺序返回实测圆心和半径。再将返回的 sketch_id 和新更新戳用于 feature.extrude，即可一次生成带孔实体。

不创建驱动尺寸，不保证完全定义。暂不支持非圆内环或混合轮廓批量拉伸估算。长圆专用深度编辑仍有独立限制。

## 原生证据

SOLIDWORKS 2025 SP5 上复用双配置合成件副本。mixedwrite01 通过宿主操作入口在同一零件上分别创建上述六段内凹轮廓与一条直线加逆时针半圆的 D 形轮廓。两者均由原生直线及圆弧构成，闭合检查通过。另行显式保存，错误和警告均为 0。

mixedread01 在新进程中只读打开同字节副本。按名称定位两个草图，重新读取端点、圆心、旋向、半径、长度和闭合状态。更新戳保持 265，文件摘要未变，两次 CAD 与任务均正常退出 0。归档回放入口为 scripts/ci/check_mixed_contours.py。CLI、SDK、MCP 另有便携接线测试，未分别执行原生端到端写入。

## 三点圆弧与下游特征

以下示例在右视平面创建半径 3 mm 的 D 形草图。经过点为弧上的点，无须再传方向或圆心。宿主使用解析后的原生 CreateArc，回读核验端点、圆心、半径、弧长和旋向。

```sh
swcli --session modeler sketch contour --profile mixed --plane right \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" \
  --start-mm '{"x":7,"y":6}' --segments '[
    {"kind":"line","end_mm":{"x":13,"y":6}},
    {"kind":"arc3","through_mm":{"x":10,"y":9},"end_mm":{"x":7,"y":6}}
  ]' --json
```

mixedsolid01 复用上述已保存的双草图零件副本。在上视、右视和前视各创建一张三点圆弧草图。原内凹轮廓单独拉伸 10 mm，新增实体体积 3607.300918 mm³。原 D 形位于凸台外，故使用新前视 D 形盲切 4 mm，剩余体积 3550.752251 mm³。原有六面实体始终为 180 mm³。使用独立的 feature.extrude 和 feature.cut-extrude 请求，每步取最新更新戳，保存错误与警告均为 0。

mixedreopen01 在独立进程只读打开同字节副本，核对五张草图的轮廓、三个新增草图的坐标变换、双实体面数及体积。更新戳保持 269，修改标志为 false。两次 CAD 和任务均正常退出 0。上视、右视只验证草图，未验证对应平面的实体操作。本次未扩展批量拉伸估算。

## 同图四孔拉伸

multiloop01 在合成件副本的 Front 平面将上例沿 X、Y 各平移 30 mm，缺口使用三点弧。一次创建六段外环与四个半径 1.5 mm 的圆，随后一次拉伸 10 mm，保留原实体。新实体 12 面，体积 3324.557579 mm³。逐孔验证轴线、半径和圆柱面面积 30π mm²，保存错误和警告均为 0。

multiread01 以独立 SOLIDWORKS 进程只读重开同字节副本，复核五个闭环、两个实体及四个孔，更新戳保持 267，文件摘要不变。两个进程和任务均正常退出 0。该次宿主验证仅覆盖 Front 四孔样例，其他孔数与平面组合未逐一实测。

## 只读元素引用

先用同一会话的 `sketch list` 或创建回执取得草图 ID。普通检查不额外枚举闭环。显式请求引用时，读取 1 至 256 个非构造直线、圆弧或整圆，要求它们完整分属闭合轮廓，目标草图不在编辑中。

```sh
swcli --session modeler sketch inspect "$SKETCH" --document "$DOC" --references --json
swcli --session modeler sketch inspect "$SKETCH" --document "$DOC" --element-id "$ELEMENT" --json
```

首条命令返回的每个 segments 项都有 references。取其中的 segment、contour 或适用的 start、end、center 作为 ELEMENT。端点按所在段与角色区分，相邻段即使共点也不共用端点 ID。整圆只有圆心，没有起止点。相同 contour 表示同一闭环。SDK 使用 client.sketch.inspect 的 references=True 或 element_id 参数，MCP execute 使用同名字段。

第二条命令重新检查完整草图，成功时返回 matched_element_id 和全部段，可按 ID 找出所属段或整个闭环。引用绑定会话、文档、草图、更新戳、局部段标识、几何、变换与闭环成员。遇到 SketchElementStale 应重新读取。该 ID 仅用于只读定位，不能授权编辑，也不提供跨重开持久身份。

在 SOLIDWORKS 2025 SP5 上，refread01 从只读四孔副本取得 10 个段和 5 个闭环，复查圆心、段、起点与轮廓成功，向另一草图提交该圆心 ID 被拒绝，戳保持 267。refregen01 在另一可写副本强制重建，戳 267 → 288，全部 ID 更新，旧圆心 ID 被拒绝。该副本已修改但未保存。两轮源文件与副本摘要不变，CAD 和任务退出 0。实测覆盖宿主操作，CLI、SDK 和 MCP 另做便携接线测试。

## 整圆等径与直径尺寸

```sh
swcli --session modeler sketch inspect "$SKETCH" --document "$DOC" --circle-relations --json
```

SDK 使用 `client.sketch.inspect(sketch_id=sketch_id, document_id=doc, circle_relations=True)`，MCP execute 的 parameters 使用同名布尔字段。该选项同时启用只读元素引用。普通 inspect 不增加关系查询。

成功时将 circle_relations 中的引用与 segments 各项的 references.segment 对应。

- equal_radius 的 first 和 second 指向存在原生等径关系的两个整圆。几何半径相同且没有任何约束时返回空数组。
- diameter 的 segment 指向尺寸标注所属的圆。diameter_mm 为当前配置下的直径，driven_state 为 2 表示驱动，1 表示从动。configuration、native_name 和 read_only 分别记录配置名、原生尺寸名和尺寸自身的只读标志。驱动状态本身不能授予写权限。

当前仅接受满足上节引用条件且含整圆的草图，最多 256 条关系。要求全部关系都是未压缩的整圆等径或直径尺寸。出现悬空、过定义、外部或其他关系时拒绝此次查询，避免将不完整结果当作无约束。可去掉该选项读取普通草图几何。

### 实测范围

在 SOLIDWORKS 2025 SP5 的合成四孔副本中，私有原生试验 equalholes01 添加三条等径关系及一项直径驱动，临时关闭尺寸输入提示并立即恢复核对。只将该驱动从 3 改为 4 mm，重建后四孔半径均为 2 mm，孔心不动，板体积为 3104.646094 mm³，原有另一实体仍为 180 mm³。原圆心引用失效。保存错误和警告均为 0。独立进程 equalread01 只读重开，确认关系、驱动尺寸、孔位、柱面面积和体积，更新戳保持 271。

eqinspect01 通过开发版 sketch.inspect 宿主入口分别只读检查两份副本。原四孔件返回空数组，联动件返回三对等径关系和一个 4 mm 驱动尺寸。两份文件摘要和更新戳保持不变。三个进程与任务均退出 0。回放入口为 scripts/ci/check_circle_relations.py。CLI、SDK、MCP 已做便携接线检查。上述早期试验只验证了公开读取，后续写入范围见下节。

## 整组圆联动改径

开发版 `sketch.link-diameter` 操作当前可写零件中已注册的二维闭环草图，限原生 Windows SOLIDWORKS 2025 SP5。先用 `sketch inspect --circle-relations` 读取整张草图，把全部 2 至 16 个整圆的 `references.segment` 组成 JSON 数组，驱动圆放首位。需要同一会话的文档、草图、租约和当前更新戳，进入前退出草图编辑并清空选择。元素 ID 用于定位，写入前还会核实原生对象及几何。

```sh
swcli sketch link-diameter "$sketch" --mode create --segment-ids "$ids" \
  --from-mm 3 --diameter-mm 4 --document "$doc" --lease "$lease" --if-update-stamp "$stamp" --json
# 重新 inspect，取最新戳和全部新 ID，原直径关系的 segment 放在首位
swcli sketch link-diameter "$sketch" --mode set --segment-ids "$new_ids" \
  --from-mm 4 --diameter-mm 3.5 --document "$doc" --lease "$lease" --if-update-stamp "$new_stamp" --json
```

SDK 使用 `client.sketch.link_diameter`，MCP 通过 `execute` 调用同名操作 `sketch.link-diameter`。两种模式均检查全部旧直径和改径净距。外轮廓圆弧按完整支撑圆保守检查，可能拒绝实际不碰到有限弧段的情况。

- `create` 要求无关系、无尺寸的草图。在 daemon 自建的隐藏实例中，依次为首圆和其他圆建立等径关系，再添加一项直径驱动。只在添加尺寸时临时关闭尺寸输入提示，随后恢复并读回。恢复失败会停止该工作进程接收新请求。
- `set` 要求保留唯一可写驱动，每个其他圆与首圆有直接等径关系，无其他关系。只改原驱动。重建后核对当前配置的尺寸、各孔直径、孔心及其余轮廓，不保证其他配置隔离。
- 成功后需显式保存。失败时检查 `attempted`、`may_have_changed`、`added_pairs`、`setter_attempted` 和 `cleanup_errors`。部分关系可能已写入，不能按计数为零推断未写入。没有自动回滚或重试。

### 只联动一个外环内的圆孔

在支持 `profile_id` 的开发版中，先对单配置零件执行 `sketch inspect --material-profiles --circle-relations`。按[材料区](profile-extrusion.md)的 `hole_contour_ids` 找到所有内圆，逐项匹配 `references.contour` 后读取 `references.segment`。给上面的命令同时传入 `--profile-id "$profile"` 与该区的全部 2 至 16 个段 ID。SDK 和 MCP 参数名是 `profile_id`。省略时仍要求整张草图的所有圆。

其他区域可有独立的无尺寸圆，整张草图仍限一组等径关系和一项直径驱动。进入编辑前复核每个闭环和孔归属、当前直径及目标边界净距。重建后按原生段标识重新分组，逐项核对所有孔心、非目标半径及外环几何。成功回执的 `profile_id` 对应写入前的选择，`verified_profile_count` 为重建后核对的区域数，`other_circle_count` 为其他区域的圆孔总数。后续改径或拉伸前要用 `final_update_stamp` 重新查询。过期的区域引用会在编辑前返回 `ProfileReferenceStale`。

在 SOLIDWORKS 2025 SP5 上用两份新件验证 `1bc9dca4`。一个草图有矩形和三角形两个外环。矩形内两孔由 Ø3 mm 联动至 Ø4 mm，再用同一驱动改为 Ø5 mm。三角形内的 Ø4.5 mm 孔一直不变。选错区、跨区选孔、增大到越界和沿用旧区域 ID 四项均在写前拒绝。

| 实测入口 | 建立联动 | 修改驱动 | 拉伸、保存与独立只读重开 |
| --- | --- | --- | --- |
| [SDK](../../scripts/ci/verify_profile_diameters.py) | SDK | SDK | SDK |
| [跨客户端](../../scripts/ci/verify_profile_diameter_transports.py) | CLI 子进程 | MCP 标准流 | SDK |

两件都只拉伸矩形区 6 mm，实测单实体、8 面、两孔，体积 1780.380551 mm³，表面积 1237.955743 mm²。重开后重新发现区域和孔，核对尺寸驱动、等径关系、全部孔心和几何。两件分别与保存件字节一致，CAD、工作进程和任务均正常退出。

保留两项首错。首版已完成改径，拉伸后因宿主自动选中本次凸台而拒绝清理，未保存。[选择检查已修正](profile-extrusion.md#写入和失败)。后续 SDK 保存成功，首次重开时脚本仍按另存前的临时零件名匹配驱动，导致检查失败。这两次均由监督进程强制退出自有实例。脚本现核对另存前后各自的文档名，尺寸及草图名须保持不变。使用同一保存件的新副本完成独立重开，未重做写入。

### 自动选中与改选保护

创建等径关系后，SOLIDWORKS 可能自动选中刚配对的两个圆。读取关系后，再枚举的圆段对象有时与原对象直接比较得到 0。开发版在首次添加关系前为各目标圆取得原生持久引用并记录圆心。清理每一对选择前，分别按所有标记和标记 0 读取选择，核对数量、类型、原草图、局部标识和圆心，再将选中圆与原圆的引用各自解析为原生对象，双向核对身份。标注直径前，在设置输入提示后再核对一次驱动圆。

使用独占的空闲实例。身份检查与原生写入是连续调用，期间仍应避免手动切换选择。如果已有部分等径关系写入，先读回现状，切勿直接重发创建请求。

在 `b4d04712` 的早期检查中，一对等径关系已写入，自动选择被误作外来选择。操作在标注前停止，未保存，监督程序强制退出自有实例。独立四孔对照确认直接比较可能失效，重新解析后的对象和原圆心均能双向匹配。

在 `bdbcc94b` 再次用 CLI 建立联动、MCP 改径、SDK 拉伸及另存。独立只读重开后，两个目标孔均为 Ø5 mm，相邻区仍为 Ø4.5 mm。只拉伸目标区，结果为单实体、8 面、体积 1780.380551 mm³。写入和重开两轮均正常退出。替换选择、增加选择、换入同标识但不同引用的圆以及提示恢复分别通过离线测试。

### 整张草图的四孔实测

同一提交 `bdbcc94b` 还复测了[混合轮廓计划](../design/batch-mixed.md)中的整组四孔。三对等径关系、孔径和孔距变更后，保存与独立只读重开的零件摘要一致，体积均为 3939.557188 mm³。两轮均正常退出。

实机记录 linkdrive01 在宿主操作入口拒绝 9 mm 相交请求，随后建立三对等径并从 3 改到 4 mm。使用新戳配旧 ID 的请求在写前被拒，换新 ID 后同一驱动改至 3.5 mm。孔心不动，提示恢复，显式保存无错误或警告。linkread01 独立进程只读重开，验证三个等径关系、一个驱动、四个半径 1.75 mm 的贯穿柱面及板体积 3222.455818 mm³，另一实体仍为 180 mm³。文件摘要不变，更新戳保持 275，两次 CAD 和任务均自然退出 0。回放脚本为 `scripts/ci/check_linked_diameter.py`。CLI、SDK、MCP 仅做便携接线测试，尚未逐路实机验证。

## 四孔孔距试验

本次复用上一节的 3.5 mm 四孔板，使用隔离副本和私有原生调用。左下孔用两个到零件原点的驱动尺寸定位，不添加固定约束。每行两圆心添加点间水平关系，每列两圆心添加点间垂直关系。下行水平尺寸和左列垂直尺寸分别控制孔距。

| 步骤 | 左下 | 左上 | 右下 | 右上 |
|---|---|---|---|---|
| 初始 | (34, 34) | (34, 42) | (46, 34) | (46, 42) |
| 横向 12 → 10 mm | (34, 34) | (34, 42) | (44, 34) | (44, 42) |
| 纵向 8 → 7 mm | (34, 34) | (34, 41) | (44, 34) | (44, 41) |

坐标为草图局部毫米。首轮 pitch01 按零外部关系检查时发现两条，保存前停止，任务退出 1，CAD 自然退出 0，原件和副本摘要未变。新副本 pitch02 核对外部关系恰为本次添加的两个原点定位尺寸，保存返回无错误、无警告。两轮均已恢复并核对尺寸输入提示。

pitchread01 独立进程只读重开，按原生点类型、所属草图、局部 ID 和坐标核对四条行列关系及四项线性尺寸的端点。两个定位尺寸都连接原点与左下孔，两项孔距只连接草图内的点。五个驱动尺寸、三条等径关系、四个贯穿柱面和两实体体积保持一致。读前读后更新戳均为 279，文档未修改，文件摘要不变。pitch02 和 pitchread01 的 CAD 与任务均自然退出 0。

用 `scripts/ci/check_hole_pitch.py` 回放三份记录。内部 `hole_pitch.pitch_frames` 预测先横后纵的孔位，检查各段直线路径到边界的最小净距。圆弧按完整支撑圆保守判断。原生只采集每次尺寸写入后的孔位，未连续采样求解器轨迹。这项检查依赖已核实的完整轮廓，不能赋予写权限。现有 `--circle-relations` 仍拒绝带定位关系的草图。这次私有试验仅验证左下孔定位。后续公开编辑范围见下节。

## 修改已有四孔孔距

开发版 `sketch.set-pitch` 修改上节所示的已有驱动。限原生 Windows SOLIDWORKS 2025 SP5 中当前可写零件的二维闭环草图。操作保留左下孔的位置、四孔直径和其余轮廓。它不创建尺寸，也不要求关闭尺寸输入提示。

1. 在同一会话中注册草图，退出编辑并清空选择。使用下方第一条命令获取 `segments`。按草图局部坐标识别左下整圆，用其 `references.center` 作 `ANCHOR`。不要传段 ID 或添加 `--circle-relations`。
2. 确认左下孔位于正象限，X、Y 定位尺寸均连接零件原点。直径驱动属于左下孔，其余三孔各自直接与它等径。两行分别水平、两列分别垂直，横距标在下行，纵距标在左列。全部五个尺寸必须可驱动，无方程或设计表控制，不能有其他关系。
3. 传当前文档 ID、租约、更新戳及两项预期旧值。只改一轴时另一轴填原值。两轴都不变会被拒绝。

```sh
swcli --session modeler sketch inspect "$SKETCH" --document "$DOC" --references --json
swcli --session modeler sketch set-pitch "$SKETCH" --anchor-id "$ANCHOR" \
  --from-x-mm 10 --from-y-mm 7 --pitch-x-mm 11 --pitch-y-mm 8 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

SDK 调用 `client.sketch.set_pitch`，MCP 通过 `execute` 调用 `sketch.set-pitch`，参数为 `sketch_id`、`anchor_id`、`from_x_mm`、`from_y_mm`、`pitch_x_mm`、`pitch_y_mm`。上下文另传 `document_id`、`lease_id`、`expected_update_stamp`。

先检查整条路径和全部驱动，再按 X、Y 顺序只写变化的轴。每次写后重建、重新读取关系和驱动，确认孔位后才继续。回执的 `attempted_axes` 记录已尝试写入的轴，`completed_axes` 仅记录已通过重建后检查的轴。若 `may_have_changed` 为真，即使完成列表为空也应重新检查文档。无自动回滚、重试或保存。核验限当前配置，不承诺其他配置隔离。成功时 `centers_mm` 依次为左下、左上、右下、右上，新操作前重新获取引用。

setpitch01 在宿主操作入口先拒绝穿越板边的 21 mm 横距和错误定位孔，均未尝试写入，更新戳保持 279。随后从 10 × 7 改为 11 × 8 mm，左下孔保持 (34, 34) mm，右上孔移到 (45, 42) mm。显式保存无错误或警告。setread01 在独立 CAD 只读重开，确认原点定位、孔距端点、五项驱动及四个直径 3.5 mm 贯穿孔，文件摘要不变，更新戳保持 285。两次 CAD 与任务均自然退出 0。回放入口为 `scripts/ci/check_set_pitch.py`。三种客户端仅验证便携接线，第二项变为只读的失败路径使用模拟测试。

## 建立四孔定位和孔距尺寸

开发版 `sketch.dimension-pitch` 为正象限内已有的轴对齐矩形四孔添加尺寸。两个输入值是**当前孔距**，必须与孔心实测值一致。创建时保留原孔位和直径，改距另用 `sketch.set-pitch`。

适用范围为原生 Windows SOLIDWORKS 2025 SP5、daemon 自建隐藏实例内的活动可写零件。先退出编辑、清空选择。草图必须是已注册的二维闭环轮廓，有四个整圆，左下圆有唯一可写直径驱动，另外三个圆分别与它直接等径，无其余尺寸或关系。可以先用 `sketch.link-diameter --mode create` 建立等径，再重新读取引用。

```sh
swcli --session modeler sketch inspect "$SKETCH" --document "$DOC" --references --json
# 从本次返回的 segments 中取左下整圆的 references.center，并更新 STAMP
swcli --session modeler sketch dimension-pitch "$SKETCH" --anchor-id "$ANCHOR" \
  --pitch-x-mm 12 --pitch-y-mm 8 --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

SDK 使用 `client.sketch.dimension_pitch`，MCP 使用 `execute` 与操作名 `sketch.dimension-pitch`。参数为 `sketch_id`、`anchor_id`、`pitch_x_mm`、`pitch_y_mm`，上下文为 `document_id`、`lease_id`、`expected_update_stamp`。

操作添加两行水平、两列垂直的圆心关系，再从零件原点定位左下孔，标注下行横距和左列纵距。仅添加尺寸期间临时关闭尺寸提示，结束时恢复并核对。成功后读回五个驱动尺寸和十二条关系，核实外部关系仅为两项原点定位尺寸。再次编辑须用 `--references` 取得新圆心 ID。此时普通 `--circle-relations` 和 `link-diameter` 不接受带定位关系的草图。

失败时 `added_alignments` 和 `added_dimensions` 记录返回了原生对象的数量。即使数量为零，若 `may_have_changed` 为真也需重新检查模型。使用 `cleanup_errors` 检查尺寸提示、选择及草图编辑恢复情况。不会自动回滚、重试或保存。

grid01 使用无约束四孔板副本，先从直径 3 改为 3.5 mm 并联动，再按现有 12 × 8 mm 建立四项尺寸，孔心不变。重新读取引用后只将横距改成 11 mm，纵距仍为 8 mm。缺少等径驱动、定位孔错误及重复创建都在写入前拒绝。尺寸提示恢复，显式保存无错误或警告。gridread01 独立只读重开，确认定位及孔距端点、等径关系、尺寸和四个贯穿柱面。文件摘要及更新戳 278 不变。两次 CAD 和任务均自然退出 0。实机使用宿主操作入口，三种客户端做便携接线测试。可用 `scripts/ci/check_dimension_pitch.py` 回放。

## 分步恢复中心及定位后改径

私有原生试验 sympitch01 使用 grid01 保存件的新副本，按关系归属定位五个已有驱动。每次仅修改一个尺寸，重建后重新检查驱动、圆心和轮廓。表中采用草图局部坐标，单位为 mm。

| 修改项 | 左下孔 | 右上孔 | 四孔中心 | 直径 |
| --- | --- | --- | --- | --- |
| 初始 | (34, 34) | (45, 42) | (39.5, 38) | 3.5 |
| 横距 11 → 9 | (34, 34) | (43, 42) | (38.5, 38) | 3.5 |
| X 定位 34 → 35 | (35, 34) | (44, 42) | (39.5, 38) | 3.5 |
| 纵距 8 → 6 | (35, 34) | (44, 40) | (39.5, 37) | 3.5 |
| Y 定位 34 → 35 | (35, 35) | (44, 41) | (39.5, 38) | 3.5 |
| 直径 3.5 → 4 | (35, 35) | (44, 41) | (39.5, 38) | 4 |

首尾比较，每个孔在两轴均向中心移动 1 mm。每次缩小孔距后中心也暂时偏移了 1 mm，随后通过原点定位尺寸恢复。没有添加原生对称关系。若中间任一步失败，中心可能停在偏移位置。公开接口要先覆盖中间净距和部分写入。

显式保存无错误或警告。symread01 在新 CAD 中对同字节副本只读重开，五个驱动名称及值、原点与圆心连接、等径关系、四个贯穿柱面及板体积 3104.646094 mm³ 通过检查，文件摘要不变，更新戳保持 293。两次 CAD 和任务均自然退出 0。回放入口为 `scripts/ci/check_recentered_pitch.py`。本次没有扩展公开命令。

## 四孔联动修改并恢复中心

开发版 `sketch.set-grid` 复用上述定位四孔的五个驱动尺寸。用当前更新戳下 `sketch inspect --references` 返回的左下孔圆心作为锚点。输入当前横距、纵距和直径，再指定目标值，单位均为 mm。只改直径或单轴时，其余目标填原值。

```sh
swcli --session modeler sketch set-grid "$SKETCH" --anchor-id "$ANCHOR" \
  --from-x-mm 11 --from-y-mm 8 --from-diameter-mm 3.5 \
  --pitch-x-mm 9 --pitch-y-mm 6 --diameter-mm 4 \
  --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

SDK 使用 `client.sketch.set_grid`，MCP 使用 `execute` 调用 `sketch.set-grid`。原 `set-pitch` 保持左下孔不动。新操作先检查每一步孔间距、正象限和外轮廓净距，圆弧按所在整圆保守处理。缩径在移动前，扩径在移动后。每改一轴孔距就调整对应定位尺寸，组中心会暂时偏移，没有新增对称约束。每步仅修改当前配置，重建后复核轮廓、孔位、孔径、引用和驱动。

检查 `attempted_steps` 和 `completed_steps` 确认最后尝试和验证完成的步骤。若 `may_have_changed=true` 且操作失败，中心可能仍偏移，先重新读取文档、草图和尺寸。操作不自动回滚或保存。重建后重新获取圆心和更新戳。

Windows 宿主实测上例，中心保持在 (39.5, 38) mm。中间越界、旧直径不符、孔相切及重用旧圆心均在写前拒绝。仅改直径至 3.5 再恢复 4 mm，显式保存后独立只读重开，五个驱动、圆心关系、贯穿柱面及体积通过，更新戳保持 299。回放入口为 `scripts/ci/check_set_grid.py`。原生验证经宿主操作分派，CLI、SDK、MCP 的参数传递另有便携测试。

## 按实体读取面参数

开发版 `entity.surfaces` 可用来独立检查改孔后的结果。一次读取零件当前配置下的所有原生实体面，包括隐藏实体。支持 1 至 4 个实体，总计最多 64 个面，拒绝曲面体和活动草图。无需切换配置、激活文档、生成持久引用或遍历边。图形体和网格三角片不在统计范围内。

```sh
swcli --session modeler entity surfaces --document "$DOC" --if-update-stamp "$STAMP" --json
```

SDK 使用 `client.entity.surfaces(document_id=doc, expected_update_stamp=stamp).require_result()`。MCP 通过 `execute` 调用 `entity.surfaces`，业务参数为空对象，文档 ID 和更新戳作为上下文传入。

- `bodies[].faces[]` 按实体分组。序号只在本次读取中有效，不能用于编辑。需要单实体编辑句柄时使用 `entity.list`。
- `area_mm2` 是实际面的近似面积。解析参数描述未裁剪的支撑曲面，坐标系为零件模型，坐标和半径单位为 mm。平面返回面上一点、曲面法向和实体外法向。圆柱返回轴上一点、轴方向和半径，轴上点不一定在端面上。圆锥返回轴上参考点、轴方向、参考半径和半角（弧度），参考点未必是锥顶。其他面保留面积并标为 `unclassified`。
- 宿主核对两次枚举的实体、面归属和唯一对应关系，同时检查配置、更新戳、修改标志及前台对象。任一检查失败都不返回部分面集。

在独立 Windows 宿主上只读打开上节保存件的副本。P0B 配置共 18 个面，另一实体为 6 个平面，板件为 7 个平面和 5 个圆柱面。按轴向、半径、位置和面积核对，四个孔壁半径 2 mm，轴线与 XY 平面的交点为 (35,35)、(35,41)、(44,35)、(44,41) mm，孔距 9 × 6 mm。另一个半径 5 mm 的圆柱面属于外轮廓。不能仅按圆柱面数量推断孔数。

更新戳保持 299，未修改，源和副本摘要不变，CAD 与任务退出 0。原生验证经宿主操作分派，CLI、SDK 和 MCP 的请求另做便携测试。用 `scripts/ci/check_part_surfaces.py` 回放归档。

## 批量查询裁剪面的最近点

开发版 `entity.closest-points` 在同一零件配置下复用上节的实体面清单。每批 1 至 32 个 XYZ 点，按输入顺序返回，重复点保留。坐标系为零件模型，单位 mm，每个坐标绝对值不超过 1,000,000。跨批采样建议显式指定同一文档和更新戳。

```sh
swcli --session modeler entity closest-points --document "$DOC" --if-update-stamp "$STAMP" \
  --points-mm '[[36,35,5],[36,35,11],[52,28,12]]' --json
```

```python
result = client.entity.closest_points(
    document_id=doc, expected_update_stamp=stamp,
    points_mm=[[36., 35., 5.], [36., 35., 11.], [52., 28., 12.]],
).require_result()
for sample in result["samples"]:
    face = result["bodies"][sample["body_index"]]["faces"][sample["face_index"]]
    print(sample["point_mm"], sample["distance_mm"], sample["tied_faces"], face["surface_kind"])
```

MCP 使用 `execute`，操作名为 `entity.closest-points`，业务参数为 `{"points_mm":[[36,35,5]]}`。所有入口共享如下语义。

- 每个面只绑定一次 IFace2，针对每个输入点调用每个面的 GetClosestPointOn。候选读取失败时整批失败，不返回部分测量。一次请求内的原生最近点调用次数为采样点数乘以面数。
- `distance_mm` 为输入点与最近点的无符号欧氏距离，不推断内外、穿透深度或侧隙。`uv_native` 保留所选面的原生参数，不能统一按 mm 解释。
- 两个索引均从 0 开始，只在本次回执内有效。返回距离最小的一个候选，精确等距时取当前枚举顺序靠前者。`tied_faces` 包含与最小距离之差不超过 0.0000001 mm 的所有候选面，包含所选面。它不统计同一面上的多个解，也不保证重开后仍选到同一面。

### 并列最近面

CLI 添加 `--tie-details`，SDK 传 `tie_details=True`，MCP 在 `execute` 参数中传 `"tie_details": true`。默认仅返回数量。开启后，每个点的 `ties` 包含全部并列面，按距离、实体索引、面索引升序排列。每项独立返回 `point_mm`、`distance_mm`、`uv_native`、`body_index`、`face_index`。首项与原有主结果一致。可选法向和投影仍只对应首项。限制 `face_ids` 时只在这些面中比较，可通过回执的 `candidates` 还原对应的短期 ID。

下面将[干涉面取样点](assembly-motion.md#干涉面的面积与坐标)送回固定侧零件。先确认零件配置和更新戳仍与扫描时一致。空数组无需查询，超过 32 点时分批读取。

```python
points = [f["part_point_mm"] for f in sample["interference"]["fixed_faces"]]
for start in range(0, len(points), 32):
    result = client.entity.closest_points(
        document_id=fixed_id, expected_update_stamp=fixed_stamp,
        points_mm=points[start:start+32], tie_details=True,
    ).require_result()
    for row in result["samples"]:
        print(row["input_mm"], row["distance_mm"], row["ties"])
```

Windows SDK 在两个只读长方体上实测。180° 旋转后的 5 个干涉面取样点各有一个最近面，公共边中点各有 2 个，顶点各有 3 个。固定件中心对应 Y = ±3 mm 两点，移动件中心对应 Y = ±2 mm 两点，说明等距面的最近点也可能不同。重复输入得到相同结果，装配和两个零件摘要未变，CAD、工作进程、任务均正常退出。CLI 与 MCP 使用模拟传输。并列明细复用同一批原生查询，不增加逐面调用。

### Windows 宿主验证

复用上节双实体件的同字节副本，通过公开操作分派一次读取 6 点，包含重复首点。CLI、SDK 和 MCP 参数由便携测试覆盖。独立只读重开前后文件摘要不变，更新戳保持 299，CAD 和任务自然退出 0。用 `scripts/ci/check_closest_points.py` 回放。

| 位置 | 输入 mm | 最近点 mm | 距离 mm | 并列面数 |
| --- | --- | --- | ---: | ---: |
| 孔内 | (36,35,5) | (37,35,5) | 1 | 1 |
| 孔口上方 | (36,35,11) | (37,35,10) | √2 | 2 |
| 板外角 | (52,28,12) | (50,30,10) | √12 | 3 |
| 另一实体上方 | (0,0,4) | (0,0,3) | 1 | 1 |
| 板面上方 | (39,38,11) | (39,38,10) | 1 | 1 |

孔口上方的点投到无限平面会落在孔内，实测最近点位于孔口边缘。该样例覆盖平面和圆柱面。后续放样验证见下节，周期接缝未作专项验证。

### 限定候选面和读取外法向

单实体零件可先用 `entity list --kind face` 获取当前文档和更新戳下的面 ID。根据目标几何选择一张或多张面，重复传入 `--face-id`。限定候选时必须提供文档 ID 和更新戳。旧 ID、外来面、重复 ID、面或实体身份无法核实都会拒绝查询。重建、切换配置或重开后请重新发现面。不要把上次响应中的数组序号当作面 ID。

```sh
swcli --session modeler entity closest-points --document "$DOC" --if-update-stamp "$STAMP" \
  --face-id "$FACE" --normals --points-mm '[[3.19,15,0],[3.21,15,0]]' --json
```

SDK 在 `client.entity.closest_points` 传入 `face_ids=[face_id], normals=True`，MCP 在 `execute` 的 parameters 加入 `face_ids` 字符串数组和 `normals` 布尔值。两项可分别使用。不指定面时仍查询所有实体面，支持多实体。指定面时仍核对完整面集，只针对候选面调用最近点方法，`candidates` 给出面 ID 与本次单实体面序号的对应关系。

从 `afa906e4` 起，一次查询内重复命中同一实体的同一面时，复用该面的曲面对象和朝向。每点仍独立求值，不跨请求复用。Windows x64 SOLIDWORKS 2025 SP5 公开 SDK 只读验证使用半径 4 mm、高 10 mm 的圆柱。在中截面半径 5 mm 处均布 32 点，全部命中同一侧面，最近点与径向外法向均符合解析值，距离及法向投影均为 1 mm，误差小于 0.000001 mm。文档状态和文件摘要不变，任务退出 0。归档 SHA-256 为 `e0eb24005804f73132314058850a1a349ad7489862036e569daeb4aae9d56fd4`。未改变完整面集的 64 面上限。

开启法向后，宿主用原生 UV 求值并核对 XYZ 与最近点，按面朝向确定单位外法向。任一点求值失败、法向无效或两次坐标不符，整批失败。每个样本新增两个字段。

- `outward_normal` 为所选面在最近点处的单位外法向。
- `normal_projection_mm` 为（输入点 − 最近点）与外法向的点积，沿外法向为正。它只表示该面局部的法向偏差。尤其在边界上，投影绝对值可能小于 `distance_mm`。当 `tied_faces` 大于 1 时，先确认所选面再使用符号，不能据此判断实体内外或装配干涉。

### 放样和解析面交叉验证

独立只读打开合成 20 实例放样切除件。在 Y = 15 mm、半径 3.2 mm 的圆周每隔 18° 取一点，全 23 面和只选 20 张放样面分别命中 20 张不同的面。仅选一张时，20 点中只有一个距离小于 0.01 mm，最远距离 6 mm。沿命中点法向偏移 ±0.01 mm，读回投影分别为 +0.01 和 −0.01 mm。这里根据合成件已知结构核对放样面，不能把任意模型的 `unclassified` 直接解释为放样。

另用四孔板上的已知几何独立检查方向。孔壁两侧测得 +1 和 −0.25 mm，顶面两侧为 +1 和 −1 mm，底面下方为 +1 mm。外角三面等距时最近距离 √12 mm，所选面投影 2 mm。两份文件的源与副本摘要均不变，更新戳分别保持 225 和 299，两个 CAD 和任务均自然退出 0。回放入口为 `scripts/ci/check_closest_normals.py`。原生验证经 Windows 宿主操作分派，三入口做便携测试。采样点结果只覆盖已测截面，尚未证明整张曲面的最大偏差。

## 指定面双向采样偏差

开发版 `entity.compare-samples` 比较两个同会话打开的单实体零件。先将两件对齐，在各自的零件模型坐标系中取点。分别用 `entity.list` 取得面 ID 和当前更新戳。示例只选每侧一个面，实际比较多个面时重复传入对应的面选项。

```sh
swcli --session modeler entity compare-samples \
  --document "$A" --if-update-stamp "$SA" --other-document "$B" --other-update-stamp "$SB" \
  --face-id "$FA" --other-face-id "$FB" \
  --points-mm '[[3.2,15,0]]' --other-points-mm '[[2.95,15,0]]' \
  --tolerance-mm 0.005 --match-limit-mm 1 --json
```

SDK 调用 `client.entity.compare_samples`，MCP 用 `execute` 指定同名操作 `entity.compare-samples`。每侧传入 1–32 个有效面 ID 和 1–32 个 XYZ 点，单位 mm。两侧分别采样。每个点先投影到本侧所选裁剪面，再从投影点查询另一侧所选面中的最近点。不会自动配准或建立拓扑一一对应关系。

保护特定面时可加 `--pair-by-index`，SDK 和 MCP 传 `pair_by_index=true`。将两侧面 ID 按已核实的对应关系分别排列，两个列表必须等长。第 i 个面只与对侧第 i 个面比较，反向按同一配对查找。点的顺序可以与面不同，也可以在同一个面上取多个点。源面仍按投影定位，歧义或缺少覆盖时返回未知。面列表的顺序由调用方指定，不要直接使用两个文档的枚举顺序。多个点的偏差无法证明整张曲面处处符合公差。

在相同的两个 20 实例放样件上，按截面角度确定面顺序，正确配对后双向峰值均为 0。将其中一侧循环错开一个面，双向峰值均约 0.789802 mm。此时将匹配上限降到 0.05 mm，两侧均返回 `unknown`。错位是刻意改变配对的负控，两个文件的几何没有变化。改过引导线的模型正确配对后双向峰值为 0.25 和 0.15 mm。

`ok=true` 表示完成查询。判读时检查总计和两个方向各自的 `status`。

- `within` 表示所有有效距离都在公差以内，含边界。任一点超出公差但仍在匹配范围内时，完整方向报告 `exceeded`。峰值位置用从零开始的 `peak_index` 查找，另报最大值及均方根。
- 输入点离本侧面超过 0.000001 mm、任一侧有并列最近面（距离差不超过 0.0000001 mm）、距离超过匹配上限或有本侧面缺少有效采样时，该方向及总评均为 `unknown`。该方向省略统计值，保留逐点原因及 `uncovered_face_ids`。匹配上限不得小于公差。

Windows 宿主只读打开 20 实例放样件、相同副本和改变引导线后的零件。每侧在 Y = 15 mm 截面上等角取 20 点，原件采样半径 3.20 mm，改件 2.95 mm。公差 0.005 mm 仅用于本例。

| 对照 | 匹配上限 mm | 正向峰值 mm | 反向峰值 mm | 总评 |
|---|---:|---:|---:|---|
| 原件与相同副本 | 1 | 0 | 0 | within |
| 原件与改件 | 1 | 0.25 | 0.15 | exceeded |
| 原件与改件 | 0.05 | 未匹配 20 面 | 未匹配 20 面 | unknown |

反向最近点可以落在原件截面的另一侧，因此双向距离可以不同。采样结果不能证明整张面的最大偏差或体积变化。三个文件关闭后哈希不变，文档更新戳和修改状态未变。用 `python scripts/ci/check_sample_comparison.py <证据目录>` 重放宿主记录。CLI、SDK 和 MCP 另做便携契约测试。

### 沿引导线检查多个位置

同一对合成放样件在独立只读会话中复测。先按上例在中截面比较两件，按两个方向的 `samples[i].source_face_id` 分别记录角度顺序，每侧必须恰好覆盖 20 个不同面。沿用这两份 ID 列表，在其他四个位置启用 `pair_by_index`。每次只改变参数 t，匹配上限为 10 mm。

下表给出源点的 Y 坐标。每个方向在各自的源面上取 20 点，再求对侧裁剪面上的最近点。目标点的 Y 坐标可以不同，因此读数是点到面的距离。

| 源点 Y（mm） | 正向峰值（mm） | 反向峰值（mm） |
| ---: | ---: | ---: |
| 3 | 0.089968 | 0.089872 |
| 7.5 | 0.187474 | 0.187396 |
| 15 | 0.250000 | 0.150000 |
| 22.5 | 0.187474 | 0.187396 |
| 27 | 0.089968 | 0.089872 |

仅针对该样件，在模型坐标系中生成初始点。原件 bulge 取 2，改件取 1。

```python
import math

def station(t, bulge):
    r = 2.7 + bulge * t * (1 - t)
    return [[r * math.cos(i * math.pi / 10), 30 * t, r * math.sin(i * math.pi / 10)]
            for i in range(20)]
```

在 t 取 0.1、0.25、0.75、0.9 时，先用 `entity.closest-points` 分别查询两侧初始点。以 `candidates` 将每个 `face_index` 映射到面 ID，要求与中截面相应角度的 ID 一致、无并列且距离小于 1e-8 mm。通过后将两侧的 `point_mm` 分别作为 `points_mm`、`other_points_mm`。若初始点偏离预期面，先报告定位失败，不能直接用投影点替换并判合格。

本地记录 sections01 包含 160 个初始点定位结果与 200 个双向比较读数。文件摘要不变，原件与改件的更新戳分别保持 225 和 249，CAD 与任务正常退出。此组单独核对，未纳入上面的三文档重放脚本。

### 等体积移槽与逐面偏差

在 `entity compare-samples` 的成对比较中加 `--pair-by-index --report-pairs`。Python SDK 使用 `pair_by_index=True, report_pairs=True`，MCP 的 `execute` 参数使用同名布尔值。两侧面 ID 由调用者按对应关系排列。报告复用已有采样，不会再读取一次模型。默认不返回逐对汇总，不能与自由匹配的 `analyze_coverage` 混用。

`pairs` 与输入的面列表顺序一致。每项包含两侧 ID、综合判定和两个方向的样本数、判定、最大偏差及均方根偏差（mm）。`peak_index` 从 0 开始，指向对应方向的完整 `samples` 数组，便于取回峰值位置。某方向没有样本或出现歧义、离面、超出匹配范围时，该方向只报告样本数和 `unknown`，不输出峰值或均方根。其他面已经发现的超差仍可单独查看。验收时必须检查整体判定。

在 Windows 上复用已保存的居中槽作只读对照，另取同一 10 × 6 × 3 mm 基体的副本，将同宽 2 mm、深 1 mm 的横贯槽沿 X 正向平移 0.1 mm。两个单实体均为 168 mm³，交集 167.4 mm³，新增与移除各 0.6 mm³。净体积差接近零。

| 成对检查区域 | 采样位置（mm） | 正反向各自的最大偏差 | 公差 0.005 mm |
| --- | --- | ---: | --- |
| 左侧壁 | X 从 −1 到 −0.9，Z 为 0.5 | 0.1 mm | 超出 |
| 右侧壁 | X 从 1 到 1.1，Z 为 0.5 | 0.1 mm | 超出 |
| 槽底 | X 为 0，Z 为 1 | 0 mm | 范围内 |

每个方向按 Y 为 −2、0、2 mm 各取一点，合计 18 次比较。槽底仅验证重叠区域内的采样点，无法由此判断整个裁剪边界不变。宿主实测后放弃副本修改，文件摘要不变，CAD 及任务自然退出 0。客户端参数另做便携测试。用 `PYTHONPATH=src python scripts/ci/check_shifted_slot.py <证据目录>` 复核。

### 识别拆分和未匹配的采样区域

当两侧的面数可能不同，给 `entity compare-samples` 加 `--analyze-coverage`，SDK 或 MCP 传 `analyze_coverage=true`。沿用上面的选择和公差参数。同一请求不能同时开启 `pair_by_index`，因为限制目标会隐藏一对多关系。

结果的 `coverage.forward` 和 `coverage.reverse` 按各侧面列表排列。每行给出 `face_id`、该方向在匹配上限内命中的 `matched_face_ids` 和 `status`。距离超过公差但仍在匹配上限内的采样依然能提供对应线索。请同时检查顶层几何偏差判定和逐面覆盖报告。

| 逐面状态 | 含义 |
| --- | --- |
| `one-to-one` | 双向采样各自仅命中对方 |
| `one-to-many`、`many-to-one` | 单侧的多个点落到对侧不同面，反向也只命中对应原面。提示拆分或合并候选 |
| `unmatched` | 本面有采样且全部超出匹配上限，对侧没有有效点命中本面 |
| `unknown` | 无采样、存在歧义、仅部分匹配、双向冲突或多对多等，不能确定对应 |

示例在 10 × 6 × 3 mm 长方体的工作副本上切宽 2 mm、深 1 mm 的横贯槽。对照件只读。原底面取 (−3,0,0) 和 (3,0,0) mm，修改后两块剩余面各取同位置一点。比较时两侧都选底面，匹配上限 0.05 mm，公差 0.005 mm。

- 体积从 180 降至 168 mm³，面数从 6 增至 10。两个 24 mm² 面与原面上的对应点距离均为零，距离判定为 `within`，覆盖报告仍指出一对多和反向多对一。
- 另选 12 mm² 的槽底并增加 (0,0,1) mm 采样。槽底距原底面 1 mm，返回 `unmatched`，整体为 `unknown`。其余两面的对应关系仍可检查。
- 原持久引用因拓扑变化返回 `PersistentReferenceTopologyChanged`，不发新映射。采样无法证明原生身份或断言面已删除，不能据此自动迁移编辑目标。

Windows 宿主测量前后对照件更新戳为 265，切槽后的工作件为 269。关闭时放弃切槽，源件和两份副本 SHA-256 一致。用 `python scripts/ci/check_face_coverage.py <证据目录>` 复核。此次使用宿主操作入口，CLI、SDK 和 MCP 参数另做便携测试。

### 切槽保存后在独立进程重开

在 7c1f1925 的 Windows 宿主上用同一源件的新副本重复切槽，保留切槽前的引用。切槽后首次解析旧引用得到 `PersistentReferenceTopologyChanged`，未返回面映射。保存成功，错误和警告均为 0。此时分别为两个共面区域和槽底创建新引用，关闭文档并退出 SOLIDWORKS。

新进程以 resolved、只读方式打开同一路径下的保存件。旧引用仍以相同错误拒绝。三个新引用逐一解析成功，两个区域的面积各约 24 mm²，槽底约 12 mm²。用解析得到的面 ID 与未切槽的对照件做双向采样，仅看两个共面区域时得到 `within` 和一对多对应。加入槽底后，槽底采样点距原面 1 mm，超过 0.05 mm 的匹配上限，返回 `unmatched` 和整体 `unknown`。这组结果不能用于自动重定向旧引用。

两次 CAD 和计划任务均自然退出 0。重开前后文件摘要一致，读取期间保存件更新戳保持 269，未被修改。用 `python scripts/ci/check_split_reopen.py <证据目录>` 核对两份本地原始记录及传递的引用清单。本轮覆盖宿主操作，未重跑三个客户端。

### 压缩切槽后的面合并

在 76d3bf0b 上复制上一轮保存的切槽件，分别打开只读对照和可写副本。在可写副本上重新捕获两个共面区域及槽底的引用。仅制样脚本调用原生 `SetSuppression2` 压缩 P0B 配置中的切槽，重建并确认压缩状态。此操作未开放为通用特征压缩命令。

- 由十面变为六面。两个共面区域的旧引用返回 `PersistentReferenceTopologyChanged`。槽底引用返回 `PersistentReferenceNativeState`，原生状态码 1。三次均无面映射。
- 与只读对照双向比较，原先两个区域对应同一个面。槽底采样点到该面为 1 mm，超出 0.05 mm 匹配范围，计为未匹配。仅凭未匹配不能断定面已删除。本例另有压缩状态和完整面枚举作为依据。
- 读操作期间两件更新戳保持 269 和 270。放弃副本修改，三份文件 SHA-256 一致，CAD 和任务自然退出 0。运行 `python scripts/ci/check_face_merge.py <证据目录>` 复核。

## 重建后找回指定面

在已保存路径的单实体零件上，给 `entity reference-create` 和 `entity reference-resolve` 增加 `--include-face-map`。两次都要显式指定同一文档和各自的当前更新戳，目标必须为面。SDK 的 `client.entity.reference_create` 与 `reference_resolve` 以及 MCP 的 `execute` 使用 `include_face_map=true`。默认返回结构保持不变。

```sh
swcli --session modeler entity reference-create "$FACE" --include-face-map \
  --document "$DOC" --if-update-stamp "$BEFORE" --json > capture.json
# 完成改参重建，读取当前更新戳 AFTER
swcli --session modeler entity reference-resolve --reference-file capture.json --include-face-map \
  --document "$DOC" --if-update-stamp "$AFTER" --json > resolved.json
```

1. 在捕获结果的 `face_map.face_ids` 中查找每个待保护面 ID 的下标，保留这组下标和该次捕获文件。`target_index` 指向本次命令指定的面。引用可能超过命令行长度限制，建议使用文件。
2. 解析同一引用时逐一核实原生引用、面和边的完整一一对应关系。返回的是按捕获顺序排列的当前 ID。用原下标取出新 ID，传给 `entity.compare-samples`。不能用本次枚举顺序、邻近位置或其他捕获文件的下标代替。
3. 沿用单实体最多 64 面、64 边及原路径和配置限制。分裂、合并或缺失引用导致完整对应关系无法证明时，整组拒绝。此映射只提供当前短期 ID，无法证明形状未变。

Windows 宿主在工作副本和同字节只读对照上先验证截面相同，再将工作副本变量 bulge 从 2 改为 1 并强制重建。更新戳从 225 到 249，原 23 面和 42 边全部解析通过，23 个面 ID 全部更新。用旧 ID 查询最近点得到 `EntityReferenceStale`。两个方向各 20 个角度均对应到原放样面。改件到原件峰值 0.15 mm，原件到改件峰值 0.25 mm。工作副本未保存，关闭后源件及两份副本哈希一致。此次原生验证使用宿主操作入口，三客户端另做契约测试。用 `python scripts/ci/check_rebuilt_face_map.py <证据目录>` 重放。

## 圆形端面上的同心圆

轮毂的定深沉孔需要在已有端面放置圆。当前完成了内部几何核验和两次独立的 Windows 原生试验。公开操作见下节。

两件均在 SOLIDWORKS 2025 SP5 中新建。以模型 (2, 1, 0) mm 为圆心，拉伸半径 8 mm 的圆 10 mm。第一件保留实心端面，第二件先做半径 1.5 mm 的同心贯穿孔。原生读取完整端面环和边，检查每环唯一圆边、双向身份、裁剪参数跨度、弧长和端点。第二件实测内环半径 1.5 mm，外环 8 mm。

私有验证程序在材料区域选面并进入草图。两次 GetReferenceEntity 均返回类型 2，支撑与所选面双向 IsSame 均为 1。模型到草图平移 −0.01 m，反向为 +0.01 m。模型中心 (2, 1, 10) mm 变为草图 (2, 1, 0) mm。两次均读回一个完整圆，半径 3 mm、圆心正确。环形端面的圆心位于孔内，要求整条圆周位于内外边界之间。两轮均退出草图，清空选择，关闭独占临时件，CAD 和任务自然退出 0。未保存。

## 双端沉孔

在当前可写、未保存的单实体零件中，用 `entity.list` 取得圆盘或同心圆环的端面 ID。将下例中的 ID、租约和更新戳换成当前值。圆心使用零件模型坐标，单位为 mm。

```sh
swcli sketch circle-on-face e-abc123 --center-mm 2 1 10 --radius-mm 3 --document d-abc123 --if-update-stamp 144 --lease l-123456789abc --json
```

操作要求每环只有一条完整圆边，目标圆周与内外边界均须留有净空。成功后将返回的 `sketch_id` 和 `update_stamp` 用于 `feature.cut-extrude`。切除后重新枚举另一端面，旧面 ID 不再有效。SDK 入口为 `client.sketch.circle_on_face`，MCP 用 `execute` 调用 `sketch.circle-on-face`。

Windows 2025 SP5 首轮退出草图时自动选中了新草图，清理检查拒绝，未切除或保存。现仅在标记为 0、类型正确且双向身份核对通过时清除本次选面或新建草图。新件实测如下。

- 外径 16 mm，厚 10 mm，轴线穿过 (2, 1, 0) mm，已有直径 3 mm 的贯穿孔。半径与内孔相等、圆心偏移 0.01 mm 两次请求均在写入前拒绝，戳保持 144。
- 在 z=10 和 z=0 两端分别建半径 3 mm 的圆，沿各自草图法向的反向切入 2 和 3 mm。保存成功，错误和警告均为 0，最终戳 152。
- 独立 CAD 进程只读重开，文件哈希不变，文档未修改。单实体共 8 面，四个圆柱面半径为 1.5、3、3、8 mm，均与原轴同轴。平面位于 z=0、3、8、10 mm。体积 1833.904711533042 mm³，符合 π × [(64−2.25) × 10 − (9−2.25) × 5]。

原生试验通过 CLI 参数解析和守护进程操作分发执行。CLI 子进程、SDK 和 MCP stdio 另用真实回执在本地回放，未分别连接 CAD 重做。分段圆边、任意轮廓和完整轮毂流程尚未验证。

## 横向交叉孔

在上面的双端沉孔件上继续使用公开操作。每次写入都绑定同一文档、租约和当前更新戳。

1. 用 `sketch.circle` 在 Top 面以草图局部坐标 (2, −5.5) mm 为圆心画半径 0.75 mm 的圆。用返回的草图 ID 调用 `feature.cut-extrude`，指定 `end_condition=through-all`、`reverse=false`。
2. 重建后在同一位置重新建圆，使用新草图 ID 向相反方向贯穿切除（`reverse=true`）。中间的轴向孔已穿过草图平面，两侧各产生一个圆柱面。此方法依赖本例的尺寸和坐标系。
3. 每次切除后都运行 `entity.list` 核对全部面。体积依次为 1833.904712、1822.349593、1810.794977 mm³。执行 `document.save-as`，错误和警告均为 0。
4. 独立进程只读重开，`document.measure` 返回单实体，体积与保存前一致。10 个面中有 4 个轴向圆柱面、4 个平面和 2 个横孔圆柱面。横孔平行 Y 轴，x=2、z=5.5 mm。用 `entity.closest-points` 在 y=−5、−2、4、7 mm 各测两点，轴线上距离为 0.75 mm，x=2.75 mm 的孔壁点距离为 0。文档保持干净，文件摘要未变。采样只覆盖这些位置。

本次使用 Windows 宿主的公开操作分发，验证程序另用原生 API 读取状态和体积。尚未完成客户端全流程。用 `python scripts/ci/check_hub_cross.py <证据目录>` 回放下列三个本地归档，脚本核对摘要、任务退出码和独立进程记录。

| 归档前缀 | 范围 |
| --- | --- |
| hubcross0501 | 双端沉孔、交叉孔与保存 |
| hubcrossread0501 | 只读重开、测量和采样 |
| hubbevel0501 | 新件私有圆边倒角，未保存 |

### 外圆边倒角的公开能力缺口

`feature.chamfer` 当时仅接受特定长方体的直边。私有试验在另一件同结构轮毂上选中 z=10 mm 的外圆边，单次插入等距 2 mm 倒角。原生读回两侧距离均为 2 mm，未传播到相切边。外圆边由 (半径 8, z=10) 变为 (8, 8) 和 (6, 10)，其余七条圆边保留。移除体积 92.153371 mm³，与理论值 92.153385 mm³ 四舍五入至小数点后四位相同。此对比限于本次观测。当时新增面报告 `unclassified`，未核验圆锥面参数、保存重开或公开写入。

### 圆锥面读回

`entity.list`、`entity.inspect`、`entity.surfaces` 和 `entity.closest-points` 均可返回 `surface_kind=cone`。按 [ConeParams2](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISurface~ConeParams2.html) 读取 11 个原生数值，输出 `surface_geometry.cone` 下的 `axis_point_mm`、`axis_direction`、`radius_mm`、`half_angle_rad`。保留原生方向与角度符号，不能从支撑面推断裁剪范围。缺项、非有限值、非单位轴、负半径或退化半角均使整组观察失败。

在新建轮毂上的私有等距倒角之后，Windows 宿主实测上述四项读取。参考点为 (2, 1, 10) mm，轴向 +Z，参考半径 6 mm，半角 π/4。两圆边半径 6 和 8 mm，近似面积 124.400722 mm²。限定该面采样 (9, 1, 9) mm，距离小于 0.000001 mm。此轮未保存。

### 轮毂外圆倒角

开发分支的 `feature.chamfer` 增加一种限定目标。完成上节交叉孔后，重新用 `entity.list` 枚举边，选圆心 (2, 1, 10) mm、半径 8 mm 的完整外圆。用真实注册 ID、当前戳和写租约替换示例值。

```sh
swcli feature chamfer e-abc123 --distance-mm 2 --document d-abc123 --if-update-stamp 156 --lease l-123456789abc --json
```

仅支持该尺寸和位置的单实体交叉孔轮毂。检查圆边、端面内外环、孔肩和轴线，保留宿主对配置、文档、选择和持久引用的检查。原生质量属性按本样件实测基线 1810.7949771507087 mm³ 核对（绝对差不超过 0.00001 mm³）。倒角移除的三角截面面积为 2 mm²，形心半径为 8−2/3 mm，理论移除体积为 4π(8−2/3) mm³，允许绝对差 0.0001 mm³。该范围只用于此样件。成功回执含 `verification.target=cross-drilled-hub-outer-rim`。原长方体路径不变，尚不支持任意外圆、内孔倒角或修改该倒角宽度。

首轮误判两个孔肩的外法向，写前拒绝。修正后，在新件上拒绝下端外圆和 2.54 mm 宽度，均未尝试倒角。上端等距 2 mm 成功，重建后单实体 11 面，体积 1718.641606 mm³，保存无错误或警告。首次只读验证因脚本误调用字典中断，未重做写入。新进程只读重开同一保存件，复核两圆边、四个平面、六个圆柱面及圆锥面，原件哈希未变。限定圆锥面在半径 6.25、7、7.75 mm 处各取四个正交方向，12 点距离均小于 0.000001 mm，横孔 8 个采样点仍通过。

用 `python scripts/ci/check_hub_chamfer.py <证据目录>` 复核 hubpublic0502 和 hubpublicread0502。Windows 原生验证走宿主操作分发，CLI 子进程、SDK 和 MCP stdio 使用倒角原始结果做本地回放，该轮尚未各自直连 CAD 完成整件。

### 公开 SDK 完整轮毂流程

[verify_hub_sdk.py](../../scripts/ci/verify_hub_sdk.py) 在 Windows 上通过公开的 `swcli.sdk.Client` 连接真实守护进程。调用端不访问 COM、宿主内部对象或注册表。监督程序负责启动独占守护进程及核对退出。两个阶段使用不同的空闲宿主，访问同一台机器上的同一份文件。指定的输出目录必须存在，写入阶段拒绝已有文件。失败时保留现场供监督程序处理，不自动重试写入或丢弃文档。

在已安装开发版 SDK 的 Windows 环境中，先对独占的空宿主执行以下 PowerShell 命令。`$WriterEndpoint` 和 `$ReaderEndpoint` 分别指向两轮守护进程，`$NewPart` 是新零件的绝对路径。

```powershell
$Digest = python scripts/ci/verify_hub_sdk.py --endpoint $WriterEndpoint --create $NewPart
if ($LASTEXITCODE -ne 0) { throw "Hub creation failed" }
```

关闭第一轮宿主，启动独立空宿主后执行第二轮。

```powershell
python scripts/ci/verify_hub_sdk.py --endpoint $ReaderEndpoint --read-sha256 $Digest $NewPart
if ($LASTEXITCODE -ne 0) { throw "Hub verification failed" }
```

- 写入 26 次请求。从空白零件获取租约，拉伸主体、打中心孔、按新枚举的两端面各建一次圆并定深切除，用 Top 面两次反向切除打横孔，重新枚举边并倒角。更新戳从 140 到 160。每次沿用回执中的实际戳，允许草图操作后戳保持不变。测量后另存、正常关闭并确认文档列表为空。
- 独立重开 8 次请求。打开前核对 SHA-256，确认 resolved、只读、非 view-only。重开后仍是单实体 11 面，体积 1718.641606130391 mm³，轴向和横向孔的位置、半径及孔肩符合预期。两轮均在指定圆锥面采样 12 点，在横孔采样 8 点。关闭后文件摘要与写入阶段相同。两轮 CAD、工作进程和任务退出码均为 0，无强制退出。
- 用 `python scripts/ci/check_hub_sdk.py <证据目录>` 复核 hubsdk0501 和 hubsdkread0501 两份归档。验证限定于本节的合成件与原生 SDK 链路。未验证参数化孔距调整、任意尺寸的轮毂倒角或 CLI、MCP 各自完整建模。

### 四孔板 SDK 联动

[verify_grid_sdk.py](../../scripts/ci/verify_grid_sdk.py) 的 `run_stage(endpoint, source, output, record)` 仅在独占空宿主上运行。使用指定摘要的 grid01 合成件和不存在的输出路径。第二轮在独立宿主中传入第一轮返回的摘要作为 `expected`，只读打开输出件。记录函数接收关键字参数，保留本地 SDK 回执。

gridsdk0501 通过 `sketch.list` 找到已知合成件的草图4，按 `sketch.inspect` 返回的四个圆心和短期引用定位左下孔。一次 `sketch.set-grid` 完成横距、横向定位、纵距、纵向定位、孔径五步修改。横纵间距由 11 × 8 变为 9 × 6 mm，孔径从 3.5 变为 4 mm。四孔中心由 x∈{34,45}、y∈{34,42} 移到 x∈{35,44}、y∈{35,41}，最终中心仍为 (39.5,38) mm。中间步骤不保证居中。

gridsdkread0501 独立重开后，以 `entity.surfaces` 核对两个实体的面数、四孔轴向、位置和孔壁面积，`document.diagnose` 健康。两次 CAD、工作进程和任务均正常退出，输入未变，输出摘要在关闭及重开后不变。此例使用已有定位尺寸，通过公开 SDK 修改四孔板，不涉及在轮毂上新建孔距驱动。

### 简单圆柱和圆管外圆倒角

在单实体、单配置、可写的活动零件上，用 `entity.list` 枚举边，选择目标端的完整外圆。通过 `feature.chamfer` 传入该边的 `entity_id`、`distance_mm=2`、文档 ID、写租约和当前更新戳。CLI 语法沿用上面的轮毂示例。支持无其他特征打断表面的实心圆柱或带同心贯穿孔的圆管。任一端可作首次倒角。加工另一端前须重新枚举边，使用新的边 ID 和更新戳。每次仅加工一条边。

首次写入前从两个端面的完整圆边求外半径 R、内半径 r（实心取 0）和长度 L，检查端面外法向、圆柱轴线、各面边界双向身份和原始体积。要求 L 和 R−r 均大于 2.000001 mm。写后检查圆锥面、两侧退距、另一端及内孔边界，锥面参考点可在不同轴向位置。预期体积为 π(R²−r²)L − 4π(R−2/3) mm³，体积绝对误差不超过 0.00001 mm³。成功回执 `verification.target=cylinder-outer-rim` 同时给出 `outer_radius_mm`、`bore_radius_mm`、`length_mm`。

| Windows SDK 实测 | 外径 / 内径 / 长度 (mm) | 目标端 | 重开体积 (mm³) |
| --- | --- | --- | --- |
| 实心圆柱 | 20 / 0 / 12 | z=12，+Z | 3652.625059 |
| 同心圆管 | 25 / 8 / 7 | z=0，−Z | 2935.556535 |

两件均由 SDK 从空白零件创建。选择圆管内孔时在写前拒绝。保存后独立进程只读重开，每件在三个截面、四个周向位置限定圆锥面查询最近点，12 点均通过，文件摘要不变，CAD、工作进程和任务正常退出。回放命令为 `python scripts/ci/check_cylinder_chamfer.py <证据目录>`，归档前缀为 cylsdk0501 和 cylsdkread0501。仅实测上述两件，不推断任意角度、复杂轮廓、偏心孔或其他直径均已原生验证。

#### 在保存件副本上加工另一端

第二次调用前要求 L 大于 4.000001 mm，并核实已有的 2 mm 退距、45° 圆锥面、端面及剩余直壁。写后分别核验两端圆锥面的方向、圆边归属和尺寸，预期体积为 π(R²−r²)L − 8π(R−2/3) mm³。成功回执为 `verification.target=cylinder-second-outer-rim`。已有交叉孔的轮毂不适用此路径。

公开 SDK 从上述保存件复制出两个可写副本。实心圆柱补加工下端，圆管先验证选择内孔会在写入前被拒绝，再加工上端。分别保存、关闭，在新 SOLIDWORKS 进程中只读重开，实测体积为 3535.338933 和 2786.854483 mm³。四个圆锥面各 12 个采样点与解析位置的距离均小于 0.000001 mm。原件及重开前后副本摘要保持不变，各进程正常退出。此轮未在 Windows 单独实跑 CLI 或 MCP。回放用 `python scripts/ci/check_cylinder_chamfer.py <证据目录> --pair`，除首次两份归档外还需 cylpair0501 和 cylpairread0501。
