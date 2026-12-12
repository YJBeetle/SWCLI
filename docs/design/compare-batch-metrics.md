# 对照批处理预估值与原生质量属性

在装好 SWCLI 开发依赖的检出中，将已核验来源的原始 ZIP 解压至独立目录。传入含 `report.json` 的整份回执目录。脚本只读本地文件，不启动守护进程或 SOLIDWORKS。

```sh
python -I scripts/dev/compare-batch-metrics.py /path/to/receipt/batch-contour-reference
```

支持三步计划，即前视矩形、简单多边形或胶囊草图，引用该草图的正 Z 凸台拉伸，最后保存。普通计划使用 `plan.json`。带 SCAD 审计的回执使用 `scad-plan.json`，同时核对 `scad-audit.json` 中的计划、零件和逐步请求记录。两种情况均须匹配真实批次命令的计划路径。脚本调用 [estimate-batch.py](estimate-batch.md) 对该计划做离线预检和解析预估。

## 判定规则

- 校验成功报告及清场字段、零件 SHA-256、实际请求与响应字节摘要、请求顺序与参数、会话、文档、租约、更新戳及草图 ID 绑定。要求拉伸结果为单实体、保存成功、关闭后目录为空，重开同路径后实际只读且已解析。重开后的文档、草图、特征 ID 必须更新，并对应同一草图和凸台的名称、归属及定义。
- `writer-metrics.json` 对应写入保存后的文档，`metrics.json` 对应重开文档。每份测量须有独立请求、成功退出、正确文档身份及一个实体。汇总与该实体的读数须一致。`report.json` 的 `business.metrics` 只复述重开值，不能补作写入实测。
- 输出 `writer` 与 `reopened` 中的 `measured` 为归档实测值，`delta` 等于实测减预估。体积、表面积、重心三轴分别以 mm³、mm²、mm 为单位，每项绝对偏差上限为 1e-6。截面积仅作预估，未从实体另测。
- 退出 0 对应 `match`，要求两阶段数据完整且全部在容差内。退出 1 对应 `mismatch` 或 `incomplete`。前者表示存在超差，后者表示重开符合但缺写入实测，此时 `writer` 为 null。退出 2 表示必要文件缺失、输入无效或证据矛盾，错误写入标准错误。

这是归档内部一致性检查。脚本没有独立解析 SLDPRT 实体或逐边重建草图，也不能凭同包摘要证明来源可信。生命周期字段来自已有报告，不另行观察进程退出。

## 三份历史回执

在独立临时目录回放的 ZIP 名称和完整 SHA-256 见 [测试清单](../../tests/test_compare_batch_metrics.py)。可用下列命令复核，环境变量指向包含 `next`、`next2` 的私有归档目录；未提供时跳过三项原件测试。

```sh
SWCLI_BATCH_METRICS_ARCHIVE=/path/to/vm-stage PYTHONPATH=src:tests \
  python -m unittest test_compare_batch_metrics
```

| 回执 | 写入 | 重开体积偏差 mm³ | 重开表面积偏差 mm² | 重开各轴最大绝对偏差 mm | 整体 |
| --- | --- | ---: | ---: | ---: | --- |
| batch-contour-reference | 体积和表面积偏差 0，重心最大偏差 8.91e-16 mm | 0 | 0 | 5.94e-16 | match |
| batch-polygon-reference | 缺写入实测 | 0 | 0 | 1.11e-15 | incomplete |
| scad-rectangle-parameterized | 缺写入实测 | −1.82e-12 | −4.55e-13 | 8.28e-16 | incomplete |

## 新三步验收的写入测量

矩形、由 OpenSCAD 生成的矩形和 L 形三步验收在保存成功、关闭写入文档前，按原文档 ID 独立调用一次 `document measure`。输出为 `writer-metrics.json` 及对应的 `.intent.json`、`.exit.json`、`.stderr`，批次仍只发出三条请求。脚本核对保存后文档状态、单实体汇总与逐体读数、测量到关闭之间的文件摘要，重开测量还须使用不同请求 ID。原有胶囊单独测量流程和四步特征检查流程保持原样。

上表是旧实验的实际结果。用临时副本、模拟写入测量和原始重开回执可检查新旧工具格式兼容性，不补记历史实测。新三步验收仍需用新原件核实两个测量阶段。
