# 法兰倒角双侧距离与裁剪截面

[只读 SDK 场景](../../scripts/ci/verify_flange_sections_sdk.py)限定[公开倒角](flange-chamfer-public.md)保存件的独立副本，SHA-256 为 `0cd4ca745a9345d30e50eade2f7f02d003981567bbaf61b50c87631c4231fdb6`。调用前保持新宿主空闲，不预先打开文件。随同提供 verify_flanged_hub_sdk.py、verify_disk_grid_sdk.py、verify_hub_pitch_sdk.py、verify_grid_sdk.py、verify_hub_sdk.py。

```python
from verify_flange_sections_sdk import run_stage

digest = run_stage(client, path, record=record)
```

path 为绝对 SLDPRT 路径。可选回调接收 `sdk=reply.raw`。脚本按摘要核对、只读 resolved 打开、核对文档身份和更新戳，成功后关闭并复查空宿主与文件摘要。首错抛出，由监督程序保留回执和清场。也可使用 `python verify_flange_sections_sdk.py --endpoint "$endpoint" "$path"`。

## 预期

以 (20,20) mm 为轴心，锥面满足 r + z = 19 mm，4 ≤ z ≤ 6 mm。检查单体体积 4157.027332 mm³、锥面及原孔系，再从 0° 起每 45° 取样。四批最近点查询共 108 点。

1. 指定锥面，在 z = 4.5、5.5 mm 处分别沿外法向偏移 ±0.25 mm。核对回投点、无符号距离、外法向及带符号投影。
2. 指定锥面，对 z = 4、6 mm 边界点及沿母线延伸至 3.75、6.25 mm 的点取最近点。延伸点须落回对应圆边，距离为 0.25√2 mm。
3. 查询全体面。原锐边 (r,z) = (15,6) mm 的距离为 √2 mm，邻近旧端面与外壁的 (14.5,6)、(15,5.5) mm 距离均为 0.75√2 mm。核对最近点位置，拒绝原锐边残留或并列最近面。
4. 沿用四安装孔及两正交横孔的 20 点净距和孔壁检查。面几何另核轴孔和沉孔。

坐标和距离检查容差为 0.000001 mm，法向比较采用同量级无量纲容差。有限样点不证明所有角度的全局误差上界，也不证明跨进程原边身份。已用新副本通过公开 SDK 四批 32、32、24、20 个点的原生核对。源件与副本摘要均未改变，CAD 与守护进程自然退出。原始归档 SHA256 为 `c4ff8d3096036aafdbf603adadbaa8140f24c60b0b57a36e0c6136a1e8ee16a4`。

离线命令为 `PYTHONPATH=src:tests python -m unittest test_flange_sections_sdk test_flange_chamfer test_flange_reopen test_flange_chamfer_probe test_flanged_hub_sdk test_hub_sdk`。
