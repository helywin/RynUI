# 淡化字形与光标的透明组合成

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `opened` 原截图中，字形与 1px 光标在各自同一个 25% 透明组内按顺序写入。独立字形遮罩、光标物理边界及实际绘制顺序确认了 3 对字节不同的像素，其中 2 对在弹层阴影下。
- 36×27 定向区域的 3 项差异归零。两端分别只擦除同一个字形像素，并保留真实光标颜色，均新增 2 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 49/49。完整 pilot 和真实故障注入待验收。
