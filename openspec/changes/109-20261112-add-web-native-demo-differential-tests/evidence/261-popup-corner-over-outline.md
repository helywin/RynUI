# 弹层圆角覆盖多选框边线

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-mounted` 原截图中，独立绘制回放验证了弹层下方的灰色边线。在这个底色上按两端实际顺序复算弹层阴影和白色圆角，取样像素分别为 237 和 236。
- 35×16 像素区域从 2 项差异降到 0 项。分别擦除任一端的同一个取样像素，均新增 4 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 51/51。完整 pilot 和真实故障注入待验收。
