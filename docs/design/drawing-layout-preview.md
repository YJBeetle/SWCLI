# 工程图视图外框预览

在含 SWCLI 依赖的 Python 环境中，从源码根运行。标准输出为独立 SVG。脚本只读本地证据，不连接服务、不打开 CAD、不执行移动。输入不匹配时返回 2，错误写入标准错误。

## 查看实际移动和只读重开

将公开验收原件解包，指定包含 `report.json`、`reader/` 和四个模型文件的目录。

```sh
python -I scripts/dev/preview-drawing-layout.py public-view-move > observed.svg
python -I scripts/dev/preview-drawing-layout.py public-view-move \
  --translate 'Drawing View1' 160 -130 > outside.svg
```

用运行 `49022047789` 的 `public-view-move` 实测，横向 A4 纸面为 297 × 210 mm。蓝色短虚线为移动前外框，绿色实线为独立只读重开的外框。视图位置由 (148.5, 125) 变为 (149.5, 125) mm。重开后外框左下为 (137.3, 90.8)，右上为 (161.7, 159.2)。第二条命令在重开结果上继续推演，外框越过下边和右边并标红。

此目录模式仅支持该单右视图移动场景。复用公开验收脚本检查四份文件的摘要与预期几何，核对两次会话、回执结构、图纸和源模型身份、移动快照、重开只读状态。图中不叠加同目录三视图拒绝用例。校验只约束输入间的一致性，不能鉴别证据来源或替代完整原生调用审计。

## 从单份观测推演

```sh
python -I scripts/dev/preview-drawing-layout.py refusal/evidence/view-reader/worker.json \
  --translate 'Drawing View3' -50 0 > overlap.svg
```

单文件沿用[布局检查](drawing-layout-check.md)的生成、只读检查或重开记录。原件 `48998737128` 三视图最小净距约 37.6 mm，第三个外框左移 50 mm 会与第一框重叠。相接、重叠和分离按原始数值判断，图上文字有舍入。SVG 的 `metadata` 包含各外框、纸边净距和两两关系的 JSON。

坐标以纸面左下为原点，向右和向上为正，LL 和 UR 分别为外框左下与右上。可选的一次平移按完整视图名和毫米增量指定，长虚线表示推演，图面自动缩放以容纳越界范围。只移动指定的轴对齐外框，不模拟派生视图联动。图上不含模型实体、标注或打印边距，不能据此断定实际干涉、打印效果或原生移动可行性。
