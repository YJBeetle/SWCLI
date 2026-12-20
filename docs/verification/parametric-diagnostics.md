# 双配置零件的方程、3D 曲线与回退范围

基于 e560f4a5 的开发分支增加可选的只读诊断。已安装的 v0.3.2 不包含该参数。使用前确认 daemon 公布的 document.diagnose 请求支持 parametric。

- CLI 运行 `swcli document diagnose --parametric --json`。
- SDK 调用 `client.document.diagnose(parametric=True)`。
- MCP 通过 execute 调用 `document.diagnose`，参数为 `{"parametric":true}`。处理敏感表达式时只将结果提供给获准读取模型内容的客户端。

默认诊断不额外枚举方程或曲线。开启后仅检查零件当前配置，沿用 max_features 的顶层特征扫描上限。scope 为 truncated 时后续特征未知，rolled_back 表示观察到回退，tree_end 表示顶层枚举到末尾且未观察到回退。first_rolled_back_index 从 0 开始。healthy 仅反映已扫描特征的错误与警告，不能证明所有配置或下游几何均已刷新。

方程保留原文、求值、全局变量标志和原生配置选项数值。未解析注释、单位和完整配置名单。未压缩且未回退的顶层 3D 草图报告可读的方程样条，记录 XYZ、参数区间、角度模式、旋转和偏移、端点锁定、曲线实际端点和长度。长度与坐标以米表示。开发版另返回 domain_quartiles_m，按原生曲线参数域的四分点采样，不能假定等弧长或与表达式参数 t 等价。端点通过底层曲线自身定义域求值。segment_id 仅在对应草图内解释，两条不同草图中的线段实测均为 [1, 2]。这些局部编号不可直接作为写入凭据。

## 2026-12-20 原生观察

在 Windows x64、SOLIDWORKS 2025 SP5 上复用已有尺寸编辑样件的副本，添加第二配置 P0B、全局变量 span 和两个独立的 3D 草图。测试直接调用候选 Windows 诊断函数。写入和移动回退条由私有 COM 脚本执行。只检查 P0B，未覆盖另一配置的几何、真实放样和阵列或三种客户端的原生传输。

| 阶段 | 更新戳 | 观察 |
|---|---|---|
| 初始 | 171 | 两条曲线的终点 X 均为 12 mm |
| 回退至第二草图前 | 172 | 位置 21 回退、未压缩，仅第一条曲线可见，重建标志为 0 |
| 恢复末尾 | 173 | 顶层特征和曲线与初始一致 |
| span 改为 16，普通重建 | 174 | 返回成功，重建标志为 0，两个终点 X 均仍为 12 mm |
| ForceRebuild3(False) | 191 | 两个终点 X 均为 16 mm |
| 原位修改第二条曲线并强制重建 | 210 | Z 表达式从 3*t 改为 5*t，终点 Z 分别为 3 和 5 mm |

首次制样脚本调用不存在的 GetReadOnlyState，在修改前失败。改用 IsOpenedReadOnly 后在新副本完成制样。正式观察的写入任务退出 0，保存错误和警告均为 0。新进程以只读方式打开相同字节副本。原表达式 `"span" = 16` 重开后为 `"span"= 16`，原脚本逐字比较失败，读取任务退出 1。两个 CAD 进程均自然退出 0，保存件和读取副本关闭后 SHA-256 同为 `68ebceb3682dc488ce2b99abd541be0e1cba2d782cc89390fea56deb040ab748`。

用 `PYTHONPATH=src python scripts/ci/check_parametric_diagnostics.py <证据目录>` 复核私有 edit01.zip.evidence 和 read01.zip.evidence。脚本固定两份原件摘要和本例的两种拼写，其余参数化快照逐项一致。产品不改写原文。后续批量写入需重新读取表达式、校验配置与预期旧值，处理失败和恢复，不依赖本例空白差异推断任意表达式等价。
