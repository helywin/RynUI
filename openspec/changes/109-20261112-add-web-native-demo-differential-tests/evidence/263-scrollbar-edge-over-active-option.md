# 滚动条圆角覆盖高亮选项底色

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-mounted` 原截图中，滚动条边缘的独立覆盖率均为 80/255。先验证白底和选项的 4% 黑色填充完全覆盖像素，按两端各自的 RGB8 写入顺序复算得到 206 和 207。
- 15×8 像素区域从 1 项差异降到 0 项。保留选项底色并分别移除任一端的滚动条贡献，两端各新增 4 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 53/53。完整 pilot 和真实故障注入待验收。
