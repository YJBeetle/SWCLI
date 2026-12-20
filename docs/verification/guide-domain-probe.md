# 放样引导线起点延伸试验

基线为 b4878977，分支为 `codex/curve-domain-050`。已在独立 Windows 宿主上验证合成件。公开 `document.set-curve` 继续拒绝负参数与带后续放样的区间裁剪。下面的私有入口只在独占的测试宿主内调用，没有注册到产品。

## 原生入口

沿用 [ring02 合成样件](parametric-edits.md#放样引导线的截面连接保护)，取保存后的 SLDPRT，SHA-256 为 `2cf089d092cbcfb68aa6362f49ade83df4dc5ebe11a158d8496656d0a72766b6`。不要使用后来将 bulge 改为 1 的版本。若没有匹配原件，应停止并登记缺失。不要改用客户文件。

在 Windows 独立监督任务中，将样件按字节复制到新的工作目录，使用本轮新建并留柄的隐藏 CAD 只打开副本，核实 resolved、可写、无编辑和选择。工作进程须加载本次提交的 swcli 及 `scripts/diagnostics`，在持有该 CAD 的 STA 内调用。以下示例需要监督方提供 `app`、留柄核实的 `pid`、原件路径 `source` 和新副本路径 `copy`。若宿主已有注册表，直接使用原注册表和租约，勿另建注册表覆盖所有权。

```python
from swcli.daemon.documents import DocumentRegistry
from swcli.daemon.operations import OperationContext
from swcli.hosts.windows_documents import diagnose_active_windows_document
from guide_domain import run

session = "ring02-domain"
registry = DocumentRegistry(app)  # 仅用于独占且无现有注册表的直连测试宿主
item, = registry.list(session_id=session)["documents"]
entry = registry.resolve(item["document_id"], session_id=session)
lease = registry.acquire_lease(entry, session_id=session, ttl_seconds=180)
snapshot = diagnose_active_windows_document(
    app=app, document=entry.document, parametric=True)["parametric"]
guide = snapshot["features"][-4]
curve, = guide["equation_curves"]
context = OperationContext(
    app=app, operation="private.guide-domain", documents=registry, session_id=session,
    document_id=entry.document_id, lease_id=lease["lease_id"], entry=entry,
    expected_update_stamp=snapshot["update_stamp"])
report = run(context, source=source, copy=copy, pid=pid,
             configuration=snapshot["configuration"], sketch=guide["name"],
             segment_id=curve["segment_id"])
```

一次任务仅调用一次。将 report、原生 trace、两份文件的前后 SHA-256 和进程实际退出记录分别归档。探针只调用一次原位 setter 和一次强制重建，不保存。起点从 0 延到 −0.01，终点为 1，保持 XYZ、未锁定状态和方程序列。以原生曲线 Evaluate2 的 Y 坐标恢复 t，在原生参数 u 上二分，核对原 t=0 和 1 处各自唯一相交的圆截面及三个中间点。原 t=0 须在新参数域内部。校验阈值为 1e-9 m。

## 状态和清场

- 成功需 `ok=true`、`stage=complete`、无清理错误、两个完成项，副本仅内存变脏，磁盘两文件不变。归档后由监督方核实身份和租约，丢弃本轮副本的未保存修改，释放租约并正常关闭自有宿主。
- 失败保留首错及所在阶段。进入选择前即保守标记 `attempted` 和 `may_have_changed`。写入路径沿用宿主的 finally 逻辑退出自有草图并清选择。若可能已写，额外尝试读取当前状态，无法确认时保留清理错误。不得重试写、保存、覆盖原件或把失败解释成已回滚。由监督方按原持柄流程收回本轮资源。身份不明时停止文档操作，单列强制终止和实际退出。
- `native_acceptance=false` 始终保留。仅核同会话段 ID、特征 ID、父引用双向身份及有限采样。不证明持久引用、实际选择作用范围、20 个阵列面的偏差、保存独立重开或三入口通过。后续应另行验证这些项目，再评估公开合同。

离线运行 `PYTHONPATH=src:tests python -m unittest test_guide_domain_probe test_parametric_edits test_equation_guides test_parametric_diagnostics`。

## 单次原生结果

domain0501 在隐藏的 SOLIDWORKS 2025 SP5 进程中对新副本调用一次 `SetEquationParameters2` 和一次 `ForceRebuild3`。更新戳 225 → 254，延伸后起点为 (2.6798, −0.3, 0) mm，原 t=0 截面在原生曲线内部 u≈0.00990099。两截面、三个中间点、父引用及诊断核验通过。未保存，原件及副本磁盘摘要不变，CAD 与任务正常退出。归档 SHA-256 为 `36b1015d18f3f6ceb6915aac0cee77699fc14ca84edc339abf6951f390940b7e`。记录来自探针回执，未另录逐调用 trace。
