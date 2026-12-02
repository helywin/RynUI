# 弹层阴影覆盖半透明提示文字

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `async-mounted` 采样中，提示文字和弹层阴影依次写入同一个透明绘制层。独立 Chromium 回放核对绘制前的清空状态和字形墨迹，合成后与原截图一致。
- 22×22 像素区域从 1 项差异降到 0 项。取样灰度在 Web 和原生分别为 214 和 213。保留阴影并分别移除 Web 和原生的同一个字形像素，各新增 4 项差异。
- 锁定 Windows Python 的 layered comparison 91/91、shape witness 53/53。Node 语法检查通过。完整 pilot 和真实故障注入待验收。
