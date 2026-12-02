# 弹层圆角下的白色像素验证

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `opened` 原截图中，弹层底部两个圆角覆盖 Select 描边的几何过渡带。独立描边复放确认这两个物理像素的底色均为白色，随后按已验证的弹层填充与阴影 RGB8 复算。
- 265×6 定向区域的差异从 5 项降到 1 项。任一端擦除其中一个弹层圆角像素均新增 4 项差异。比较仍使用原参考与原阈值。
- 锁定 Windows Python 的 layered comparison 88/88、shape witness 49/49。完整 pilot 和真实故障注入待验收。
