# 弹层阴影覆盖图标边缘留白

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-drafted` 原截图中，浏览器图标范围与阴影相交。两端已定位的图标栅格在取样像素均为零，完整阴影复算在 Web 和原生分别为 248 和 247。
- 17×22 像素区域的差异从 2 项降到 0 项。分别向 Web 和原生的同一留白像素写入额外墨迹，新增 4 项和 5 项差异。
- 锁定 Windows Python 的 layered comparison 90/90、shape witness 53/53。完整 pilot 和真实故障注入待验收。
