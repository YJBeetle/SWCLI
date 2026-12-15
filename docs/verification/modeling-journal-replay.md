# 成功建模日志的恢复与校验

[compact-modeling-journals.py](../../scripts/ci/compact-modeling-journals.py) 面向手动触发的主线常规全量 CI。接入位置为完整验证、清场和摘要均成功之后，上传之前。工作流需排除专项、发布和失败运行。脚本再核对触发方式、分支、`SWCLI_NATIVE_FULL=true`、`SWCLI_NATIVE_PROFILE=full`、摘要提交和各阶段状态。未通过条件时保留全部原件。脚本不涉及运行期写入逻辑。

## 从已解压的产物恢复

使用对应提交的脚本，将参数指向解包后的 `swcli-native-smoke` 目录。建议在新解包的副本上操作。

```sh
python -I scripts/ci/compact-modeling-journals.py restore --evidence-root ./swcli-native-smoke
```

每个 `*-events-modeling-smoke-*.jsonl.replay.json` 对应同目录下的最终 JSON。恢复命令按文件名推导路径，不采用索引提供的输出路径。它校验会话和最终 JSON，通过原始命令参数推导阶段，按原顺序逐项构造 running 与 completed 行，保留 Unicode、换行格式、非零返回码以及预期错误。核对原始字节长度和 SHA-256 后才发布到原日志名。不会覆盖现存日志。缺失最终 JSON、摘要不符、已有同名文件或无法安全创建时打印原因并返回非零。没有索引的旧产物无需恢复。

## 上传前的限制

只用逐字节重建完全一致的 `*-events-modeling-smoke-*.jsonl` 换取体积节省。每份日志须绑定同会话已完成且成功的最终 JSON，所有事件都能成对恢复，末行与换行完整，无多余字节，索引小于原件。未知格式、错序、截断、内容变化、文件超过 64 MiB、链接和 I/O 异常均不移动该原件。索引只包含文件名、格式版本、换行形式、计数、字节数和 SHA-256，无命令行和输出内容。

每份索引在同目录写完并核对后，才将已验证的原件改名移入同卷上传树外的全新备份目录。备份沿用相对路径，不复制第二份大日志。若发布索引后移动失败，以仍在上传目录的原始日志为准。临时备份仅存于运行器生命周期内。最终 JSON、模型、原生调用 `swclid.stderr.log` 和其余 JSONL 保持原样。既有校验和发行脚本仍按原路径读取原件。

## 离线回放

用完整 CI [#1058](https://github.com/YJBeetle/SWCLI/actions/runs/49462924083) 的产物 16850109247 在本机完整回放，归档 SHA-256 为 `58bb24591929470e7ba22ccf5751c74e272d56497eb9a2f92bb5e6c82f5e301a`。17 份日志合计 4759 组、9518 行，从 84,789,579 字节变为 6,838 字节索引。恢复后全部 618 个原始文件的 SHA-256 与归档逐项一致。原始日志在旧 ZIP 中占 3,790,862 字节，因此解包节省量不能直接计作下载节省量。

```sh
PYTHONPATH=src:tests python -B -m unittest test_compact_modeling_journals test_test_summary test_tag_release test_runtime_sets
```
