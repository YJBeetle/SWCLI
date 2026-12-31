# 单平面移动与原位改量

开发版公开 Python SDK 已在 Windows SOLIDWORKS 2025 SP5（33.5.0，简体中文）上完成偏移、平移和旋转的创建、驱动尺寸原位修改、显式保存及独立只读重开。CLI 和 MCP 仅有离线参数传递与回执测试。三个入口共用操作契约，CLI 子命令为下表操作名去掉 `feature.` 前缀后接在 `swcli feature` 后面，SDK 把连字符换成下划线，MCP 使用 `execute`。

| 操作 | 输入及效果 |
| --- | --- |
| `feature.move-face` | 传入当前 `face_id`，平移和旋转另传 `direction_id`。新建一个特征并返回 `references`。 |
| `feature.set-move-face` | 传回原始 `references` 和 `expected_amount`。仅修改移动面特征的唯一可写驱动尺寸，末端要求见下文，模式、方向引用、反向状态和面保持不变。 |
| `feature.verify-move-face` | 传回 `references`，临时访问定义并验证选择和几何，可用于只读重开。此操作改变更新戳，旧实体 ID 失效。 |

三者都要求明确的活动文档 ID、当前更新戳和本会话租约。SDK 需显式传 `reverse` 布尔值，CLI 的 `--reverse` 默认关闭。每次完成后使用响应里新的更新戳。引用只在对应文档或确认同源的副本中使用，原生身份靠解析和双向比较确认。调用者须独立确认副本来源。

| `move_type` | `amount` | 范围与方向 |
| --- | --- | --- |
| `offset` | mm | 沿面法向偏移，不接受方向边 |
| `translate` | mm | 沿与平面垂直的直边，盲平移 |
| `rotate` | ° | 绕位于平面内的直边，角度小于 90° |

数值必须有限且大于 0.0001，编辑要求新旧幅值之差大于 0.00002。方向遵循 SOLIDWORKS 的原生方向及反向开关。几何读回比对平面偏移或夹角的绝对值，编辑还要求物理位移方向与编辑前相同。例子中 `$DOC`、`$STAMP`、`$LEASE`、`$FACE`、`$EDGE` 都要换成当前值，`$REFS` 为首个回执的 `references` JSON。

```sh
swcli feature move-face --document "$DOC" --if-update-stamp "$STAMP" --lease "$LEASE" \
  --face-id "$FACE" --move-type translate --direction-id "$EDGE" --amount 1 --json
swcli feature set-move-face --document "$DOC" --if-update-stamp "$NEXT_STAMP" --lease "$LEASE" \
  --references "$REFS" --move-type translate --expected-amount 1 --amount 2 --json
```

限单配置、无方程与设计表、一个原生实体、无曲面体、4 至 64 个不同平面。方向边发现受完整边枚举上限约束。拒绝非空选择、草图编辑、待重建或诊断不健康、受保护的目标。使用 [InsertMoveFace3](https://help.solidworks.com/2024/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IFeatureManager~InsertMoveFace3.html) 的面标记 1、平移标记 2 或旋转标记 4，逐项核对选择，核验 [IMoveFaceFeatureData](https://help.solidworks.com/2026/English/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IMoveFaceFeatureData_members.html) 的原面、方向、数值、布尔标志和平移终止条件。重新检查其他支撑平面没有增加、消失或改变。未验证每个面的裁剪区域完全相同。

不自动保存或重试。发生错误时先看 `mutation`、`error`、`cleanup_errors`。选择访问异常可能已经影响文档，提交结果未知时不重复释放或提交。失败回执中的 `inputs.references` 仅回显来参，不提供新的可信引用。

## 现场脚本

使用 `scripts/ci/verify_moveface_130.py` 的 `run(mode, endpoint, base, record)`。外层负责提供空且独占的宿主、收集进程退出码及清理。写入使用新目录，读回使用另一新进程和已核对的同字节副本。每个脚本阶段保留公开 SDK 请求参数和原始响应，首错停止。

- 分组执行 `writeoffset` → `readoffset`，`writetranslate` → `readtranslate`，`writerotate` → `readrotate`。读回根中放入 `move-<模式>.SLDPRT` 与 `move-<模式>.json`。也支持 `write` 和 `read` 各跑三个模式。
- 每个模式分别新建 40 × 30 × 10 mm 长方体，移动 +Z 面，偏移或平移 1 → 2 mm，旋转 3 → 5°。体积变化分别核对底面积乘位移或三角楔体积。编辑后显式另存并关闭，独立只读重开验证原始引用、定义、几何和文件摘要。
- 失败时不要继续对失败样件写入。整组能否通过需另核原始业务记录、自然退出和清理结果。

## 保留的两次偏移失败

`d37fb53e` 的公开 SDK 单件从更新戳 144 创建偏移 1 mm，重建、身份、6 面及几何检查通过，体积约 13200 mm³，更新戳 148。原位改到 2 mm 的 setter 和提交均已调用，提交与重建均返回成功。重新访问定义时幅值不符，已释放选择访问，最终戳 155、modified=true。旧错误没有包含实际读数，无法据此认定距离保持在 1 mm。没有保存或重开，停止时存在打开的文档，监督强制退出，原轮失败。

`4ca40890` 在另一个新建件上显式分派了单次 VT_R8 属性写入。原生记录中 Distance 写入序列 675，ModifyDefinition 为 704，重建为 747，再次访问定义为 956。写前、写后暂存和重建后新定义都读到 0.001 m，目标为 0.002 m。尽管提交和重建返回成功，数值没有生效。仍未保存、未重开。

两轮均为 `MoveFaceVerificationFailed`，更新戳均在 155 结束。停止时均返回 `ActiveDocument`，监督器记录 `forced=true`，CAD 和任务退出码均为 1。强制清理前记录的 worker 退出码为空，归档没有记录它的最终退出码。后续通过不改变这两轮的失败结论。

## 驱动尺寸写入

已移除从定义对象直接写属性并调用 ModifyDefinition 的路径。编辑时通过末端特征显示尺寸链要求唯一尺寸，不以名称或相同数值作为身份。核对显示类型、长度或角度参数类型、驱动状态、可写性、所属特征、外部控制和当前配置的原值。显示链为空只能说明没有可靠绑定，本操作不会改变显示设置。

访问原始选择并核对原始定义和几何后，先释放选择，再次核对文档、租约、更新戳、配置、支撑平面、体积与尺寸身份，才允许单次 SetSystemValue3 写入当前配置。只接受整数 0。该调用同时承担 setter 与提交，字段 setter_attempted 和 commit_attempted 对应同一次调用，committed 仅表示原生状态码为成功。重建后仍须确认新定义、选择身份、实际几何和同一驱动尺寸。任一步失败均不再写入，不自动恢复旧值，也不回退到定义属性写入。现场入口与上面相同。

## 三组独立重开实测

验证提交 `2cda7d6bef207892be5530347c7b5f99d6d37248`，本地候选 wheel SHA-256 为 `3dc9bf8623d85acdb6a38c6e52920a3c1c6427b95aa0a8156f7c73af832c2388`。离线核对过 wheel 内 378 个产品文件、六个部署包中的源码及验收脚本。六份原件 ZIP 的 CRC 均通过。此次记录针对该提交的开发候选，不代表相同版本号的发布包。

每组在独立新建的 40 × 30 × 10 mm 单实体长方体上选取 +Z 面，`reverse=false`。体积均以 mm³ 计，表中忽略浮点末位差异。三个模型都保留 6 个面。

| 模式 | 创建 → 编辑 → 重开实测幅值 | 创建后体积 | 编辑后体积 | 独立重开体积 | 写入 → 读回 CAD PID |
| --- | --- | ---: | ---: | ---: | --- |
| 偏移 | 1 → 2 → 2 mm | 13200 | 14400 | 14400 | 7196 → 6296 |
| 盲平移 | 1 → 2 → 2 mm | 10800 | 9600 | 9600 | 6076 → 8240 |
| 旋转 | 3 → 5 → 5° | 12943.340027094742 | 13574.795943466632 | 13574.795943466632 | 7840 → 1380 |

平移参考为 X=20、Y=15 的 Z 向直边，旋转轴为 Y=15、Z=10 的 X 向直边。相同的 `reverse=false` 在本例偏移时增料，在平移时减料，不能用幅值正负推断实际增减方向。旋转的独立体积对照采用 40 × 30² × tan(角度) / 2 的楔体积变化量。

每组写入阶段更新戳为 144 → 148 → 154。按请求核对原生记录，每组各一次 `InsertMoveFace3` 和 `SetSystemValue3`，后者在偏移、平移、旋转的调用序号分别为 1014、1044、1043。未见第二次写入或 `ModifyDefinition`。三次显式另存均返回 `api_saved=true`、错误和警告均为 0、修改标志为假。关闭后将模型及原始引用清单复制给独立宿主。

| 模式 | 写入与读回副本共同的 SLDPRT SHA-256 |
| --- | --- |
| 偏移 | `b29e6712cef5ea1f81ab30bf06ff839733ee7df54765fcfe59e88ccfdd13934a` |
| 盲平移 | `edd319ef01dd6d1eac58e2bb3f1c2da5de5bdcad554ec7b6da072f5e90a77c7b` |
| 旋转 | `db7d70360f5aaf4628ba3fc22a55c6c51cb63cb1c94ea3a8a17900833edc8fb0` |

三个读回宿主实测 `resolved`、只读、非仅查看、未修改。原件与副本的模型及清单逐字节相同。使用创建时的原始引用核对特征、原面及适用的方向边，`identity_verified=true`。核验使更新戳从 154 变为 156，关闭后摘要未变。各阶段均返回 `selection_released=true`、清理错误为空，宿主还检查释放后的状态。原生记录过滤了普通读取，不能据此单独计数 `ReleaseSelectionAccess`。六轮的 CAD、worker 和任务均自然退出 0，停止请求成功，无强制清理记录。

证据限上述三件、单面、同一会话内修改后再独立重开核验。未验证重开后再次修改、多面组、翻转方向、非矩形实体、任意既有用户模型或其他宿主版本。历史两轮失败未能确定原生属性设置未生效的内部原因。

## 移动面后追加独立草图

在既有 2 mm 偏移件的副本上追加并保存 Front 基准面 8 × 4 mm 矩形草图。
公开 SDK（`0e07b5dc`）调用 `feature.set-move-face` 时返回
`MoveFaceVerificationFailed`，提示 `expected terminal MoveFace, got ProfileFeature`。
八项修改标志均为 false，戳保持 158，六面、草图、文档结构和文件摘要未变。

另一个进程在独立副本上私有调用一次 `SetSystemValue3` 将偏移从 2 改为 3 mm。
重建后顶面从 12 移到 13 mm，其他五面不变，体积由 14400 增至 15600 mm³。
移动面特征与原面引用、草图持久引用、局部几何、变换和健康检查通过。
关闭时未保存，磁盘摘要仍为 `4fbb2c9aea6e…`。两轮正常退出，
归档 `b73e511a9383…` 和 `ded82175fcf3…`。该版本公开编辑仍限树末端，
本次未覆盖依赖移动面的草图或下游实体特征。


### 开发版的单草图例外

`set-move-face` 和 `verify-move-face` 沿用原参数与引用。通常要求移动面位于树末端。
现在也允许它紧接一个独立的末尾草图。仅限以 Front 为底、轴对齐、六个支撑平面和体积
相符的实心长方体，移动面沿 +Z 外偏，`move_type=offset` 且 `reverse=false`。
矩形的尺寸及平面内位置不限于上述样件。创建路径、平移和旋转的范围不变。

草图须位于原始 Front 基准面，未吸收、无子特征、无驱动或参考尺寸，
为四边、两条构造对角线和一个未固定中心点的欠定义矩形。只允许内部水平、垂直、
重合关系。拒绝外部引用、非基准面父项或移动面的任何子项。操作中复核草图持久引用、
基准面身份、局部点线键和几何、中心约束、关系类型及坐标变换。沿用原移动面和原面
解析、配置、驱动身份、选择释放及健康检查。未知或变化即停止，写后失败不保证撤销。
不能用于依附在移动面上的草图、受驱动的下游轮廓或实体特征。

新路径有便携正负控，包含另一个尺寸和偏心矩形。上述私有试改没有验证新版公开入口。

公开 Python SDK（`8912f748`）复用上轮带 8 × 4 mm 独立矩形的副本及原始移动面引用，
从 2 改为 3 mm。仅调用一次 `SetSystemValue3`、一次 `EditRebuild3`，
未调用 `ModifyDefinition`。显式保存后独立进程只读重开同字节副本，
六个有向平面及面积、15600 mm³ 体积、原引用、矩形草图和变换一致，文档未修改，
文件摘要 `99fcd1403ced…` 保持不变。写入和重开归档分别为 `624ce3d5331d…`、
`44221bf40131…`，均正常退出。首次只读轮因私有夹具收尾变量被覆盖而失败
（`008e4956076f…`），只换副本重新读取，未重复编辑。
