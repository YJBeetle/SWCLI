# 简体中文孔表实例的原生验收

范围为预装并激活的 SOLIDWORKS 2025 SP5（33.5.0）、Windows 11 原生 AMD64、实际应用语言 `chinese-simplified`，以及单张 GB A4 图纸上的一个孔表和两个贯穿孔。安装自带的 `gb.drwdot` 在本轮实测为 IPS、十进制英寸、两位精度。中文模板与安装件分别核对摘要及签名后才进入业务。

`scripts/ci/diagnose-drawing-exit-x64.py --chinese-hole-table` 在独占交互会话内生成合成样件，随后使用两个新 CAD 进程分别写入和读取。写入固定使用已安装 wheel 的孔表实现，另存 `true/0/0`。独立进程以实际 resolved 只读模式打开另存件及零件引用，验证三个视图、原生 `HoleTableFeat` 与唯一 Type 1 注解。A1/B1 分别读回 4 mm/6 mm 孔径，中文表头和贯穿文本与实际几何及两位显示一致。读取前后更新戳和文件摘要相同。

样件生成、写入、独立读取三个 CAD 均自然退出 0，受监督的三个 Python worker 和外层均实际退出 0。Windows 虚拟环境的重定向进程会与 Python worker 使用不同 PID。本次入口直接启动同一基解释器，保留该虚拟环境及安装态产品，并在 CAD 准入前核对实际父子进程。

| 原件 | SHA-256 |
| --- | --- |
| `workstation-hole-zh-cn-8e652110-run1/original.zip`，首次 PID 核对失败 | `3837ba5069925002518f12dc91372039bca9a9ebbbac9a5515f2d739b6c2cbdd` |
| `workstation-hole-zh-cn-90268fe3-run1/original.zip`，自定义毫米模板在写入前被拒绝 | `da11b1a02f9ba61f28fdcb92ea1343f53f86c1a321d81f9e9498060321bd1314` |
| `workstation-hole-zh-cn-90268fe3-run2/original.zip`，通过 | `948d73658a2263731d06b2973d2b8dcfd51d20d13cff0d409bcb07843205b063` |
| 通过轮另存工程图 | `05ef81266f5fb1263666278958308c3009f7361b46b8d4b5a54daac7d15d8216` |
