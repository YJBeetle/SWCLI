# X24 固定偏心组件位姿候选

## 状态与范围

2026-12-14，基于 `bfa9cc751798550769ff2d7ce00f8577a193b92a`，候选分支 `codex/astra-x24-1214`。
2026-12-15，a2633fc0 在原生 Windows x64 工作站通过 SDK 单次移动、保存及独立进程只读重开。两组件的姿态矩阵与空配合检查通过，保存件摘要不变，两轮自然退出 0。五点核验在运行时执行，未单独留存五个原始点值。后续[独立宿主复核](../verification/pose-eccentric.md#移动前的组件引用与重开后的五点)已验证两个原始引用、交换拒绝和重开后的五点。CLI 和 MCP 仍待测。

本次只扩展新生成双圆柱样件的一个确定性运动。保留旧默认 `axial-z-v1`、旧结果字段及原生成路线。新增 `eccentric-x-v1` 不接受任意矩阵、轴、支点、角度或调用者自报的生成证明。

与 1213 X24 离线主例的区别：本候选初始基为单位基、原点为 `(0,0,25)` mm；**不接受**离线主例的初始 Z 预旋转及 `(10,20,30)` mm 原点，也不实现斜轴样例。外来件、未知配置/姿态、任意装配或预旋转输入仍严格拒绝。先保留现有生成身份链，避免为复用数学正例而开放未经验证的初始姿态写入。

## 运动合同

在根装配坐标系：绕通过 `(0,10,30)` mm 的 X 轴右手旋转 `+90°`，**随后**平移 `(1,2,3)` mm。轴线既不通过根原点，也不通过组件初始原点。

SOLIDWORKS Transform2 前九项按行存储基向量，平移槽 9–11 为米，尾部必须精确为 `[1,0,0,0]`。

- 初始原点：`(0,0,25)` mm；初始基：单位阵。
- 目标原点：`(1,17,23)` mm。
- 目标基：`[[1,0,0],[0,0,1],[0,-1,0]]`。
- 目标数组：`[1,0,0,0,0,1,0,-1,0,0.001,0.017,0.023,1,0,0,0]`。
- 反序目标原点为 `(1,12,22)` mm。它仍是合法刚体，但不是请求的运动，必须拒绝。
- 误绕根原点为 `(1,-23,3)` mm；误绕组件原点为 `(1,2,28)` mm；两者也不能仅靠正交或行列式判断。

五个非对称局部见证点及手算目标（毫米）：

| 局部点 | 目标根坐标 |
| --- | --- |
| (0,0,0) | (1,17,23) |
| (7,0,0) | (8,17,23) |
| (0,3,0) | (1,17,26) |
| (0,0,11) | (1,6,23) |
| (2,3,5) | (3,12,26) |

首四点非共面。目标点采用独立显式方程 `(x+1,17-z,23+y)`，不是拿候选矩阵自己乘出期望后自证。矩阵/米制点分量绝对容差为 `1e-10`，无相对容差；即点分量 `1e-7` mm。比例及保留槽精确检查。

## 公开入口

生成前提沿用 [固定公开路线](../verification/component-transform-preview.md)：同一会话/worker 新建半径 4 mm、深 10 mm 的 front 圆柱，保存关闭后 resolved/read-only 打开源件；新建装配，在 z=0/30 mm 插入两个实例，保存；获得实际文档 ID、更新戳和独占租约。产品只认可被动生成记录，不认可同名同形外来文件。

CLI 两次都必须指定同一 profile；省略 profile 代表旧默认，不自动从票据猜测：

```sh
swcli --session x24 assembly pose preview --target cylinder-2 --profile eccentric-x-v1 --document d-abcdef --if-update-stamp 7 --lease l-abcdefabcdef --json
swcli --session x24 assembly pose move --target cylinder-2 --profile eccentric-x-v1 --snapshot-id pm-<preview返回的64位hex> --document d-abcdef --if-update-stamp 7 --lease l-abcdefabcdef --json
```

其中 ID、戳和票据必须替换为实际返回值，示例不构成可重用授权。

Python SDK：

```python
preview = client.assembly.pose.preview(target=target, profile="eccentric-x-v1", **context)
moved = client.assembly.pose.move(target=target, profile="eccentric-x-v1",
                                 snapshot_id=preview.result["snapshot_id"], **context)
```

MCP `execute`：operation 为 `assembly.pose.preview`/`assembly.pose.move`，parameters 添加 `profile="eccentric-x-v1"`；move 另含 snapshot_id。document_id / expected_update_stamp / lease_id 属于请求上下文。能力发现与 SDK 类型均由 operation/result schema 同源生成。

偏心结果 scope 为 `generated-cylinder-pair-eccentric-x-v1`，包含明确 motion 对象（profile/frame/order/axis_root/pivot_root_mm/angle_deg/translation_root_mm），**不包含**旧 `root_z_deg_about_instance_origin`。三入口把 scope 绑定到提交的 profile，拒绝错配的成功回复、错误目标矩阵或伪造运动声明；不明响应保留 outcome_unknown，不重试。

## 写入与拒绝边界

- 必须是隐藏、归 daemon 所有、版本 `33.5.0` 的隔离 worker，恰好两个文档；源件只读，装配已保存、干净、活动；所有既有几何、身份、配置、配合、选择/编辑、文件指纹守卫保留。
- profile 名和目标矩阵均进入票据绑定。旧/新 profile 不互相授权；错配票据不消耗当前正确票据；120 秒到期、换租约、旧戳、重复写仍拒绝。
- 工厂调用前检查刚体、非镜像与尾槽；`CreateTransform` 后完整读回，并用原生 `MathPoint.MultiplyTransform` 检查五点。**不调用**尚未校准的 `CreateTransformRotateAxis` / `Multiply` 组合 API，也不依赖工厂修复输入。
- 单次 Transform2 setter 前消费授权。setter 一开始即 `attempted=may_have_changed=true`；即时矩阵和五点不一致、重建失败、重建后漂移或身份变化保留首错，禁止发布已验证位姿，禁止自动回滚/重试。即时与重建后均核矩阵和五点。
- move 不保存。保存及独立只读重开由专项负责，原生全链未验之前不能将便携测试当作原生证据。

## 文件与整合

- 独立数学/合同模块：`src/swcli/assembly_pose_profiles.py`。
- 最小接入：`assembly_pose.py`、daemon/host 两个现有 pose 模块、CLI 参数与 operation schema。
- 生成文件：`src/swcli/sdk/_generated.py`、`models.py`，只用 `scripts/dev/generate-sdk.py` 生成；整合其他候选时应统一重新生成。
- 负控与三入口：`tests/test_assembly_pose_eccentric.py`。
- Windows 连接型专项及其静态/模拟测试：`scripts/ci/verify-pose-eccentric.py`、`tests/test_pose_eccentric_runner.py`。
- 原生执行及证据缺口见 [Windows X24 专项](../verification/pose-eccentric.md)。未修改工作流、AGENTS 或菜单计数。
