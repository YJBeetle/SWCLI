# 从 main 启动专项验收

在 GitHub Actions 中手动选择 `main` 和下表中的一项。未列出的开关保持默认值。普通推送不启动这些原生验收。表中的旧分支名仅用于查找历史证据，统一省略 `codex/` 前缀。

| 原分支 | 入口 | 输入 |
| --- | --- | --- |
| swcli-topology-references | ci.yml | `main_acceptance=topology` |
| swcli-assembly-mates-active | ci.yml | `main_acceptance=assembly-targets`，只读 |
| modern-api-integration | ci.yml | `main_acceptance=modern-api` 和 `native_full=true`，启用契约、双配置和 STL 检查及跟踪 |
| docprops-detailing-next | ci.yml | `detailing_public_gate=true`，验收工程图线条默认值 |
| docprops-units-expanded | ci.yml | `units_calibration=true`。写入诊断另选 `units_write_calibration`，公开验收另选 `units_public_acceptance`。公开写入仍需已审核的有限范围 |
| docprops-calibration-performance | document-preferences.yml | `docprops_expected_head` 填完整主线 SHA。内部选 `docprops_calibration`，公开选 `docprops_public` 并指定 `docprops_public_scope`，二者互斥 |
| docprops-table-defaults | table-defaults.yml | `table_defaults_calibration=true`，`table_defaults_head` 填完整主线 SHA，按范围选择 `table_defaults_mode` 和 `table_defaults_document_types` |
| swcli-step-export-options | step-export.yml | 默认运行公开导出与独立回读。仅诊断历史原件时选 `native_step_import_diagnostic=true` 并在 `native_step_import_head` 填完整主线 SHA |
| swcli-revolve-feature-next | 本地 Windows | `scripts/ci/verify-revolve-partial-next.py --local-windows`，单例、矩阵或对照 |
| revolve-120-three-planes-20261130 | 本地 Windows | 先用上述脚本的 `--observe-120-plane-reference` 生成对照，再用 `scripts/ci/verify-revolve-public.py --angle-120-plane` 和 `--plane-control-dir` 读同平面的对照 |

原来使用 `native_topology_targeted` 的调用方应改用表中的选择项。只设 `native_full=true` 不启用现代 API 专项检查。本地旋转脚本仍要求干净检出、`HEAD` 与本地 `refs/heads/main` 均等于 `--expected-head` 的完整提交号，并核对 `--wheel` 和 `--wheel-sha256`。偏轴专用入口不在此表范围内。

## 历史原件

切换分支不会延长 Actions 原件保留期。迁移时，装配目标、文档偏好公开验收、表格默认值公开验收和 STEP 原件诊断分别依赖的 GitHub artifact 13535673155、13538635862、13591813168、13591430613 已无法下载。依赖这些原件的步骤会停止。公开 STEP 导出与回读不使用该诊断原件。

审计历史运行时保留其原分支名、工作流身份、提交和摘要。新的内部验收需单独审核并更新相应证明，不能用本地同名文件代替 GitHub 原件。工作流校验通过不代表原生验收通过。

## 无 CAD 的日常检查

主线推送在 Windows 的两个 Python 版本上分别运行全部测试。每个版本按模块分到两个独立进程，任一失败即阻止后续验收。开发分支仅修改现有测试模块或新增测试模块时运行这些模块及 CLI、协议、传输、进程和导出等基础检查。比较基线为分支与 main 的共同祖先，涉及产品代码、脚本、删除测试或无法确定范围时运行全部测试。手动工作流和版本标签沿用完整的 unittest discovery。
