# X24 Windows 偏心位姿专项

2026-12-15，a2633fc0 在原生 Windows x64 工作站通过 SDK 单次移动、保存及独立进程只读重开。两组件的姿态矩阵与空配合检查通过，保存件摘要不变，两轮自然退出 0。五点核验在运行时执行，未单独留存五个原始点值。该轮未测跨进程原持久引用、CLI 和 MCP。

## 移动前的组件引用与重开后的五点

另用独占隐藏 Windows 宿主和专用程序生成两个同源圆柱组件。在预览成功、提交前，从会话基准保留两个原始组件引用、装配配置和零件配置。仅移动一次并另存装配。写入基于 `8e895f46`，读取基于 `1a9a3b6c`，两包 293 个 Python 文件中只有 CLI 文本输出不同。此次调用宿主处理器，未经过 CLI 或 MCP，也未改变下方公开脚本。

独立进程从原路径只读打开零件和移动后的装配，确认两个组件完全解析，配置、固定和浮动角色、姿态与源件一致。两条移动前引用均由 `GetObjectByPersistReference3` 以状态 0 解析，再经双向 `IsSame` 分别唯一匹配原实例。交换两条引用后得到 `wrong resolved instance`。未将引用用作跨进程写入凭据。

使用浮动组件重开后的实际 `Transform2` 调用 `MathPoint.MultiplyTransform`。下表按毫米展示，原生米制读数与独立公式 (1+x, 17−z, 23+y) 的逐坐标误差均在 1e-10 m 内。

| 局部点 mm | 装配点 mm |
| --- | --- |
| (0, 0, 0) | (1, 17, 23) |
| (7, 0, 0) | (8, 17, 23) |
| (0, 3, 0) | (1, 17, 26) |
| (0, 0, 11) | (1, 6, 23) |
| (2, 3, 5) | (3, 12, 26) |

读取期间零件与装配保持干净，更新戳不变。关闭后源件、基准装配和移动后装配的 SHA-256 均未变。两次 CAD 与计划任务自然退出 0。归档 SHA-256 如下。

- 写入 `135978b5c173f3d1cebf4ce9e13d3c0d159a6447dd2b76ad4615015ded9a4b8c`
- 重开 `2039c50708b6e4d0da2453cb972291b4007ed0e94fa6ff84927aaf982d1ab7f7`

## 脚本的实际能力

`python -IB scripts/ci/verify-pose-eccentric.py --help` 可跨平台查看帮助。

实际执行要求 Windows x64 Python 3.14（可在 ARM64 操作系统上运行 x64 Python，但本候选未验证该组合）、隔离模式、干净且固定 SHA 的检出、与源码逐文件相同的已安装 wheel。只连接显式给定的本地端点，要求 daemon 已连接隐藏、归其所有的 `33.5.0` CAD 且 PID 等于 Codex 指定值。空文档目录是先决条件。

**它不会启动、附加、关闭 CAD，不新开智能体会话，不派发 CI，不清理模型文件，也不接管进程生命周期。** 在独占宿主中如何启动/停止 daemon、保留句柄、核实际自然退出与进程创建时间，由 Codex 的受审计宿主统一负责。

writer 创建新双圆柱样件，用所选 `cli`、`sdk` 或真实 MCP stdio 执行一次 preview 与一次 move；保留固定实例、跨 profile、旧戳、重复票据四类拒绝。源件与初始装配不被写回，结果另存新 SLDASM，关闭自建文档。reader 只读打开保存件，复查矩阵、组件状态、空配合和摘要。writer/reader 必须是不同 CAD PID；仅 PID 不同不等于已证明新进程或前进程自然退出。

每轮使用新的绝对 output 路径，不覆盖既有目录。任何首错均保留报告，不继续业务写入、不自动重试；MCP 退出错误单列 cleanup_errors。writer 发生中途失败时可能仍有自建文档打开，留给 Codex 检查，不擅自丢弃。运行目录包含意图、回复、MCP 表现或 CLI 原始字节、退出码、文件摘要与报告。stdout 日志重定向到文件是为了超时也保留已输出字节，不代表 daemon 已取消请求。

## 后续执行示例

以下变量由 Codex 从已审核的实际环境填写，不在仓库写入端点凭据或固定私有路径。`$head` 为本候选完整提交，`$wheelHash` 为实际 wheel SHA-256。

```powershell
# Codex 已独占启动一个空的、隐藏且归 daemon 所有的 writer。
& $python -IB scripts/ci/verify-pose-eccentric.py --phase writer --transport sdk --endpoint $writerEndpoint --cad-pid $writerCadPid --head $head --wheel $wheel --wheel-sha256 $wheelHash --output $freshWriterDirectory

# Codex 保存 writer 原生 trace、完成自然退出并核出口后，启动独立空 reader。
& $python -IB scripts/ci/verify-pose-eccentric.py --phase reader --endpoint $readerEndpoint --cad-pid $readerCadPid --head $head --wheel $wheel --wheel-sha256 $wheelHash --output $freshReaderDirectory --writer-report (Join-Path $freshWriterDirectory 'report.json')
```

分别为 `--transport cli`、`sdk`、`mcp` 做三套全新的 writer + reader 周期，不把同一个票据重放当三路成功；绝不在结果未知后换入口补写。脚本没有为任何路径自动启动 CAD，也不安装 wheel。

## 尚需补齐的证据，不自动判通过

报告的 `success=true` 只表示该脚本完成自身检查；以下字段有意保持：

- `native_acceptance_pass=false`。
- `process_exit_verified=false`，`cad_exit=null`，`daemon_exit=null`。
- `prior_reference_resolution_verified=false`。

必须由 Codex 补充并独立审阅：

1. 实际产品/脚本 SHA、wheel 原件及摘要；OS、Python、SOLIDWORKS 架构和版本、安装 TLB。
2. writer/reader 真实进程身份（PID + 创建时间 + 程序映像）、retained handle 证据、自然退出码 0、无强退。不得凭两个不同 PID 或报告布尔值冒认退出。
3. native trace 按请求核 preview/四类拒绝均零 setter/零 save/零额外 rebuild，move 恰好一次 setter 与一次实际 rebuild。嵌套 read trace 不是多次原生重建。
4. 产品在 detached、immediate 和 rebuilt 阶段的矩阵及五点检查确实执行；**脚本不能从公开返回值导出各次原生 MathPoint 数值**。保存后与独立 reader 的五点原生数值、诊断完整性仍须受审计只读探针补齐；不得以 Python 对矩阵相乘结果伪造原生观测。
5. 原始组件持久引用在独立 reader 中唯一解析到同一实例的证据。当前公开 census 能重新发现名字/来源/配置/矩阵，**不等同于**独立重开后按 writer 原引用解析。脚本显式不声称已验证这项。
6. immediate → rebuilt → saved → reopened 阶段一致，源件、锚定实例、空配合、配置及文件摘要不变。保存后同进程直接读回、退出错误、首错与清理错误原件均保留。
7. 补原生负控：未知/预旋转起点、外来同形件、配置切换、租约丢失、持久引用错指、工厂修复/错误点映射、重建漂移、保存失败、旧位姿重开和错误实例。不得为造负控而向真实组件写镜像或反序矩阵；优先 detached 或 mock 层检验。

只有补齐上述专项、普通 CI 和独立复核后，才考虑整合；本候选不合 main、不发版、不清理，清理人唯一为 Codex。

## 本地复跑

```sh
PYTHONPATH=src:tests python -B -m unittest test_assembly_pose_eccentric test_pose_eccentric_runner test_assembly_pose test_pose_reopen_public test_plan_component_pose
python -IB scripts/ci/verify-sdk-types.py
PYTHONPATH=src:tests python -B -m unittest discover -s tests
```

新增测试覆盖：手算偏心点、合法刚体反序拒绝、转置/错支点/单位错/镜像/缩放/剪切/尾槽/bool/NaN、预旋转前拒绝、跨 profile 票据与超时/旧戳等原有守卫、部分失败边界、CLI/SDK/MCP 成功与伪造响应、Windows 脚本非 Windows 预检、宿主不符、重开漂移、固定请求序列、首错与清理分离及不覆盖证据文件。
