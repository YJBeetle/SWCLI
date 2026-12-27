# 单前视图水平尺寸扩展

[后续关停对照](drawing-shutdown-215.md)在临时启用 WPF 指针输入时复核了两次独立创建，均退出 0，未保存标注。默认设置下的失败记录保留。

本页更新 [D9 候选](../design/drawing-dimension-candidate.md) 中固定 10 mm、固定 2:1、固定位置的创建限制。旧记录仍只证明原样件。本批 Windows 实测核对了两次公开 SDK 创建及一次私有宿主跟随。**四轮涉及图纸的业务和文档关闭均通过，但 CAD 退出码均为 1，整轮保留失败。**

## 公开合同

CLI `drawing dimension create`、SDK `client.drawing.dimension.create` 和 MCP `execute` 仍要求图纸文档 ID、租约、更新戳、源文档和源戳、模型边句柄、配置、图页和视图名。前提仍为独占隐藏 33.5.0 宿主、已保存的可写干净单页横向 A4、单独立前视图、无既有注解、只读单配置单实体零件及完整边枚举。沿用方向一致的模型 X 直边限制。

- 创建时用实际模型端点求长度，用原生 MathPoint 投影的有向跨度核对视图比例。图纸比例不重复相乘。投影端点、视图位置和指定的图纸插入点须在纸内，插入点不能落在目标水平线上。
- 例如将 `--x-mm 149 --y-mm 87` 传给已发现的边。临时切换输入提示前及选择后再次核对完整视图、原生投影、可见性、源和图纸戳及租约。遮挡导致目标缺失、映射多义或反查不符时拒绝。可见集合成员资格不证明整条直线无遮挡。
- 核对实际尺寸、无覆盖、注解附着唯一且仍指向同一可见边。返回实际 `value_m`、`annotation_origin_m`（Annotation.GetPosition 原生米坐标，与请求插入点分开）、`dimension_input_prompt_after`。不推断文字框范围或自动避让。未知写入或清理异常须停止，不自动重试。
- `drawing.dimension.preflight` 保持只读，不能代替创建检查。创建成功保持未保存。未开放尺寸移动、既有标注重绑或尺寸保存重开。

## 隔离验证顺序

每步使用独立空宿主，传入前一步的必要文件副本，保留名称。脚本不启动 CAD。仅用自建 18 × 8 × 4 mm 块。每次 SDK 调用分别记录输入和原始回执。

1. `scripts/ci/verify_drawing_130.py` 的 `run("seed", endpoint, base, record)` 输出 anchor130.SLDPRT、seed130.json。
2. `scripts/ci/direct_drawing_130.py` 的 `run("views", app, base, record)` 用上述两文件和安装目录 GB 模板生成无标注的 initial130.SLDDRW，再移动视图 (+7, −4) mm 后生成 moved130.SLDDRW，保存 views130.json。只验证视图投影，不改全局偏好。
3. SDK `initial` 使用 anchor130.SLDPRT、views130.json 和 initial130.SLDDRW。预检同投影的隐藏背边必须被可见性检查拒绝，再预检前边，公开创建一次，核输入提示恢复和标注原点，丢弃本轮图纸修改，输出 initial130.json。
4. SDK `moved` 使用同一模型、views130.json、initial130.json 及 moved130.SLDDRW。重查两边和投影，独立创建一次，核对原点位移。可选 SDK `read` 仅在移动后的干净副本上只读预检，不创建。

两次独立创建的坐标对照不证明已有尺寸随视图移动。未保存含标注的图纸。首错停，恢复输入提示失败时交回宿主检查，勿接续下一步。

## 同一标注随视图移动

以第 2 步产出的 anchor130.SLDPRT、initial130.SLDDRW 和 views130.json 的独立副本为输入。无需 SDK 写入步骤的输出。独占隐藏实例运行 `scripts/ci/direct_drawing_follow_130.py` 的 `run("follow", app, base, record)`。脚本通过宿主内部创建函数仅加一次 18 mm 标注，临时关闭输入提示，创建函数退出时立即恢复并读回。失败后不重复写入，不保存含标注的图纸。

保留同一个 DisplayDimension、Dimension 和 Annotation，移动原视图 (+7, −4) mm 并重建。移动前后逐次解析原始模型边引用，在完整 12 条模型边中唯一匹配。反查所有可见边，要求原标注唯一附着在前边、相同投影的背边未进入可见集合。核对原生值与覆盖状态、标注原点和投影端点位移、文件摘要及关闭。此处只移动视图，背边持续完全遮挡，未制造动态局部遮挡。不同工况的双圆柱局部遮挡、边替换和独立重开已有[观察](linked-partial.md)及[重开复核](linked-coupling.md)，当时未验证附着尺寸。

这是独立宿主验证脚本。公开视图移动入口仍只支持其规定的无注解样件。

## Windows 实测与证据边界

使用构建 149、自建零件和无标注图纸的单独副本。公开 SDK 宿主记录为 Windows 简体中文 SOLIDWORKS 33.5.0，隐藏、独占。五份私有原件均已核对 ZIP CRC 与 SHA-256。CLI、MCP 仅有便携测试，本批没有在这两个入口实机写入。

### 公开 SDK 先拒绝背边，再创建前边尺寸

`dseed1491` 用公开 SDK 生成零件。`directviews1492` 通过私有宿主建立并保存两张无标注图纸，两次 SaveAs3 均返回 true，错误和警告均为 0。两轮 SDK 分别重新打开各自图纸，视图与图页均为 5:1。目标为从 (−9, −4, 4) 到 (9, −4, 4) mm 的模型边，投影跨度为 90 mm。下表坐标均由回执的米值换算为毫米，按显示精度取整。

| SDK 轮次 | 视图位置 XY | 投影端点 XY | 请求插入点 XYZ | 标注原点 XYZ | 实际尺寸 |
| --- | --- | --- | --- | --- | --- |
| dinit1493 | (142, 131) | (97, 111) → (187, 111) | (142, 91, 0) | (142, 91, −10) | 18 mm |
| dmoved1494 | (149, 127) | (104, 107) → (194, 107) | (149, 87, 0) | (149, 87, −10) | 18 mm |

- 两次先对 Z=0 的同投影背边调用 `drawing.dimension.preflight`，均返回 `RuntimeError`、`target has no corresponding view edge`，三项 mutation 均为 false。此负控只请求预检。可见前边的预检均成功。
- 每次创建请求与原始回执 ID 相符，原生轨迹各有一对同请求的 `AddHorizontalDimension2` begin/end，序号均为 1908。均返回 attached=true、override=false，输入提示开启，恢复后读回 true，清理错误为空。图纸 modified=true，戳仍为 103。两次均丢弃修改，关闭后文档列表为空。未保存标注，回执的 ready、native_verified、association_verified 保持 false。

### 私有宿主移动一次已有标注的视图

`directfollow1495` 从初始图纸副本创建一条尺寸，提示从开启恢复并读回开启。保留原标注，移动视图后重建。图中始终仅一条标注，实值保持 18 mm，未覆盖。标注原点从 (142, 91, −10) 移到 (149, 87, −10) mm，与视图及两端投影的位移一致。移动前后图纸均为已修改，戳均为 103。

原始前、背边引用均在 12 条模型边中各唯一匹配。移动前后附着对象对可见前边、反查对象对模型前边均为双向 [1, 1]，四条可见边反查后对背边均为双向 [0, 0]。关闭后文档数为零。此观察只证明本次同一标注跟随，未通过公开接口移动已有标注，未验证带标注的保存重开或动态局部遮挡。

### 退出状态与摘要

五轮均记录 business=true。三个 SDK 宿主的 stop 均成功，worker 退出 0。四轮图纸任务均在文档关闭之后的 CAD 退出检查失败，未强制结束，原因未定。保留失败记录，不能凭业务完成将整轮判为成功。

| 原件 | CAD / 任务退出码 | ZIP SHA-256 |
| --- | --- | --- |
| dseed1491 | 0 / 0 | `4773a7f755ea0fa4274038bdf50be0cd43202af5a8d366cff67bc363a33e8165` |
| directviews1492 | 1 / 1 | `318d45a975c9a330f70700ec93ba1560081c7db0591e3e7a717fc5b99b4d40b0` |
| dinit1493 | 1 / 1 | `3782c9196d6733844a8cc4d5a97007fc33fdd6446b46858b273cd40ff620239c` |
| dmoved1494 | 1 / 1 | `2bf6f5de6488f85748ccf63faf5fd3bbef0b3c49b11e63b3a3f5d9e9dbdf3de9` |
| directfollow1495 | 1 / 1 | `8f09107551939646cbca36306c3274de96f2ca4c0809bd86af1694717e7da892` |

逐份比对原件中的样件，所有同名副本与制样结果逐字节一致。

| 文件 | SHA-256 |
| --- | --- |
| anchor130.SLDPRT | `a8782ef9ca788605d0050fe8a4dbd22679687c0660f8265ef571fc2209a6876d` |
| initial130.SLDDRW | `8c5231cc32fe4883c48bcb95546f8deded8056180405a10c458a5fe832e20f75` |
| moved130.SLDDRW | `18e41aa4f13b06336cd916440b1454c2ca9b9a39e7d760fe0f485084d883022a` |
