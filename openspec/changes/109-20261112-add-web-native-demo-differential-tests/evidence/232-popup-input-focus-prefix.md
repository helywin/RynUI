# 弹层内输入焦点框的绘制顺序

- Linux 锁定 Chromium 141.0.7390.37 的 Select `virtual-drafted` 中，输入焦点框在弹层圆角裁剪内绘制。验证同一 compositor layer 的白底、焦点阴影及蓝色描边顺序。比较仅使用已经证明为不透明白底的输入主体范围，外部焦点光晕继续走现有检查。
- 使用同一 Web 截图和私有 Wayland/Vulkan 原生回读复跑，332×32 逻辑像素区域从 26 项差异降到 5 项，独立核对了 37 个两端字节不同的像素。分别抹掉任意一侧见证蓝边的一个像素，两端均出现新的覆盖差异。参考和阈值未变。
- 完整 Select 浏览器 adapter 1/1，Python shape witness 42/42、layered comparison 83/83。保留剩余的焦点框差异和整套双端验收。
