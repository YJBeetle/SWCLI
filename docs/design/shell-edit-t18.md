# T18 · 固定抽壳 2→3 mm 单次编辑候选

## 状态与边界

候选 `a03260ad` 已在 Windows ARM64 客体的 AMD64 进程上完成单次 SDK 写入、保存及正常退出。旧独立只读检查取得开口和几何观测，但临时回滚后更新戳由 157 变为 159，原任务失败。原件没有记录访问中的戳值。新显式验证尚待工作站实测，成功回执仍标记 `native_acceptance: pending`。

- 固定中心 40×30×10 mm 零件，唯一向内 Shell，原始 +Z 顶面唯一开口，均匀 2→3 mm。
- 只接受同一 daemon 内**成功执行 `feature.shell` 的实例**，同文档、同 native feature、同创建会话、同租约、同配置与创建后更新戳。外来、重开、替换或仅同形状的文档不能取得写权限。
- 当前首片比前期计划更窄：不为任意既有/重开模型发行编辑票据；不自动保存 2 mm 基线，不自动刷新失效戳。保存后若戳改变，原编辑绑定失效，不能重新签发。
- 文档内绑定不会因重新发现 feature、换请求 ID、换传输入口或尝试重新创建 Shell 而重置。daemon 重开没有绑定，因此仍然拒绝写入，不需要依赖持久“成功次数”计数器。
- 绑定在**第一次 AccessSelections 之前**消耗；晚期身份失败也不能重试。完全无状态变化的早期请求/几何/上下文拒绝不消耗。
- 不调用 InsertFeatureShell、删除、Undo、自动保存、自动修复、自动重试或 SetChangeToConfigurations。现有 `feature.shell` 创建合同保持固定 2 mm。

## 公开调用

先通过现有创建链获取 `feature.shell` 回执中的 feature_id、document.update_stamp，保留同一 session 和 lease。以下短 ID 是示例，须替换为真实回执值。

```sh
swcli --session writer feature set-shell-thickness f-ab12cd --thickness-mm 3 \
  --document d-ab12cd --if-update-stamp 123 --lease l-ab12cd34ef56 --json
```

SDK 对应 `client.feature.set_shell_thickness(feature_id=..., thickness_mm=3, document_id=..., expected_update_stamp=..., lease_id=...)`。MCP 先查 capabilities，再用 `execute`，operation 为 `feature.set-shell-thickness`，parameters 为 feature_id 和 thickness_mm，上下文三字段放在顶层。

每路使用独立 2 mm 实例。不能对一个实例依次运行 CLI、SDK、MCP 三次写入；重复 request_id 的协议缓存回放也不是第二次原生执行。

成功结果携带 `readback_reference`，它只包含版本、配置和原始 Shell / 原始移除面持久引用的规范化编码，**不是编辑授权票据、文件签名或来源证明**。不得把它填成 `feature_id`，不接受通过 token 重新取得写绑定。该 token 不使用名称或几何兜底。

保存成功、关闭 writer、由协调者确认所有 writer 进程自然退出后，在新 daemon/CAD 中实际 resolved/read-only 打开文件、核 SHA-256 不变并获取新的文档租约，然后执行：

```sh
swcli --session reader feature verify-shell-opening <readback_reference> \
  --document d-cd34ef --if-update-stamp 456 --lease l-cd34ef56ab12 --json
```

SDK 为 `client.feature.verify_shell_opening(readback_reference=..., document_id=..., expected_update_stamp=..., lease_id=...)`，MCP 的 execute 操作为 `feature.verify-shell-opening`。必须明确指定当前活动的只读已保存零件、租约和预期戳。操作会临时回滚到完整盒体，核对原始特征和移除面，释放后核对完整抽壳和文件 SHA-256。前台、配置、空选择、未修改状态和只读模式必须保持。仅接受 `initial_stamp`、`access_stamp`、`final_stamp` 依次递增一，最终文档戳必须等于 `final_stamp`。任何额外变化、身份不明或释放失败均拒绝。

调用后原面、边句柄退役。重新枚举并使用返回的最终更新戳。临时访问会将 `scope_attempted` 与 `may_have_changed` 置为 true，不做 setter、提交、重建、自动保存或重新授权。被动 `feature.inspect-shell` 无法证明已移除开口身份，直接返回 `ShellOpeningAccessRequired`，不激活文档、不访问选择、不回滚。

## 单次原生链与检查

1. 写前检查宿主为 native Windows、revision 33.5.0；文档为 active、writable、idle 单配置零件，无现有选择。复用严格原生 controls 读取，拒绝方程、设计表、抑制、冻结、异常回滚及活动命令。
2. 完整有界特征遍历，只接受一个 boss 与紧随其后的唯一 Shell，允许的元数据类型显式列出；未知类型、额外建模特征和同名不同 native feature 均拒绝。检查完整特征错误码，不凭 bool/truthiness 转成成功。
3. 完整面观察：包含隐藏体的 solid 集合仅一个、surface 集合为空、主体可见且非钣金；11 平面完整唯一匹配，每面单环，rim 双环。独立核五组壁距及总体积。
4. 调用 `IBody2.Check3`，只接受可读取的 fault 对象及整数 Count=0。None、bool、负值、非零或异常均拒绝；绝不把“无对象/没抛异常”填成 body_valid 或 self_intersection=false。
5. 捕获 Shell 持久引用并即时原生往返；消耗绑定；AccessSelections 成功必须是原生 True。用**原始保存的开口引用**在回滚态解析，与 FacesRemoved[0] 双向 IsSame 整数1；核所属体、完整原始六面盒和 12000 mm³。最终 rim 不替代已移除面。
6. 同一 scope 中仅一次 Thickness=.003 m setter，读回并再次检查非厚度定义和开口身份、原生状态、租约；仅一次 ModifyDefinition，同一 document/NULL component，必须 True。
7. 重建必须 True；重新核完整树、controls、定义、原始开口和几何。成功的 ModifyDefinition 已结束编辑 scope，**不无条件二次 ReleaseSelectionAccess**。后验读取取得的是新的只读 scope，只释放它自己取得的访问权。
8. 提交前异常释放仍拥有的 scope；提交尝试后失败不猜测 ownership、不自动 release/undo/重试。先记录 staging/commit attempted，再执行调用。首错与 cleanup_errors 分开保留，实体句柄退役，文档留待诊断。

数值判据：总体积 4512→6288 mm³，增加 1776 mm³；五组壁厚 3 mm；内侧 X=±17、Y=±12、内底 Z=3 mm；rim 面积384 mm²。体积容差1e-5 mm³、位置1e-5 mm、面积1e-4 mm²、壁距2e-5 mm。闭顶、错误底厚、反法向、重复面、body fault 都不能仅凭总体积通过。

## Windows 专项（本轮未执行）

入口：[verify-shell-edit-public.py](../../scripts/ci/verify-shell-edit-public.py)。脚本不启动/停止 CAD，不派发 Actions，不修改工作流；只连协调者提供的专用空 daemon。三个 route 分别创建独立实例并运行真正公开入口，不以内部 COM 直调替代。

协调者在候选提交的干净检出、匹配安装包、native Windows 33.5.0 中执行，使用两个不同且此前不存在输出证据的目录：

```powershell
python -I scripts/ci/verify-shell-edit-public.py --phase save --product-sha <40位候选SHA> --output-dir C:\T18\writer --endpoint 127.0.0.1:PORT
# 协调者收齐 writer/daemon/CAD 自然退出原件，启动独立 reader 后：
python -I scripts/ci/verify-shell-edit-public.py --phase reopen --product-sha <同一SHA> --writer-directory C:\T18\writer --output-dir C:\T18\reader --endpoint 127.0.0.1:OTHER_PORT
```

安装源码与检出逐个 Python 文件比较；记录产品 SHA、PID+kernel creation time、三路 intent/response、保存 SHA-256。前置负控覆盖旧戳、等值/2.5/穿透厚度、竞争会话，后置覆盖重复编辑、旧实体句柄、读者旧 feature 句柄。两阶段核真实只读模式、独立进程身份、原始引用、原生定义、五组壁厚与文件不变。

**脚本退出0仅代表该阶段执行检查完成**，输出始终 `native_verified=false`、`full_acceptance_eligible=false`。它不负责进程启动/退出，不能仅凭不同 PID 宣称 writer 已退出。Codex 仍须补齐/独立复核：

- 包 SHA-256、Python/OS/COM 架构、实际产品与验收 SHA，原始夹具创建/写入分段 trace。
- 单次 setter/commit 原生 trace 无遗漏，无创建/删除/重试；晚期拒绝与可能变化状态实录。
- 正确面/错误面、同形外来件、跨配置/体/文档、失效引用、额外隐藏体/片体、故障/自交原件。
- 已保留的 SDK writer 与旧 reader 均观测到 Check3 对象 Count=0。后续仍需逐次读取，None 或非法计数均拒绝。
- 原始 Shell 在回滚中的解析、原始开口在新进程中的解析，以及实际只读 AccessSelections/Release 能否逐段各推进一戳且 dirty 保持 false。任一失败都阻塞完整验收。
- Check3=0 是实体故障检查证据，不在结果中生成独立的“无自交”布尔或一般曲面安全承诺；需要的独立原生自交证据尚待协调者确定。
- writer/reader、daemon、CAD 的真实退出码均0、无强退；进程仍存活或失败文档保留则不得验收。

## 文件与便携测试

独立模块：`src/swcli/shell_edit.py`、`hosts/windows_shell_edits.py`、`daemon/shell_edits.py`。公共文件仅添加 operation/handler、creation binding、CLI 与结果注册；SDK 两个生成文件由生成器同步，不手改。未修改工作流。

```sh
PYTHONPATH=src:tests python -B -m unittest -v test_windows_shell_edits test_shell_edit_contract test_shell_contract test_windows_shells
python -B scripts/dev/generate-sdk.py --check
python -IB scripts/ci/verify-sdk-types.py
PYTHONPATH=src:tests python -B -m unittest discover -s tests
```

负控验证真实产品函数的调用边界，包括 setter/commit 异常、bool/未知原生返回、释放失败保首错、成功提交后不二次释放、只读戳变化、不可重置绑定、实体退役及三路合同。mock 只用于便携调用链，不替代 Windows 通过。

## 参考与证据限制

此前 T18 离线判据仅作为固定几何/身份验收输入，不作为本次 native 成功证明。此次补核官方 [IBody2.Check3](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IBody2~Check3.html)：返回 IFaultEntity；旧原件已取得 Count=0，新验证入口待测。既有 [Thickness](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IShellFeatureData~Thickness.html)、[AccessSelections](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IShellFeatureData~AccessSelections.html)、[ModifyDefinition](https://help.solidworks.com/2025/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeature~ModifyDefinition.html) 文档语义不等于这条链已原生通过。

Codex 是原生调度、独立复核、整合与清理的唯一负责人。本候选不合 main、不发布、不清理，不增加菜单计数。
