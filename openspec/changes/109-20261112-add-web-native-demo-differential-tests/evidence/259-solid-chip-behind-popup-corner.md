# 弹层圆角下的多选标签底色

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-mounted` 原截图中，多选标签的 6% 黑色填充完全覆盖一个取样像素。用实际图元和裁剪验证标签底色后，两端的弹层阴影和圆角填充分别复算为 239 和 238。
- 68×17 定向区域从 4 项差异降到 2 项。分别擦除任一端该像素，均新增 4 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 50/50。完整 pilot 和真实故障注入待验收。
