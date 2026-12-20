# 前视平面混合轮廓

开发版沿用 `sketch.contour`。省略 profile 仍只接受原水平长圆。显式选择 mixed 后可按顺序提交 2 至 64 段，至少各有一条直线和一条圆弧。起点和后续端点均为草图局部毫米坐标，圆弧还需圆心和方向 cw 或 ccw。最后一个端点必须精确回到起点，不自动补线。只支持单条闭环。

例如在已有可写零件上创建带半圆缺口的 20 × 20 mm 轮廓。DOC、LEASE、STAMP 应来自同一会话和文档。

```sh
swcli --session modeler sketch contour --plane front --profile mixed \
  --start-mm '{"x":0,"y":0}' \
  --segments '[
    {"kind":"line","end_mm":{"x":20,"y":0}},
    {"kind":"line","end_mm":{"x":20,"y":20}},
    {"kind":"line","end_mm":{"x":15,"y":20}},
    {"kind":"arc","end_mm":{"x":5,"y":20},"center_mm":{"x":10,"y":20},"direction":"cw"},
    {"kind":"line","end_mm":{"x":0,"y":20}},
    {"kind":"line","end_mm":{"x":0,"y":0}}
  ]' --document "$DOC" --lease "$LEASE" --if-update-stamp "$STAMP" --json
```

SDK 使用 client.sketch.contour 的 profile="mixed" 参数，MCP execute 的 parameters 使用同名字段。请求会校验端点、半径、退化、自交和相切歧义，按完整圆包络保守限制在 ±1000000 mm。返回有符号面积、周长、草图 ID 和按请求顺序匹配的原生几何。检查 geometry_verification.native_closed 和新文档戳。失败后先读取当前模型，避免重复写入。

不创建驱动尺寸，不保证完全定义。暂不支持三点圆弧输入、同一草图多环或混合轮廓批量拉伸估算。长圆专用深度编辑仍有独立限制。

## 原生证据

SOLIDWORKS 2025 SP5 上复用双配置合成件副本。mixedwrite01 通过宿主操作入口在同一零件上分别创建上述六段内凹轮廓与一条直线加逆时针半圆的 D 形轮廓。两者均由原生直线及圆弧构成，闭合检查通过。另行显式保存，错误和警告均为 0。

mixedread01 在新进程中只读打开同字节副本。按名称定位两个草图，重新读取端点、圆心、旋向、半径、长度和闭合状态。更新戳保持 265，文件摘要未变，两次 CAD 与任务均正常退出 0。归档回放入口为 scripts/ci/check_mixed_contours.py。CLI、SDK、MCP 另有便携接线测试，未分别执行原生端到端写入，未验证下游拉伸。
