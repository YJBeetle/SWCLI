# 从保存件重新发现并驱动安装耳四孔

已通过两个独立 Windows 宿主的公开 SDK 验证。[场景入口](../../scripts/ci/verify_hub_pitch_reopen_sdk.py)只使用公开 Python SDK 操作 SOLIDWORKS。依赖同目录的 verify_hub_pitch_sdk.py、verify_hub_sdk.py 和 verify_grid_sdk.py。

固定输入为[原四孔安装耳场景](hub-pitch-sdk.md)的 hublug0503/lug.SLDPRT，SHA-256 为 `6e1c34b79fc99734f76866dbc445c317eda5d297f893e3d1135274eb28bb4f6c`。写入阶段必须提供原件 source 和尚不存在的绝对路径 path。脚本从原件创建副本，只打开副本。以两个空闲的专用 daemon 和独立 SOLIDWORKS 进程分阶段运行，第一轮完整退出并核实清场后再启动第二轮。

```python
from verify_hub_pitch_reopen_sdk import SOURCE, run_stage

saved = run_stage(writer, path, SOURCE, record, source=source)
# 由监督程序保存 saved，待第一轮清场后传给独立 reader。
verified = run_stage(reader, path, saved, record)
```

writer 和 reader 为各自的 SDK Client，path、source 为 pathlib.Path，record 接收 `sdk=reply.raw`。也可以直接调用脚本，写入时传 `--endpoint $writer --source $source $path`，读回时传 `--endpoint $reader --read-sha256 $saved $path`。直接调用只打印最终摘要。需完整证据时由监督程序调用 run_stage 并归档原始回执、实际进程身份、退出码和强制清理情况。

- 每次打开均重新列举、检查草图，要求唯一被吸收的八段草图，按四孔圆心和半径取得当前左下孔引用。无需依赖语言、枚举顺序或上一宿主的 ID。
- 先复核孔距 4 × 3 mm、Ø2 mm 与合并几何。用一次 `sketch.set_grid` 请求先缩径再改横纵孔距并分别恢复中心。核对五项驱动、(15, 3) mm 中心和新戳下的四孔，要求体积增加量与 2.88π mm³ 相差小于 0.00001 mm³。
- 编辑后、独立只读重开时复用原场景的 6 × 4 mm、Ø1.6 mm 核验，包含单体、暴露顶面、孔壁、轴向净距、沉孔台阶、交叉孔、倒角和健康状态。源文件与保存件分别检查摘要。原生写入失败不重试、不自动放弃文档。
- 只验证这份合成件的既有驱动，未覆盖绕轴分布、持续对称约束、任意现有件或 CLI/MCP。最终只读阶段检查草图几何与实体，未单独读回全部关系图。

离线可用 `PYTHONPATH=src:tests python -m unittest test_hub_pitch_reopen_sdk test_hub_pitch_sdk test_grid_sdk test_hub_sdk test_hole_pitch test_dimension_pitch test_linked_diameter test_set_grid test_set_pitch` 检查。新增场景模拟回执并执行真实 SDK 请求预检，覆盖缩径顺序、输入摘要、拒绝覆盖、歧义草图、写超时、体积不符、保存后仍脏和独立只读路径。

## 实测结果

在 lugedit0511 中以新引用改距，体积从 2209.593649 增至 2218.641436 mm³，增量与四个孔缩径产生的 2.88π mm³ 一致。保存后 SHA-256 为 `691b36f1e8021b60ff6ee91b3582298653b5393c81bb9db4a1e558d5f636a8fe`。lugeditread0511 独立只读重开后体积不变，33 个特征无诊断问题，文件摘要不变。两阶段 CAD、daemon 工作进程及任务均自然退出 0。尚未在 CLI 或 MCP 上实跑该场景。
