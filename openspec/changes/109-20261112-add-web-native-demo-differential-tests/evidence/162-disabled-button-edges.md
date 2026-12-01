# Disabled Button 边缘混合

锁定 Chromium 与独立 Skia 方框控制确认，Disabled Button 的填充到达描边中心线，再绘制描边。原生使用完整外框填充和独立描边。差分只在两端像素均精确匹配独立计算的本端 RGB8 时接受这种差异。官方参考和阈值保持原值。

Linux `linux-gcc-release` 构建 `rynui_demo_differential_calibration` 成功。定向 Python 回归 18/18 通过。复用真实 Linux 原生和 Chromium 回读，候选解释了两个角部条带全部 44 个不同的像素编码。改动其中一个灰度编码后，局部可见贡献检查报错。

本次只复验 Disabled Button 的定点像素，完整的 Button、Select 和 pilot/meta 仍待验收。
