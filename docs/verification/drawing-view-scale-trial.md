# 独立右视图比例试验

这是仅针对本次生成件的私有 Windows x64 验证。公开 CLI、SDK、MCP 和只读预检的授权范围保持不变。没有用户文件参数，也不接受指定视图、比例或覆盖路径。

## 依据和预期

[历史运行 48998737128](https://github.com/YJBeetle/SWCLI/actions/runs/48998737128) 的单视图只读原件显示，空白横向 A4 纸的右视图使用图纸比例 2:1，未使用父视图比例，类型为 7，中心为 (148.5, 125) mm。旧运行验证了移动。下述比例写入需要新的原生回执。

1. 先生成带投影依赖的三视图。用独立只读进程复核一主两从、对齐关系和缩放阻塞。拒绝阶段须在空宿主内停止，不能打开文件、写入或另存。该阶段 worker 和矩阵退出 1，三次 CAD 必须全部自然退出 0。只有首错、原件、调用轨迹、清场和数值退出都通过离线审计，才继续。
2. 重新生成带孔板及没有投影关系的单个右视图。生成、只读预检、写入、只读重开各使用独立 CAD 进程。预检中的 90% 假设目标仍因继承而拒绝。私有写入只允许无锁定、无对齐、无依赖、无父视图、无标注与模板障碍的已知样件。写前连续两次核对引用、活动文档、图纸、模型路径、视图身份、更新戳及原件 SHA。
3. 一次设置 [UseSheetScale](https://help.solidworks.com/2021/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IView~UseSheetScale.html) 为 0，读回解除继承并再次确认目标后，一次设置 ScaleDecimal 为 1.0。一次 EditRebuild3 后同时验证 [ScaleRatio](https://help.solidworks.com/2024/english/api/sldworksapi/SolidWorks.Interop.sldworks~SolidWorks.Interop.sldworks.IView~ScaleRatio.html) 为 1:1、变换比例为 1、图纸仍为 2:1。无位置写入，任何不确定结果均停止且不重试。
4. 对 8 × 30 mm 的右向投影，检查视图中心、方向矩阵、零件及配置保持不变，变换 X 平移量由 156.5 变为 152.5 mm。历史 GetOutline 每边比理论投影多 4.2 mm。本试验假设该 A4 边距固定，故目标外框为 (140.3, 105.8, 156.7, 144.2) mm，长度容差 1e-8 m。此处是可被实测否定的预期，不是任意图纸的通用公式。
5. 仅通过 SaveAs3 另存一次至全新 drilled-plate-right-1to1.SLDDRW。原图和零件字节不变，另存件关闭前后哈希相同，新的只读宿主再读两次，四次 CAD 均须自然退出 0。采集原始 worker、父进程留柄身份、原生调用、文件及所有失败回执。

## 执行与复核

仅在官方仓库、GitHub 托管 Windows x64、手动 full 首次运行、工作流与检出 SHA 和分支一致时执行。由外层工作流限定获准分支。使用已安装精确 wheel 的 CPython 3.14，含 pywin32 ≥312、jsonschema ≥4.18。输出根须尚不存在。

```powershell
python -IB scripts/ci/hosted-drawing-view-scale.py --root "$env:RUNNER_TEMP\v03-view-scale" --wheel $wheel.FullName
```

整个入口应退出 0。归档完整输出目录和 wheel。离线从可信检出的脚本复核，两条均需成功，分别传入该运行的真实 SHA、wheel、运行号与完整 ref。

```sh
for c in refusal single; do
  python -IB scripts/ci/audit-drawing-view-scale.py "$root/$c" --control "$c" --head "$head" --wheel "$wheel" --run-id "$run" --ref "$ref" || exit 1
done
```
