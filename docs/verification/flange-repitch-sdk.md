# 保存并倒角后再改法兰孔距

[独立 SDK 场景](../../scripts/ci/verify_flange_repitch_sdk.py)从[已倒角的法兰](flange-sections-sdk.md)开始。固定源 SHA-256 为 `0cd4ca745a9345d30e50eade2f7f02d003981567bbaf61b50c87631c4231fdb6`。外层先准备两个独占空宿主，按阶段串行启动，保留原始回执及退出结果。

```python
from verify_flange_repitch_sdk import SOURCE, run_stage

saved = run_stage(writer, path, SOURCE, record, source=source)
# 确认第一阶段清场后，在独立新宿主只读打开保存件。
checked = run_stage(reader, path, saved, record)
```

source 为原件绝对路径。path 为尚不存在的 SLDPRT 绝对路径，写入阶段独占创建副本。record 接收 `sdk=reply.raw`。脚本依赖 verify_flange_sections_sdk.py、verify_flanged_hub_sdk.py、verify_disk_grid_sdk.py、verify_hub_pitch_sdk.py、verify_grid_sdk.py 和 verify_hub_sdk.py。也可通过 `--endpoint "$endpoint" --source "$source" "$path"` 或 `--endpoint "$endpoint" --read-sha256 "$saved" "$path"` 调用。

1. 重新枚举草图，确定唯一六段已吸收的 Front 草图，按四个 Ø3 孔心位置取得本次引用。一次 `sketch.set_grid` 将 10 × 10 mm 改为 12 × 12 mm。依次修改宽度、恢复 X 中心、修改高度、恢复 Y 中心。直径不变，不调用直径驱动。最终保持 (20,20) mm 轴心，允许中间偏心，无永久对轴约束。
2. 核对四步进度、新戳和新孔心引用。写前、写后及独立只读重开分别检查单实体、原轴台和沉孔、正交横孔、安装孔和倒角。重复八方位 88 个截面查询及 20 个孔系净距查询，安装孔坐标跟随孔距。移动等径贯穿孔的体积差须小于 0.0001 mm³。
3. 核对源件和副本文件摘要后只保存一次。使用 document_after 核实保存后已清除修改标记。关闭后再次核对摘要，读回阶段重新发现草图和孔心，禁止复用旧句柄。首错停止，超时不重试，不自动丢弃或保存部分结果。

离线命令为 `PYTHONPATH=src:tests python -m unittest test_flange_repitch_sdk test_flange_sections_sdk test_flanged_hub_sdk test_disk_grid_sdk test_hub_pitch_reopen_sdk`。Windows 公开 SDK 改距、保存和独立新进程只读重开均通过。保存件 SHA256 为 9b067abb66eba1a12e09b5fb5365222200645f7900dc94876e43746f4c9228aa，源件不变。
