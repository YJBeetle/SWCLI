# 从装配干涉面查找源件特征

在现有 [实体扫描](assembly-motion.md) 请求中同时启用以下三项。省略追溯开关时，保留原有输出和开销。

| CLI | Python SDK 和 MCP 的参数 |
| --- | --- |
| `--interference-details` | `interference_details=True` |
| `--interference-faces` | `interference_faces=True` |
| `--trace-interference-faces` | `trace_interference_faces=True` |

CLI 用 `assembly scan-solids`，SDK 用 `client.assembly.scan_solids`，MCP 用 `execute` 指定 `assembly.scan-solids`，JSON 布尔值写作 `true`。仍需提供装配和两份源零件的文档 ID、更新戳、组件名及运动参数。

在 `samples[].interference.fixed_faces[]` 和 `moving_faces[]` 下读取 `source_trace`。两侧分别绑定请求中的 `part_document_id` 和 `moving_part_document_id`。每条记录包含组件名、组件引用摘要、实例引用配置、源件当前配置和源件更新戳。完全包含时，正交叠体积可能没有干涉面，不能据空列表判断无交叠。

* `source_witness` 表示将临时面的采样点逆变换到零件坐标后，完整源件面集中有唯一的裁剪面匹配，且面积一致。两点距离不超过 1e-7 mm，距离与最近候选相差不超过 1e-7 mm 的其他面会导致拒绝归属。面积相对容差 1e-7，绝对容差 1e-6 mm²。返回源面索引、面积、投影点、距离和源面及特征的持久引用 SHA-256。源面须属于指定实体，源面与特征的引用在源文档中分别解析并通过双向原生身份比较，特征拥有的面中须恰好一次匹配该源面。
* `untraceable` 记录无法归属的原因，包括源件非当前配置、装配加工体、投影点多解、超差、面积不符、无所属特征或超出单次扫描的 65,536 次源面投影预算。按完整面集扣减预算，不从部分候选推断唯一性。
* `unknown` 保留原生读取或身份核验失败的阶段和错误。后两种状态不提供候选面索引和特征身份。文档、实例或拓扑漂移仍使整个扫描失败。

[IFace2.GetFeature](https://help.solidworks.com/2025/English/api/sldworksapi/SOLIDWORKS.Interop.sldworks~SOLIDWORKS.Interop.sldworks.IFace2~GetFeature.html) 返回设计树中最早的所属特征，同一面可能还有其他所属特征。临时副本与源面之间只核对几何采样点和面积，不能据此认定两者为同一 COM 对象，也不能将该点当作接触点。摘要和本轮面索引不能用作编辑句柄或跨重建身份证明。

## 独立原生验证入口

使用 `scripts/ci/verify_tracefaces_130.py` 的 `run(mode, endpoint, base, record)`，由外部监督提供独占空宿主。先用 `write` 在空目录内经公开 SDK 创建两个尺寸不同的矩形凸台和一个装配，关闭并核对摘要。将 `TraceFixed.SLDPRT`、`TraceMoving.SLDPRT`、`TracePair.SLDASM` 和 `tracefaces.json` 原样复制到新目录，再用独立宿主执行 `read`。读回时先加载两份只读零件，再打开装配，分别验证实际姿态交叠和临时平移 60 mm 后的分离，核对每侧源面位置、面积、所属凸台、组件配置、未修改状态及文件摘要。任何失败均停止，不重做写入。

## Windows 公开 SDK 实测

开发提交 `8fcf76198b2c45dd9a6b671304dfc6731b71c723` 在中文 SOLIDWORKS 2025 SP5（33.5.0）通过上述两阶段验证。两个部署包的 376 个产品文件均与该提交和候选 wheel 逐字节一致。写入阶段通过公开 SDK 建立两个矩形凸台和装配，三次另存均返回成功，错误和警告均为 0。

独立 SOLIDWORKS 进程以 `resolved`、只读、非仅查看方式打开三份同字节副本，装配有两个已解析组件。读回阶段只调用一次 `client.assembly.scan_solids`，同时开启上表三项，使用 `angles_deg=[0, 0]` 和 `moving_translation_schedule_mm=[[0, 0, 0], [60, 0, 0]]`。两个样本按索引区分。

| 样本 | 交叠体积（mm³） | 交叠块数 | 固定件返回面数 | 移动件返回面数 |
| --- | ---: | ---: | ---: | ---: |
| 0，装配原姿态 | 405 | 1 | 3 | 3 |
| 1，移动件副本沿装配 X 轴平移 60 mm | 0 | 0 | 0 | 0 |

按读回的组件变换和建模尺寸独立计算，原姿态交叠区为 9 × 9 × 5 mm，与原生体积一致。原生交叠块质心在装配坐标系中为 (5.5, 4.5, 2.5) mm。下表面索引和面积按回执顺序一一对应，指完整源面面积，数值按浮点精度取整。

| 组件 | 凸台尺寸（mm） | 源实体体积（mm³） | 本轮面索引 | 对应源面面积（mm²） |
| --- | --- | ---: | --- | --- |
| 固定件 | 20 × 18 × 10 | 3600 | 4、1、0 | 360、200、180 |
| 移动件 | 16 × 12 × 8 | 1536 | 3、2、5 | 128、96、192 |

六条记录均返回 `source_witness`，源面投影距离均为 0 mm，每侧有三个不同的源面引用摘要。两个组件引用配置与各自源件活动配置均为“默认”。两份零件的所属特征恰好同名，均为“凸台-拉伸1”（`Extrusion`）。验收按组件引用、源文档和各自的原生归属核对，不能靠名称区分。

扫描前后三份文档的列表完全相同，更新戳均为 144，修改标志均为假。关闭后两份零件、装配和清单与写入阶段归档逐字节一致。两阶段最终文档数均为 0，守护进程正常停止，工作进程、SOLIDWORKS 和计划任务退出码均为 0，未记录强制清理。

此次只验证公开 SDK 对双凸台平面的一次离散扫描。CLI、MCP 的传参与回执检查仅有离线测试。曲面、多重归属、加工体、非活动配置、投影预算耗尽和原生身份失败均未在本轮实机覆盖。第二个样本只证明该姿态无体积交叠，不能据此判断平移过程的连续间隙。

### 归档摘要

| 对象 | SHA-256 |
| --- | --- |
| 候选 wheel | `6dd8a63c57cf17478cb2dd0d8e9d648e27246e651244f914ce8eb113b228a282` |
| 写入原始 ZIP | `f15cd70462c300d0466f5578b7ce6e18db2e4b42e4518d5c15cfd8f21737c6f8` |
| 只读重开原始 ZIP | `4c1a6fce3f775b651a095d51ef6c3298161b951e0cae64af77dc620e92f239a3` |
