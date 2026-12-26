# 单前视图水平尺寸扩展

本页更新 [D9 候选](../design/drawing-dimension-candidate.md) 中固定 10 mm、固定 2:1、固定位置的创建限制。旧记录仍只证明原样件。此次扩展已通过本地模拟验证，等待独立 Windows 实测。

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
