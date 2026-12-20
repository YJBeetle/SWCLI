# 投影视图随母视图移动的独立复核

[验收脚本](../../scripts/ci/verify_projected_follow.py)复用 [V21](../design/projected-view-v21.md) 的已保存前视图和对齐上视图。在新副本中仅向右移动母视图 1 mm，保存移动后的图纸，再用公开 SDK 在新宿主重开另一份同字节副本。这个专项不扩展 `drawing.view.move`，该操作仍限定独立右视图。

## 样件和前提

样件为自建 10 × 6 × 3 mm 零件和第一角投影的单页 A4 图，图纸比例 2:1。输入取自早期 V21 独立只读归档，ZIP 的 SHA256 为 `661941893585c58366716f8c8cd5129cfb47172e8aa6340b52840e679de8fc19`。该次只读确认了保存件的父子关系。原创建轮次因夹具误读保存前的修改标志而失败，保留原结论。

| 文件 | SHA256 |
| --- | --- |
| v21-seed.SLDPRT | `1cf33f6c8f083b9df1313db46f3f3bedeb9d994cf34b0d884b12d588f2db34fd` |
| v21-front.SLDDRW | `6ada3095eb4e3c35612a3e51cdeba0806f83b65885c042a6e1977c837dc6278f` |

监督器提供两个独占、隐藏、空的 SOLIDWORKS 2025 SP5 实例，分阶段串行执行。每阶段传入已创建的绝对路径 `base`，脚本会在其下独占新建 `v21-follow`。所有输入须为本地普通单链接文件。回调 `record(**event)` 须立即持久化 JSON。脚本不启动、附着或退出 SOLIDWORKS，进程归属、超时、首次失败、清理和退出回执由监督器负责。

## 写入阶段

在第一个独占实例的 COM 所属线程执行。将 `scripts/ci` 加入专用验收进程的模块路径，此进程使用待测版本的 SWCLI。

```python
from verify_projected_follow import run_stage

writer = run_stage(app, source_model, source_drawing, base, record)
```

脚本只读打开零件副本，可写打开工程图副本。核对两视图实际引用本阶段零件的路径、模型与母视图的双向原生身份、比例、投影法、位置锁和编辑状态。只对前视图设一次 Position，重建后在两张视图上分别检查位置 X、轮廓左右边和变换数组第 10 项增加 0.001 m。其他坐标、方向和比例保持不变，比较容差为 1e-9。各自以原始量为基准，上视图的变换原点与视图中心可不同。移动前、重建后和保存后都重新枚举并核对两个原始对象。

仅对新图调用一次 Save3。检查保存前已修改、保存后干净、错误警告为零和图纸摘要已变化。关闭工程图后，仅在零件仍打开且身份吻合时关闭它。无丢弃、自动重试或额外回移。失败时保留现场交给监督器，不能用重跑覆盖失败证据。

## 公开 SDK 只读阶段

先核对第一阶段成功、文档清空、原件归档、进程正常退出且无强制清理。将 `writer` 结果原样传至新进程，使用新的 daemon、CAD、会话及任务目录。向 `read_stage` 传入首阶段生成的**移动后**文件，若从原件恢复到新路径，仍需逐字节一致。

```python
from pathlib import Path
from swcli.sdk import Client
from verify_projected_follow import read_stage

client = Client(endpoint=endpoint)
reader = read_stage(client, Path(writer["model_path"]), Path(writer["drawing_path"]),
                    new_base, writer, record)
```

读取阶段要求不同的 CAD PID，两份文件各复制一次，实际 resolved、只读、非查看模式，工程图两个视图均已解析。由 `client.drawing.projected_view.inspect` 复核原生引用、对齐及整组变换，要求与保存帧一致，并再次相对原始帧验证 1 mm 位移。只读观察不发创建票据。关闭后必须再次枚举为空，输入及只读副本的文件身份和摘要不变。

监督器另核对实际进程、原生调用记录及两阶段退出情况。写入属于私有原生验证，只有独立读回走公开 SDK。不能据此宣称公开移动、跨进程原对象身份、反向移动、第三角投影、CLI 或 MCP 已通过。两阶段均保留 `native_verified=false`。

## 便携检查

```sh
PYTHONPATH=src:.:tests python -B -m unittest test_projected_follow test_projected_view test_projected_view_runner test_drawing_view_move test_linked_drawing
```

测试使用模拟 CAD 和实际 SDK、请求校验、操作分派及文档注册表。覆盖同名替换、未跟随的轮廓或变换、错误引用路径、文件漂移、保存警告、同一 CAD 进程和自动释放零件等情况。早期九份原始 SDK 结果也已用当前合同离线核对。离线重放替换了请求 ID 和本地路径，移动前位置为合成值，无法证明实际移动。

## Windows x64 实测

SOLIDWORKS 2025 SP5，`6ef63b57`。私有原生写端将母视图 X 从 148.5 移到 149.5 mm。独立公开 SDK 读端在只读副本中复核，前视图与上视图的 X 均为 149.5 mm，Y 分别保持 130 和 80 mm。位置、轮廓、变换、比例、模型来源与母子身份检查均通过。图纸 SHA-256 为 `f656b89d8f4aecbc77a05b9fcc7a19c1257b6418b87182083686eaf2a317a6b1`。零件及初始样件未变。两轮 CAD 和任务及独立读端工作进程均自然退出 0。

### 修改源件深度

[公开 SDK 验收](../../scripts/ci/verify_projected_depth_sdk.py)在新副本上复用了上述图纸和源件。用 `feature.set-depth` 将凸台从 3 mm 改为 5 mm，保存零件。重开模型与图纸，强制重建图纸并保存，再由独立进程只读打开两份文件核对。测量记录覆盖整个流程，无法单独确定首次刷新的时刻。

| 2∶1 视图 | 初始轮廓 Y 范围 (mm) | 保存及独立重开 (mm) |
| --- | --- | --- |
| 前视 | 119.8 至 140.2 | 119.8 至 140.2 |
| 上视 | 72.8 至 87.2 | 68.8 至 87.2 |

上视图高度增加 4 mm，与源件增厚 2 mm 和图纸比例一致。两个视图 X 范围均为 135.3 至 163.7 mm，原生来源、投影父视图身份和坐标变换均通过核对。写入和独立重开阶段均正常退出。此项覆盖单张双视图图纸，未验证其他比例、标注重排或其他客户端。

实测产品 `55077a1d`，验收脚本 `29371e95`。独立重开后零件 SHA-256 为 `8c111e93e4458a5a4ca901096a650c5716cef5cf5ccd529dc443d252f824848c`，工程图为 `61cbd3a66e7aa292e7e89fc856cd714b27243b3714fe1c0f590488545f9b4ee5`，均与保存结果一致。
