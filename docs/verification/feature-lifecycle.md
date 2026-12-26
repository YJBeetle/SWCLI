# 单个零件特征的压缩、解除压缩和删除

开发分支操作为 `feature.lifecycle`。CLI、SDK 和 MCP 共享请求和回执检查。本页描述实现与待执行的原生验证，尚无 Windows 实测结论。

先在活动零件中使用 `feature list` 获取目标的短期 ID、`name` 和 `native_type`。圆角可用 `feature list --fillets`。示例中的变量来自本次列举及租约回执。

```sh
swcli feature lifecycle "$fid" --change suppress --expected-name "$name" --expected-type "$native_type" \
  --document "$did" --if-update-stamp "$stamp" --lease "$lease" --json
```

SDK 使用 `client.feature.lifecycle(feature_id=fid, change="suppress", expected_name=name, expected_type=native_type, document_id=did, expected_update_stamp=stamp, lease_id=lease)`。MCP 使用 `execute`，操作名为 `feature.lifecycle`，文档、更新戳、租约在外层。解除压缩传 `unsuppress`。删除传 `delete` 并明确提供 `--confirm-delete` 或 `confirm_delete=true`。每次变更后都要重新读取目标 ID 及更新戳。

## 限制与失败处理

- 仅支持 Windows SOLIDWORKS 2025 SP5 的当前可写单配置零件。无方程或设计表，无回退、活动草图、界面命令和选区。完整根特征健康检查上限为 1000 项。
- 支持特征列表可识别的凸台、拉伸切除、旋转、倒角、圆角及圆周阵列。按已注册原生对象核对树内身份，名称和类型仅作附加条件。检查直接父子依赖，拒绝压缩的父项、有下游依赖的特征及被吸收的目标。删除仅针对未压缩且没有吸收子项的特征，不启用级联标志。检查范围限定在本零件，未证实外部装配或工程图引用安全。
- 写后重建并重新枚举，要求其余特征身份、顺序、类型、名称及压缩状态保持不变。删除前复核唯一自有选择，选区无法证明归属时停止并保留。查看 `mutation` 和 `cleanup_errors`，原生写入一经尝试即撤销旧特征、草图、尺寸与拓扑引用。出现异常可能已改变模型，不自动重试、撤销或保存。
- `scripts/ci/verify_lifecycle_130.py` 用独立宿主分别调用 `run("write", endpoint, base, record)` 和 `run("read", endpoint, base, record)`。写阶段从空目录创建长方体和圆角，验证父特征拒绝、压缩和解除、过期 ID 拒绝、删除与体积，显式保存 `lifecycle.SLDPRT`。读阶段传入该文件的同字节副本，只读重开核对特征清单和体积。两阶段核对记录中的摘要及不同宿主 PID。该脚本仅覆盖公开 SDK 的一个圆角场景。
