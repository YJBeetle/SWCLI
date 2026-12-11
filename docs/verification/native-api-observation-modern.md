# Native API 观察入口迁移

基线 `2d83afdc6c5c56b1a72157a84d54ee15cde770ab`，独立分支
`codex/native-api-observation-modern`。不新增功能或旧版本兼容，不切换配置、不回退弃用接口。

## 配置观察

[官方2025弃用声明](https://help.solidworks.com/2025/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IModelDoc2~GetActiveConfiguration.html)
指向[ConfigurationManager.ActiveConfiguration只读属性](https://help.solidworks.com/2025/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IConfigurationManager~ActiveConfiguration.html)。
共享helper只取当前对象Name，保留原字符串；对象缺失、空/全空白/非字符串拒绝。
仅工程图结构观察显式允许无配置。metadata状态及STL前/后/finally仍沿原调用点
比较配置、stamp、identity、readonly及foreground，不增加配置激活或异常后的其他COM绑定重试。
现有dimensions已经使用现代入口，尺寸迁移将继续复用其严格配置检查。

活跃fixture与line-font trace observation白名单随本版迁移为ConfigurationManager、
ActiveConfiguration、Name；getter/setter和几何计数不放宽。历史原件及原有audit输出不改写，
历史trace审阅须使用其来源提交对应的审计器，不能用本版白名单改造旧报告或翻绿。

## SOLIDWORKS 2025 原生证据

组合运行 [44791882510](https://github.com/YJBeetle/SWCLI/actions/runs/44791882510)
在 `d1a0f08f21cc06fd47b61531e06cefbb75a58b95` 通过。原生 ZIP 的 artifact ID 为
`14661293914`，SHA256 为 `ffd69ce5f6291941154f9680e9a52e0f588d96a2da0446e1a51ecf5b368872e6`。

| 前置门禁 | 从原件复核的结果 |
| --- | --- |
| `getter-two-configurations` | 同一零件保存后及只读重开后，`Default` 均为 16 mm，`Getter_B` 均为 20 mm。四个读取窗口各调用一次 `IDimension.GetSystemValue3`，接收当前配置名并返回单元素 tuple。前后配置对象、前台对象和文档状态一致，文件 SHA256 保持一致。 |
| `stl-configuration-observation` | CLI 6 例、SDK 和 MCP 各 1 例。每个请求前后源配置及状态一致，trace 各出现两组 `ConfigurationManager → ActiveConfiguration → Name` 和一次 `SaveAs3`，旧配置 getter 零次。四个拒绝对照也符合预期。 |

这些前置由当时 `codex/modern-api-integration` 的手动 full 路由执行。运行结论归于上面的精确提交。
早期单配置组合运行和旧版 STL 公开验收各自保留独立原件及适用范围。
[旧组合运行原件索引](legacy-export-evidence-2026-12-11.md) · [旧版 STL 公开验收](../evidence/stl-main-integration-2026-11-07.json)

## 尺寸观察：GetSystemValue3

[官方2025 GetSystemValue2弃用说明](https://help.solidworks.com/2025/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IDimension~GetSystemValue2.html)
要求改用GetSystemValue3。2025 GetSystemValue3/enum动态页面在本次浏览只返回shell或抓取失败，
没有据此虚构已读正文；具体契约核对[官方GetSystemValue3正文（2023）](https://help.solidworks.com/2023/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IDimension~GetSystemValue3.html)，
枚举ID核对[官方swInConfigurationOpts_e正文（2022）](https://help.solidworks.com/2022/English/api/swconst/SOLIDWORKS.Interop.swconst~SolidWorks.Interop.swconst.swInConfigurationOpts_e.html)。
上方的原生组合运行记录了 SOLIDWORKS 2025 上 Get3 的实参和 pywin32 返回形状。

调用用已严格读取的当前Name，`swSpecifyConfiguration=3`，Config_names采用官方OLE允许的单BSTR。
该指定模式保留原GetSystemValue2按配置名查询语义；不使用忽略Config_names的swThisConfiguration，
不切换配置、不查询全部配置。只接受tuple/list中恰好一个int/float，严格拒绝bool、空/多值、
嵌套、标量、字符串、非finite、溢出及非正长度；在边界转换meters→millimeters。
原FullName、driven/readonly、配置一致性、几何/CAS/identity/前台及失败首因保护继续存在。
原生读用单次`IDimension.GetSystemValue3` trace边界，异常不调用Get2或其他绑定重试。
既有故障fixture只改Get3的双参数/单值返回形状，不改原几何断言。

## 原分支的组合门禁设计

1. 将本分支两个逻辑提交与SaveAs3修复组合到精确候选head，先关联+完整portable/SDK，
   再用已有full/gate单次运行。保留现有42369257219原始source/run，不取消、不追认到新head。
2. 在同一owned隐藏SW2025实例记录installed swconst.tlb hash并按名称核
   swInConfigurationOpts_e.swSpecifyConfiguration确为3，及GetSystemValue3的官方签名；不猜返回形状。
3. 至少两配置、不同尺寸值样件：当A为当前时仅读A；B当前时仅读B；显式记录输入Name、
   returned object/SAFEARRAY形状、唯一数值与mm换算、native FullName/driven/readonly，
   证明未激活另一配置且前后配置身份/stamp/foreground未变。
4. 复跑既有圆/矩形发现、长度读取、驱动编辑与保存只读重开、文档属性与STL源保护门禁，
   不放宽原有几何/状态断言（已有用户批准单位/公差例外只保持其原限定范围）。
5. 原report/trace/worker stdout/stderr/保存副本hash、实际宿主/清理与首次失败均持久留存。
   600秒native、1800秒组、首失败停止，不API重试/回滚/组内重启；正常CI只记链接/head后结束等待。

## 原分支的便携测试结果

Python3.15：完整2144项、28项环境跳过；尺寸关联202项，配置helper4项、文档197项、
line-font/trace42项、STL24项均通过。SDK生成一致、严格实现6文件及11个消费者拒绝例通过；
安装CLI/schema/skill检查通过，无COM激活。日志及hash见portable JSON回执。
初始SDK环境误装mypy2.4.1，不支持Python3.9 target，保留原日志；改用1.18.2后同一严格检查通过。
本分支没有workflow/版本/SDK公共schema变化，没有触发新CI，不构成新COM读回验收。
