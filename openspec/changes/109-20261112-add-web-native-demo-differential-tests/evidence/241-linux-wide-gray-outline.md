# Linux 100% 的宽描边取证

- Select `initial` 滚动区域的 340×32 多选框由 Chromium 根图层 24 的第 4 条命令描边。100% 路径接受该实测尺寸，150% 保持原尺寸上限。
- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141.0.7390.37 的原截图回放中，348×40 区域由 4 项降至 3 项，独立验证 16 个两端字节不同的像素。在任一侧擦除一个有描边的像素均触发额外失败。
- 实际 Chromium 回归 1/1，Python shape witness 46/46，OpenSpec strict 109/109。完整 pilot 待复验。
