# 离线准备双孔板参数

在已安装开发依赖的仓库根目录运行。参数文件为 [feature.two-hole-plate](rectangle-with-holes.md) 的公共参数对象，也可以省略路径或用 `-` 从标准输入读取。以下示例使用标准输入。

```sh
python -I scripts/dev/plan-plate.py - <<'JSON'
{
  "plane": "front",
  "lower_left_mm": {"x": -20, "y": -10},
  "upper_right_mm": {"x": 20, "y": 10},
  "holes": [
    {"center_mm": {"x": 12, "y": 0}, "radius_mm": 3},
    {"center_mm": {"x": -12, "y": 0}, "radius_mm": 3}
  ],
  "depth_mm": 1
}
JSON
```

成功时退出 0，标准输出是一份 JSON，标明 `offline=true`、`executed=false`、`measured=false`。

- `operation` 和 `parameters` 可用于 SDK 或 MCP。参数按输入孔序保留。
- `cli_args` 是从 `feature`、`two-hole-plate` 开始的命令行参数数组。每个元素都是独立的参数，保留 JSON 字符串边界，避免用空格拼接或交给 shell 重新解析。
- `estimate` 给出[预估几何](model-metrics.md)。示例体积约 743.451332 mm³，总表面积约 1644.601776 mm²，重心为 (0, 0, 0.5) mm。孔中心距 24 mm，孔壁净距 18 mm。孔壁到左、右、下、上四边的净距分别为 (29, 5, 7, 7) mm 和 (5, 29, 7, 7) mm。

若已另行确认要创建零件，在空白、可写的原生零件上使用同一会话的实际文档 ID、租约和最新更新戳。以下 Python 片段仅组装参数，不执行命令。变量 `plan` 表示解码后的输出对象。

```python
argv = ["swcli", "--session", session, *plan["cli_args"],
        "--document", document_id, "--lease", lease_id,
        "--if-update-stamp", str(stamp), "--json"]
```

输入限制为 1 MiB UTF-8 JSON。脚本复用 CLI 严格解析、公开请求校验和双孔板几何检查。请求校验使用仅供格式检查的内部上下文，不连接守护进程，也不接受实际文档上下文。深度范围 1–50 mm，孔间及四边净距至少 1 mm。错误时退出 2，诊断写入标准错误，不输出部分计划。

脚本还会检查原始 JSON 浮点数能否经 Python 浮点解析和最短十进制表示保持数值相等。允许 `1.0000` 和 `5.0e1`，拒绝会被舍入到上限 50 的 `50.000000000000001`。即使是孔心坐标，非零毫米值在解析或换算到米时变成零也会被拒绝。此检查仅适用于本开发脚本，不改变公开命令的解析行为。

## 历史实测对照

`tests/test_plan_plate.py` 使用 `verify-public-plate-depths.py` 的三组参数，独立固定原生重开后 `document.measure` 的首个实体读数。CLI 和 MCP 的深度均为 1 mm，SDK 的深度为 50 mm。体积、总表面积和三轴重心分别按对应单位以绝对误差 1e-6 检查。原始 ZIP 为 `v03-public-plate-depths-b8dd6c4742de-01-original.zip`，SHA-256 为 `d0e6e631b52d5003e8e0a690f3a95c2fb890bce99ea77300fc53582c6cbadb4f`，记录位于 `receipt/public-plate-depths/plate-{cli,sdk,mcp}-reader-metrics.json`。测试不需要该私有归档，不会重新运行 SOLIDWORKS。任意新输入仍须单独实测。

## 用尺寸驱动对称双孔板

```sh
echo '{"width_mm":40,"height_mm":20,"pitch_mm":24,"diameter_mm":6,"depth_mm":1}' | python -I scripts/dev/plan-plate.py --symmetric -
```

五项均以毫米为单位。矩形中心在前视基准面原点，两孔等径，沿 X 轴布置，孔距按中心距计算。示例生成中心 (+12, 0)、(−12, 0)，半径 3。修改宽高、孔距、直径或深度后重新生成参数，仍检查孔间及孔到外缘至少 1 mm 的净距。输出沿用完整坐标模式，供已有公开创建操作使用。此工具不写入方程或修改已有特征。
