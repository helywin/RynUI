# 弹层软阴影叠加半透明标签边缘

- 锁定 Chromium 与 Linux 私有 Wayland/Vulkan 的独立标签及阴影控制，逐个复现了 `virtual-mounted` 的 8 个实际边缘像素。共享轮廓只提供覆盖率，每侧按自身中间颜色编码合成，实际颜色逐码校验。
- `virtual-mounted` 和 `virtual-drafted` 的两个局部从合计 22 条诊断降到 2 条。四次单侧像素改动均检出。未改变固定参考或比较阈值。
- 定向 Python 测试 113/113 通过。完整 pilot 与 meta 结论仍需实际运行。
