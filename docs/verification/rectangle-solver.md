# 几何约束与矩形驱动状态

2026-12-16，winWorkspace，SOLIDWORKS 2025 SP5。复用[右下角固定的 11 × 8 mm 零件](linked-guards.md)，每次使用新进程和独立副本。未设置 DrivenState、ReadOnly 或全局选项，没有方程。关闭时舍弃副本修改，输入文件摘要一致。四轮关闭时文档数为零，CAD 与计划任务均退出 0。

| 输入 | 新增几何关系 | 草图状态 | 宽、高驱动状态 | 观察终点 |
| --- | --- | --- | --- | --- |
| 11 × 8 | 底边和左边等长 | 3 → 4 | 2、2 不变 | 草图编辑中 |
| 8 × 8 | 底边和左边等长 | 3 → 4 | 2、2 不变 | 草图编辑中 |
| 8 × 8 | 底边和左边等长 | 3 → 4 | 2、2 不变 | 退出草图后检查两种拒绝 |
| 12 × 8 | 再固定左上角点 | 3 → 4 | 2、2 不变 | 退出草图后检查两种拒绝 |

装机类型库中，尺寸状态 2 为驱动，1 为从动。草图求解状态使用另一组枚举，2 为欠定义、3 为完全定义、4 为过定义。四轮都只有一次 AddRelation，原生关系数从 9 变为 10。按同一草图的实体类型与局部 ID 核对新增关系，过定义关系计数均大于零。编辑期间加约束没有推进更新戳。即使两个边长原本相等，也没有观察到自动切换。该结论仅限本样件及当前安装设置，未验证新建冗余尺寸时交互提示的行为。

后两轮用公开操作处理器先改变宽度，专用程序加入几何约束后退出草图。此时重新调用带目标的 `dimension.discover-rectangle` 和使用原高度 ID 的 `dimension.set`。两者都以 `DimensionVerificationFailed` 拒绝，未发布新尺寸 ID，更新戳保持 168，两次请求的原生记录均无 SetSystemValue3 或 EditRebuild3。只读发现仍允许检查异常状态。写入后才发现无效状态时，保留可能已修改标志，不自动重试。现场没有触发写后异常，使用便携测试覆盖该分支。

## 复核

在仓库根执行 `PYTHONPATH=src python scripts/ci/check_rectangle_solver.py <归档目录>`。该脚本只读取 ZIP。两组早期观察和两组带拒绝检查的原件均保留。

| 私有原件 | SHA-256 |
| --- | --- |
| linkedguardfixed01.zip | 12aeaa5a6ddf170aab515460e814339ddc3a7a848af3c4a8121e8de8cd8234b5 |
| linkedguardgeometric01.zip | 8170919c4eb97fe741ac958d1ed16fc465e09b57d73663bf4565d834c2996c39 |
| linkedguardsolve01.zip | 3aa6a2e95587809139dfc08f321446782a160deb6fa67001ce131b08ceba5838 |
| linkedguardsquare01.zip | 86307d036c4dcd778c85d000a854708645008827c844c6ce98e4b1e85b53f8b4 |

## 新增冗余尺寸和删除等长约束

在 winWorkspace 的两个独立 SOLIDWORKS 进程中分别打开同一样件的副本。两个进程均自然退出 0，未保存副本，文件摘要未变。以下草图操作由专项程序执行，不新增公开的约束删除接口。

- 在 11×8 mm 矩形的底边再次调用一次 AddHorizontalDimension2。临时关闭输入数值和过定义询问，保持默认从动选项开启、强制添加从动尺寸选项关闭。两个提示均已恢复并回读。没有设置 DrivenState。新增 D3 为 11 mm，DrivenState 为 1，ReadOnly 为 false。退出草图后仍为从动。D1、D2 均保持驱动，求解状态保持 3，轮廓不变。不能只用 ReadOnly 判断尺寸可写性，也不能推断交互弹窗下用户的选择。
- 用 dimension.set 固定右边将宽度改为 8 mm。底边和左边加入等长约束后状态由 3 变 4，删除刚加入的那条约束后恢复 3，关系数由 9 到 10 再回到 9。退出草图，重新执行 dimension.discover-rectangle，使用新返回的高度 ID 固定底边改高至 9 mm。重建成功，边界为 [-3, -3, 5, 6] mm，求解状态仍为 3。

运行 `PYTHONPATH=src python scripts/ci/check_rectangle_solver.py <前四份归档目录> <本次两份归档目录>` 可一起复核。

| 私有原件 | SHA-256 |
| --- | --- |
| linkedguardduplicate01.zip | 98d6c038fd614df8c939b7ba6db1dd1ba71357c055d1d4d879d79da8706e2681 |
| linkedguardrestore01.zip | 2cc02b87e79b4b725ce6237467712d61c040000f097a90c547a9f86e3cc7d733 |

## 保存重开和分步编辑恢复

2026-12-16 在 winWorkspace 用同一固定右下角样件的独立副本验证。重复标注后另存，原宽高仍为驱动，新增 11 mm 标注仍为从动。另一份副本删除等长约束后，从 8×8 依次改到 8×9、12×9 和 12×10 mm。两份保存件均由独立于写入进程的新进程只读重开，尺寸名称、值、驱动状态和边界匹配写入记录，求解状态均为 3。

另一次在 11×8 mm 样件上先改宽到 12 mm，再由夹具锁定高度。改高请求返回 DimensionNotDriving，未执行设置或重建，第一步结果保留。夹具解锁后重新预检，再用新返回的高度 ID 改到 9 mm。此轮不保存。以上验证顺序执行和显式恢复，没有自动回滚、自动解锁或自动重试。

执行 `PYTHONPATH=src python scripts/ci/check_rectangle_persistence.py <归档目录>`。四轮业务和进程均正常结束。原件仅保留在私有目录。

| ZIP 文件名（省略 linkedguard 前缀） | SHA-256 |
| --- | --- |
| dupsave01.zip | 1537a9898912e26eabf0dfe6e9c5e991cedda29b35c059d73f8a8c83ed563f3c |
| seriespersist01.zip | 227857144a15834b637e0dd328ed76ebf8341ff7b99810213eb7eeeb6bb345b1 |
| readpersist01.zip | 0515365f4160b520ac073594b50bc75a7b3f2b9cac83697bd293fb1e15b74def |
| resume01.zip | e1add316c7532792c2acd9e9a3ac22e57a31e2f1ea567138e8bbc8bf0943f822 |
