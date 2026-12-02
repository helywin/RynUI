# 弹层阴影覆盖焦点框的白底

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-mounted` 原截图中，两端的焦点绘制回放都证明该处底色为白色。完整弹层阴影合成回读在两端分别验证了 244 和 243。
- 焦点框右上角的 12×11 像素区域从 1 项差异降到 0 项。分别擦除任一端的同一个取样像素，均新增 4 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 50/50。完整 pilot 和真实故障注入待验收。
