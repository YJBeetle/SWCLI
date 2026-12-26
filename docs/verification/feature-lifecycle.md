# 单个零件特征的压缩、解除压缩和删除

开发分支操作为 `feature.lifecycle`。CLI、SDK 和 MCP 共享请求和回执检查。公开 SDK 已在 Windows SOLIDWORKS 2025 SP5 上验证单边圆角的三种变更，并在独立宿主重开删除后的保存件。CLI 和 MCP 仅有离线转发测试。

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

## Windows SDK 验证记录

在 SOLIDWORKS 33.5.0 中自建 40 × 30 × 10 mm 的长方体，在一条长 10 mm 的边上创建半径 2 mm 的圆角。以下数值来自公开 SDK 回执，体积按小数点后六位显示，各次测量均为单实体。

| 构建 156 的操作 | 更新戳 | 结果 | 体积（mm³） |
| --- | --- | --- | ---: |
| 创建圆角后尝试压缩父凸台 | 148 | 列出依赖项“圆角1”，拒绝写入 | 11991.415927 |
| 压缩圆角 | 149 | active → suppressed | 12000.000000 |
| 解除压缩 | 151 | suppressed → active | 11991.415927 |
| 显式删除圆角 | 154 | active → deleted | 12000.000000 |

首行体积在父项拒绝前测得。三次圆角操作均返回原生成功、重建成功和旧 ID 已撤销，清理错误为空。压缩和解除压缩后各使用上一步旧特征 ID 请求一次反向操作，两次都收到 `FeatureNotFound`。重新列举得到不同的新 ID 后才执行下一次写入。

写入阶段 `lifecyclew1561` 显式另存成功，错误和警告均为 0。独立读取阶段 `lifecycler1562` 使用同字节副本，实际模式为 resolved、只读、非 view-only，打开后未修改。重开后圆角清单为空，拉伸清单仅有原凸台，体积仍为 12000 mm³。两阶段使用不同 CAD 进程，均关闭自有文档并确认文档清单为空，CAD、worker、任务退出码均为 0。两个原始归档 CRC 通过，分别提取的零件 SHA-256 均为 `28fb5cf1a929b63ff3a3b5d815ae24b2581aeb0e6dbb4b3ab9d20d95b1db05b2`。

本次仅在删除后保存，未覆盖压缩态或解除压缩态的单独保存重开，也未验证其他特征族的写入和外部引用。

### 保留的首轮失败

构建 142 的 `lifecyclew1421` 同样正确拒绝压缩父凸台。接着压缩圆角时，在依赖检查后报 `feature binding changed`，更新戳仍为 148，写入尝试和可能变更标志均为 false。没有保存或重开。活动文档阻止正常停止，监督记录强制结束，CAD 和任务退出码均为 1。

离线使用真实文档注册表和模拟 COM 包装器复现了该错误。刷新登记时同一原生文档可获得新包装器，旧代码按 Python 对象身份比较会误拒绝。修复后在刷新登记后双向核验原生文档身份，保留特征绑定及依赖检查。首轮回执没有记录包装器身份，无法据此断言现场的唯一原因。构建 156 使用新件重新验证，首轮失败记录保留。
