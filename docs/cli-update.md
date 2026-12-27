# SWCLI 命令行更新

从 v0.3.1 开始提供更新命令。v0.3.0 不包含此命令。首次安装请从 [GitHub Releases](https://github.com/YJBeetle/SWCLI/releases) 选择包含该功能的稳定版，在目标 Python 环境用 `python -m pip install --upgrade <wheel 路径>` 安装。

## 先检查，再安装

从 v0.6.1 起，`swcli -v` 和 `swcli --version` 显示本地客户端与协议版本。脚本仍可用 `swcli version --json`。`swcli update --version X.Y.Z` 指定升级目标。

```console
swcli update
swcli update --check --json
swcli update --yes
```

前两条只查询官方最新稳定版，输出当前版本、目标版本和 Python 路径。第三条才允许升级。指定版本时用 `swcli update --version X.Y.Z --yes`，将 X.Y.Z 换成实际数字，不带 v。只允许升级到稳定版，不自动降级。脚本可用 `--json` 读取 status，成功时为 available、current、newer-installed 或 updated，失败时为 error 且退出码为 1。参数错误退出码为 2。

先保存文档、退出使用同一环境的 MCP 客户端并正常停止本地 daemon。更新器会检查默认端口和所选本机端口，对已占用或超时的端口拒绝安装。它无法发现未指定的其他端口或其他主机上的进程，更新期间不要并发启动服务或运行 pip。更新器不会启动、停止或附加 SOLIDWORKS，也不会远程更新 daemon。更新后检查 `swcli version --json`，按需重新启动服务和 MCP 客户端，重新获取文档及特征引用。

## 离线更新

离线更新从 v0.6.1 开始提供。本节的 `--download-dir`、`--offline` 和 `--sums-sha256` 需要两端的更新器都支持，先运行 `swcli update --help` 确认。已有旧版若没有这些选项，沿用手工核验 wheel 和 pip 安装的流程。

在 macOS 和 Windows x64 的独立 pip 环境中，外部加载开发版更新器，以官方 0.4.0 和 0.5.0 的 wheel 与发布凭据验证旧包恢复和正常更换。Windows 对照还验证了错误摘要在安装前被拒绝，更新后命令行与托盘启动器字节不变。故意注入安装后校验故障时，更新命令返回失败且 `rollback=verified`，重新执行已装命令仍为 0.4.0。该验证没有给旧版本添加新的命令行选项。

1. 在离线电脑上运行 `swcli version --json`，记下当前客户端版本。
2. 在能访问 GitHub 的电脑上，把下例的 `OLD` 和 `NEW` 换成离线电脑上的已装版本和目标版本，格式均为 `X.Y.Z`。目标必须更高。输出目录必须尚不存在。

   ```console
   swcli update --download-dir swcli-files --from-version OLD --version NEW --json
   ```

   成功时 `status` 为 `downloaded`。可省略 `--version` 获取最新稳定版，省略 `--from-version` 时使用下载电脑的版本。命令核对两版的 GitHub 发布信息、附件大小与摘要、原生验证记录和 wheel 后，分别写入 `swcli-files/vOLD/` 和 `swcli-files/vNEW/`。不检查本机端口或更换下载电脑的安装。

3. 将目录复制到离线电脑。通过**独立可信渠道**传递输出的 `sums_sha256` 两个值。也可在可信电脑上从对应官方 GitHub Release 的 `SHA256SUMS` 附件读取 GitHub 提供的 `digest` 并去掉 `sha256:`。它们分别是两份清单文件的摘要，顺序为已装版、目标版。不要从待安装目录自行计算这两个值作为信任依据。离线端无法联网确认来源。

4. 在离线电脑上将 `NEW`、`OLD_SUM`、`NEW_SUM` 换成上述版本和两个 64 位十六进制摘要，先检查。保存工作并退出相关客户端、停止本机 daemon 后再安装。

   ```console
   swcli update --offline swcli-files --version NEW --sums-sha256 OLD_SUM NEW_SUM --check --json
   swcli update --offline swcli-files --version NEW --sums-sha256 OLD_SUM NEW_SUM --yes --json
   swcli version --json
   ```

检查核对两版 `SHA256SUMS`、`provenance.json` 和 `swcli-X.Y.Z-py3-none-any.whl`，不会发起下载或连接 daemon。缺件或摘要不一致会停止。安装时重新校验，使用同一批已核验字节暂存、检查安装内容并在必要时回退。仅安装时检查本机端口。两种模式都不自动补装依赖。

## 验证和限制

- 适用于标准 pip 安装的客户端，建议使用独立虚拟环境。源码检出、可编辑安装、非标准目录、由系统管理的环境及固定版本镜像请沿用原有安装流程。
- 在线更新和准备离线目录时需要访问 GitHub API 和发布附件。下载超时会指出当前查询的版本或正在下载的附件。校验当前与目标 wheel 的 GitHub 文件摘要、SHA256SUMS、provenance.json 中的版本、仓库、原生验证标记和包摘要。信任来源为官方 GitHub Release。未使用独立的代码签名服务。
- 本机原包必须可获取，安装文件必须与原版一致。更新时不替换启动器、不自动安装其他依赖。启动器有变化或依赖不满足时请在目标环境用 pip 手动升级。
- 安装时通过 pip 在当前环境的临时目录暂存新版，保留原启动器及其卸载记录。替换后使用新进程检查版本、SDK、已安装的 MCP 组件、包文件和 pip 依赖。没有自动执行 CAD 操作。

## 恢复

切换出错时按相反顺序恢复原目录并复核，JSON 中的 `rollback=verified` 表示已恢复，原命令仍返回失败。若返回 `rollback=failed`，保留 `recovery_wheel` 指向的旧包。先把它复制到环境之外，退出所有相关进程，再用相同解释器执行 `python -m pip install --force-reinstall --no-deps <旧包路径>` 并检查版本。

目录切换包含多次重命名。断电或强制结束可能留下 `.swcli-update.lock` 和部分安装。先检查活动更新进程，保留备份并核实当前包和安装记录。无法判断时在新虚拟环境重新安装原版，确认工作正常后再移除旧环境。不要直接清空锁目录。
