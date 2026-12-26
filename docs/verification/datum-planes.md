# 有符号偏置、翻转和中面

开发版支持在当前激活的单配置零件中列举基准面，创建偏置面或中面，修改末端偏置的距离与方向。原有 [Top 固定偏置](../design/reference-planes-p7.md)的检查和保存件引用不变。

## 调用

调用者先取得文档 ID 和更新戳。写入另需本会话的租约。如已持有租约，列举时也传入同一租约。每次都从成功回执更新戳，失败后重新读取状态。以下各命令中的 `$stamp` 指该次调用前的最新值。

```sh
swcli plane list --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
swcli plane create --base-id "$right" --signed-offset-mm -17 \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
swcli plane set-offset "$plane" --base-id "$right" --expected-offset-mm -17 --signed-offset-mm 23 \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
swcli plane create --base-id "$right" --second-id "$plane" \
  --document "$doc" --if-update-stamp "$stamp" --lease "$lease" --json
```

SDK 对应 `client.plane.list`、`create`、`set_offset`。MCP 通过 `execute` 调用 `plane.list`、`plane.create` 和 `plane.set-offset`。字段用下划线，编辑目标传 `feature_id`。创建后取 `plane.feature_id`，重开后重新列举。标准面按原生特征与坐标系识别，名称只用于展示。

- `plane_to_model` 的第 7–9 个数是法向，第 10–12 个是原点的米制坐标。距离按第一个引用面的法向投影，输入、回执用毫米。变号会把偏置移到另一侧，不要求新面的法向反向。
- 创建时只能选一个有符号距离或一个平行、不重合的第二面。偏置绝对值在 0.00001 到 100000 mm 内。中面相对首面的距离为两面有符号距离的一半。
- 写入仅接受 SOLIDWORKS 2025 SP5、空选区、可写、空闲且没有特征错误或警告的活动零件。每个零件至多 128 个基准面，拒绝已压缩或回退的面。编辑要求原始偏置和基面吻合，无子特征、冻结、方程及设计表。创建依赖于该偏置的中面后，原偏置不再能通过此入口修改。
- 列举不进入选择访问。写入后重新核验约束、引用及实际位置，选择访问可能推进更新戳。收到 `mutation.may_have_changed` 时不得自动重发。没有自动保存、回滚或扩大编辑范围。

## 验证记录

SOLIDWORKS 33.5.0 私有宿主已观察右视面负偏置 17 mm、原位翻至正偏置 23 mm 和中面 11.5 mm。约束数组依次为 `[264,0,0]`、`[8,0,0]`、`[128,128,0]`。三组引用的双向身份均相同。此观察没有保存。公开 SDK 的写入与重开脚本见 [verify_planes_130.py](../../scripts/ci/verify_planes_130.py)。

### 公开 SDK 保存与独立重开

Windows 33.5.0 上以 `6f312d77` 运行。写入进程用右视面建立 −17 mm 偏置，在同一特征上翻转至 +23 mm，再与右视面构造 11.5 mm 中面。分别拒绝不平行基面、预期旧值 −19 mm 和已有下游中面的偏置修改，三次拒绝均未尝试写入。显式另存错误和警告均为零。

独立只读重开后，三张标准面和两张新基准面的数量、两张新增面的名称和完整变换、文件摘要均与写入时相符。两个进程的 CAD、worker 和任务都正常退出，关闭后文档数均为零。本次证据针对 SDK，CLI 和 MCP 的原生路径未单独执行。

| 对象 | SHA-256 |
| --- | --- |
| 保存零件 | `ccb0a6961f1b19c6373f36c0b53f1ead8506edd387c3c9261c815c6a4efe62d6` |
| 写入归档 `planesw1661` | `f7a20c659c08d2ac44f4c75bd432a8779746af407aaab0396d1f5cfd1c1f1ac7` |
| 重开归档 `planesr1662` | `ad9b68aecb2f3ea2949443a4fd37a1873f668b01ec1e12d657030b8f8e1f62bd` |

旧轮次 `planesw1641` 在列举阶段遇到租约冲突，未创建基准面。原始错误被协议校验遮住，清理时强制结束了测试专用进程。修正版在进入原生处理前返回冲突，持租约列举时传入对应凭据。
