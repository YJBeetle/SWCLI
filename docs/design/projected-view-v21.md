# V21 · 既有前视图增量创建对齐上视图（产品候选）

2026-12-14。基线 `bfa9cc751798550769ff2d7ce00f8577a193b92a`。这是可执行候选，不是原生通过记录；`native_verified` 固定为 `false`。未运行 CAD、未派发原生、未修改工作流、未合入 main、未发布。Codex 负责原生调度、复核整合和唯一清理。

## 实现与入口

- 合同：[projected_view.py](../../src/swcli/projected_view.py)。公开操作 `drawing.projected-view.inspect` 和 `drawing.projected-view.create`。
- 原生：[windows_projected_view.py](../../src/swcli/hosts/windows_projected_view.py)。只调用一次 `CreateUnfoldedViewAt3(x,y,0,False)`，不创建独立 Top，不删除/重建原前视，不写比例、不补对齐。
- 票据：[projected_view_operations.py](../../src/swcli/daemon/projected_view_operations.py)。保存在具体 DocumentEntry 内，独立于原右视图和生成件配方；文档移除后自然失去该入口。
- CLI：`swcli drawing projected-view inspect SOURCE --document DRAWING --if-update-stamp STAMP --lease LEASE --json`。从结果取 `sheet`、`parent_view`、`snapshot_id`，再调用同组 `create` 并追加 `--sheet SHEET --parent-view FRONT --snapshot-id TOKEN`。
- Python SDK：`client.drawing.projected_view.inspect(source_document_id=..., document_id=..., expected_update_stamp=..., lease_id=...)`；`create` 再加上述三项票据字段。方法与类型由 `scripts/dev/generate-sdk.py` 生成，不手编生成文件。
- MCP：现有通用 `execute`，operation 使用上述准确名称，parameters 同 SDK，显式传入文档、戳、租约。没有增加专用工具名。
- 三入口都校验响应的请求、会话、文档、源和票据绑定；畸形或串单回执不能报成功，客户端标记结果未知，不自动重试。

## 首片收敛范围

1. daemon 自己拥有的隐藏 Windows worker；候选限定 SOLIDWORKS revision `33.5.0`。这只是准入限制，**不是该版本 V21 已通过校准**。
2. 仅两个已打开对象：实际只读、已保存、干净、无需重建的零件，与已保存、resolved、当前激活的单页工程图。必须显式文档 ID、当前原生戳、有效租约；源不能被其他会话租用。
3. 单页横向 A4 `[6,13,2,1,firstAngle,.297,.210,flag]`，2:1，空白 sheet format、无 TitleBlock/OLE/注解/表格/图片/块/模板几何。文件需本地、非软链/重解析、单硬链接、非空且不超过复用指纹器的 8 MiB 上限。
4. 已有一个独立 **Named Type=7** 标准前视（单位旋转），跟随图纸比例，`GetBaseView=NULL`、对齐0、依赖0、未锁位置。1213 合同允许表达 Standard Type=6，本候选主动拒绝6；不把合成覆盖当成原生授权。
5. 目标 X 等于母视 X，Y 按图纸投影法固定相差 0.05 米：第一角在下、第三角在上。没有开放任意坐标、角度、比例或其他方向。母视和子视轮廓需在 10 mm 纸边距内，垂直不交叠。
6. 不声称可在写前从任意模型预测子视轮廓。写后越界/交叠仍为失败并保留 `may_have_changed=true`，不会删除子视来伪造零写入。应使用已核小尺寸非对称隔离夹具。

## 身份、选择、一次性与失败

- 检查两次原生快照，双向 `ISldWorks.IsSame` 严格为整数1；布尔 True、枚举2、仅同名/同形/同坐标均拒绝。母子分类按标准旋转，不按数组顺序和显示名。
- inspect 只有“干净可写且 front-only”才发 `pv-` 前缀随机票据，有效120秒。绑定会话、drawing/source ID、租约、戳、源状态、两文件完整指纹、精确 drawing/source/sheet/front 原生对象和快照。新 inspect（包括失败）使旧票据失效。
- create 消费匹配票据后检查实时上下文与文件；选择母视使用非追加 `DRAWINGVIEW`、mark0，回读数目1/type12/mark0和双向母视身份，再检查快照与租约/时限。
- 原生创建前设置 `attempted=true, may_have_changed=true`。null、异常、重建/枚举/回执登记失败不会再次创建；`native_succeeded=true` 仅表示拿到非空返回，不代表完整验收。
- 一旦尝试选择，该 DocumentEntry 的创建机会关闭；不能靠再次 inspect 取得新票据重试。此项是**本 worker 内防重试**，不是跨进程持久拒绝登记。失败后由监督者复核现场，禁止重开原失败件自动重试。
- 只撤销本次确知的母视/返回子视选择，且至多一个、type12、mark0、双向身份可靠；未知选择原样保留，不使用 ClearSelection2。首错与 cleanup_errors 分开保存。
- 成功后要求母视对象和全部几何不变，仅对齐变1、依赖变1；新增子视必须 Type=4、base双向指向原母视、对齐2、依赖0、跟随父比例，标准上视旋转 `[1,0,0,0,0,1,0,-1,0]`；返回 child 与重新枚举 child 双向同一。
- GetAlignment 的1/2是“有对齐子视图/与母视对齐”，不是水平/垂直。方向另外检查投影法、矩阵和坐标。
- 产品不保存、不关闭、不移动母视，不改变源。只读 reopen 可重新读取相同受限关系，但不发写票。重复票据、跨源/会话/租约、文件漂移、原生同名替换均拒绝。

## Windows 专项入口（本轮未运行）

[verify-projected-view-public.py](../../scripts/ci/verify-projected-view-public.py) 是真实公开路径阶段执行器，不是合成判据。它**不启动/附着/停止 CAD 或 daemon**；由 Codex 先分配隔离 worker、夹具、显式 ID 和租约。仅 Windows 64位 Python 接受执行，必须 `--ack-isolated-native`。

每种投影法分别使用 CLI、SDK、MCP，至少6格独立夹具；选择的 surface 负责 inspect/create，保存支撑操作使用 SDK。writer 对明确提供的隔离工程图调用 document.save 原地保存，不碰源零件。不要把用户原图路径直接传入。

```text
python -B scripts/ci/verify-projected-view-public.py --phase writer --surface cli --projection third-angle --endpoint ENDPOINT --session WRITER_SESSION --document DRAWING_ID --source-document SOURCE_ID --stamp STAMP --lease LEASE --source-path C:\V21\source.SLDPRT --drawing-path C:\V21\isolated.SLDDRW --output C:\V21\writer.json --product-sha PRODUCT_SHA40 --wheel-sha256 WHEEL_SHA256 --ack-isolated-native
```

writer 执行两次 inspect、旧票零写拒绝、一次 create、重复票零写拒绝、save、保存后关系读取和源文件摘要不变检查。输出文件独占新建，首错、调用意图、完整响应和输出不覆盖旧证据；超时不重试。

监督者核对保存原件，真关闭并枚举消失，收集 writer/CAD/daemon 自然退出码后，在**新进程、新daemon、新CAD**先开只读源再开实际只读/resolved工程图，获得新 ID/租约；运行 `--phase reader --writer-report C:\V21\writer.json`，其他参数用新 reader 上下文，输出改为新文件。reader 核摘要、关系、实际只读、旧票拒绝以及读取后文件不变。

阶段脚本不能认证 supervisor 是否真的更换了 CAD/daemon；不同 runner PID/session只是附加一致性检查。成功仅 `phase_completed=true`，永远 `native_verified=false`。脚本保留以下待决项，不能替代独立复核：

- 精确 wheel/产品/验收 SHA、实际 Python/CAD架构与 revision、已核夹具/模板摘要和可追溯原始 trace。
- 选择和创建真实 COM 封送、默认父比例继承、自动选择残留，未知返回严格失败，不加“兼容”truthy转换。
- 在另获原生授权的夹具上，只写母视 Position X+1 mm再恢复；核父/子 Position、Outline、Transform 联动，母setter2次/子0次。当前旧 `drawing view move` 仍拒绝有依赖视图，不能当作该见证入口。
- 真实保存、关闭枚举、新CAD/daemon重开、源/图实际只读、自然退出与未强退。阶段报告不证明这些外部生命周期事实。
- 原生负控：独立同形 Top、错母视/同名替换、断开对齐、第一/第三角方向反置、脏源/编辑/选择/租约戳漂移、未知类型与比例、创建null/异常、重建/选择恢复失败。失败后不得自动删视图或强退掩盖。

## 本地复跑与证据边界

```text
PYTHONPATH=src:tests python -B -m unittest test_projected_view test_projected_view_runner -v
PYTHONPATH=src:tests python -B -m unittest discover -s tests
python -B scripts/dev/generate-sdk.py --check
python -IB scripts/ci/verify-sdk-types.py
```

测试使用真实产品 handler/DocumentRegistry/合同与模拟 COM，覆盖正向第一/第三角、三公开入口、拒绝路径与失败边界；阶段脚本另有便携控制测试。本地通过、普通 CI 通过或模拟只读重开都不计原生通过，不增加菜单覆盖。

官方 API 依据（不是本候选的运行证据）：

- [CreateUnfoldedViewAt3](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IDrawingDoc~CreateUnfoldedViewAt3.html)
- [官方选择/创建示例](https://help.solidworks.com/2025/english/api/sldworksapi/Create_Unfolded_View_Example_VB.htm)
- [GetBaseView](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IView~GetBaseView.html)、[IsSame](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.ISldWorks~IsSame.html)
- [GetAlignment](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IView~GetAlignment.html)、[UseParentScale](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IView~UseParentScale.html)

公共文件只增加必要注册、入口、回执校验和安全原始枚举 trace 白名单。可按独立模块先整合，再重跑 SDK 生成器解决同批注册冲突。原独立右视图模块、工作流、主仓及父仓指针均不修改。
