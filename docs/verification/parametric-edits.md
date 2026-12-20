# 已有零件的参数化编辑候选

开发分支提供三个操作。先用 [document.diagnose --parametric](parametric-diagnostics.md) 读取当前配置、原始表达式、段 ID 和回退边界。操作要求绑定活动可写零件、同会话租约、当前更新戳、空选择且没有正在编辑的草图。示例中的配置、名称、段 ID 和表达式须替换为实读值。CLI 使用以下形式，SDK 使用对应的下划线方法，MCP execute 的 parameters 使用同一计划对象。

```sh
swcli document set-variables --document "$doc" --lease "$lease" --if-update-stamp "$stamp" --plan "$plan" --json
```

### document.set-variables

```json
{"configuration":"P0B","scope":"all-configurations","changes":[{"name":"span","expected":"\"span\"= 16","value":20}]}
```

仅接受 1 至 32 个不同名的数字字面量全局变量。旧表达式逐字匹配，包括空格。只改原本作用于所有配置的变量，拒绝外部链接、存在禁用方程或状态未知的模型。逐项核对前先预检全批。每次写前重新读方程、校验上下文，写后读回。强制重建和几何检查仅覆盖活动配置。对标准化区间内形如 `"span"*t` 的直接引用检查端点变化。尚未提供任意公式改写、单位换算或全部配置几何证明。

### document.set-curve

```json
{"configuration":"P0B","sketch":"3D草图1","segment_id":[1,2],"expected_xyz":["\"span\"*t","1+t^2","3*t"],"xyz":["\"span\"*t","1+t^2","7*t"]}
```

只编辑单段三维方程曲线，区间 [0,1]，端点未锁定，无旋转或偏移。变化的坐标须为数字系数乘 t，其他表达式原样保留。进入草图后再次核对并选择原段，退出后校验方程与实际端点。变量区间读回 0/0 时拒绝编辑，不能据此判定曲线退化。

### document.check-rollback

```json
{"configuration":"P0B","before_feature":"3D草图2"}
```

仅从指定的唯一特征之前临时移到末尾。强制重建并诊断，异常路径也尝试恢复，重新检查特征树。检查 `restored` 和 `cleanup_errors`。此操作会改变原生状态，返回的 parametric 对应末尾检查时刻，下一次操作使用恢复后 document.update_stamp。其余两项编辑要求回退条已在末尾。

三项都不自动保存。写入后失败可能留下部分修改，请读取 attempted、may_have_changed、completed、cleanup_errors 并重新诊断。不要按旧计划自动重试。completed 仅表示已经完成的步骤，无法保证整批回滚。

## Windows 2025 SP5 合成件记录

- clients02 在同一双配置零件副本上通过 CLI 把 span 从 16 改为 20，SDK 和 MCP DaemonBridge 分别改两条曲线，SDK 显式保存并关闭。verify02 在新进程以 resolved、只读、非 view-only 打开同字节副本。P0B 配置的终点为 (20,2,7) 和 (20,3,8) mm，扫描 22 项、无错误、无需重建。原件与副本 SHA 相同。两个任务及 CAD、worker 均退出 0。未验证 MCP stdio 或每个操作在所有入口上的组合。
- 早期 verify01 在切换到默认配置打开原样件后发现 modified=true，任务失败并强制回收。独立对照原样件和编辑件切换默认配置打开均报告已修改，曲线受压缩。不能推断其他配置重开一定干净。
- batch03 在同一类样件上注入强制重建前异常，异常和正常路径均恢复原回退边界。第二条旧值不匹配时整批未尝试写。有效批次 span 改为 18、高度改为 6，终点为 (18,2,6) 和 (18,3,6) mm。夹具将 0.018000000000000002 m 与 0.018 m 逐位比较导致任务退出 1，CAD 自然退出 0，未保存。离线回放按 1e-9 m 验证端点，保留原任务失败。
- flag02 中禁用前模型总数为 0，但按索引读取 Disabled 返回 false、true、true。禁用第一条后禁用总数为 1，常规列表仅剩两条。产品按总数拒绝，未尝试写入。该观察限定本次宿主和调用方式。

原始归档独立保管。回放命令为 `PYTHONPATH=src python scripts/ci/check_parametric_edits.py <归档目录>`。尚缺真实下游放样、阵列、冲突恢复和跨配置写后几何覆盖。未使用用户零件。
