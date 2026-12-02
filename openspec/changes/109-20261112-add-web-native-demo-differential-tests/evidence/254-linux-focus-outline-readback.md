# Linux 焦点框使用实际 Vulkan 回读

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `opened` 原截图中，独立原生焦点框控制与顶部 2,112 个原生像素逐字节一致。CPU 回放在其中一个边缘像素的绿色通道偏差 1。比较器按已验证的原生图元参数，通过私有 Wayland 独立回读焦点框。
- 268×10 定向区域的 5 项差异归零。Web 和原生任一端擦除该边缘像素，均新增 6 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 49/49。完整 pilot 和真实故障注入待验收。
