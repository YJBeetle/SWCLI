# 离线预检装配体组件姿态

在装有开发依赖的仓库根目录运行。以下示例让组件绕穿过自身原点、平行于装配体 Z 轴的直线按右手定则转 90°，再沿装配体坐标轴平移 (+5, −2, +1) mm。

```sh
python -I scripts/dev/plan-component-pose.py - <<'JSON'
{
  "current_transform": [1,0,0, 0,1,0, 0,0,1, 0,0,0.025, 1,0,0,0],
  "rotation": {
    "axis_root": [0,0,1],
    "pivot_root_mm": [0,0,25],
    "angle_deg": 90
  },
  "root_translation_mm": [5,-2,1],
  "local_points_mm": [[0,0,0],[10,0,0],[0,10,0],[0,0,10]]
}
JSON
```

可用 UTF-8 JSON 文件路径代替 `-`。输入上限 1 MiB。成功退出 0 并将结果写到标准输出，参数错误退出 2，诊断写到标准错误。

## 坐标与顺序

- `current_transform` 和 `expected_transform` 都按生产端 `Transform2` 的 16 个数排列。前 9 个数按行给出组件局部 X、Y、Z 轴在根装配坐标系中的方向。接下来的 3 个数是组件原点在根装配坐标系中的位置，**单位是米**。末 4 个数必须为 `[1,0,0,0]`。脚本按绝对容差 1e-10 检查基向量的点积和正行列式 1，拒绝缩放、镜像、剪切和退化基。
- `rotation` 与 `root_translation_mm` 至少填写一项。省略的运动按恒等变换处理。非零方向向量 `axis_root` 自动归一化，支点 `pivot_root_mm` 是旋转前的根坐标，单位毫米。方向翻转或角度取负都会反转旋向。
- 局部点先按行向量公式 `p_root = p_local × R + 1000 t` 映射到根坐标系，单位毫米。绕支点 q 旋转后再加根坐标位移 d，所得位置为 `q + Rot(p_root − q) + d`。基向量只旋转，不加位移。若支点偏离组件原点，组件原点也可能沿圆弧运动。
- `local_points_mm` 是非空局部点列表。缺省取示例中的四点。`current_root_points_mm` 与 `expected_root_points_mm` 按输入顺序返回移动前后根坐标。示例的预期四点为 `[[5,-2,26],[5,8,26],[-5,-2,26],[5,-2,36]]` mm。

## 公开能力边界

结果始终标记 `offline=true`、`executed=false`、`measured=false`、`write_authorized=false`。脚本不连接 CAD，也不验证配合约束、碰撞、组件身份或实际可写性。它不产生操作票据。

`public_boundary` 说明[现有公开姿态操作](../verification/component-transform-preview.md)仅覆盖 `generated-cylinder-pair-v1` 的指定浮动实例与固定运动。即便计算值相同，公开移动仍需原有生成记录、租约、更新戳和一次性预览票据。自定义变换和任意已重开装配体均未开放写入。

## 已有原生记录交叉核对

[运行 49016811463](https://github.com/YJBeetle/SWCLI/actions/runs/49016811463) 的私有生成试验执行提交为 `38d3443aaab3cc19cec0e0898f358bbfbcb98068`。`v03-reopened-pose/move.json` 的 SHA-256 为 `d4407e1fb3e256ef54efab8a5b91f70c6606bb77c39845c8b06f145d9946abe1`。先用 `python -I scripts/ci/verify-reopened-pose.py --audit --output <原件目录>` 复核原始回执。

从 `free-reopen.json` 的 `result.components[1].pose` 取当前矩阵，把第 10 至 12 个数乘 1000 作为支点，使用记录中的根坐标平移和 Z 轴转角。与 `move.json` 的 immediate、rebuilt、saved、reopen 对照，16 项最大绝对差为 6.13e-17 以内。移动前两帧与重建、另存、只读重开三帧的四点按米对照，最大绝对差小于 7e-18 m。此数值核对只覆盖上述固定运动。斜轴、偏心支点及非初始朝向由离线数学测试覆盖。
