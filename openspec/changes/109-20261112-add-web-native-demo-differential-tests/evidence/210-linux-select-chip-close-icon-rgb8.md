# Linux 多选标签关闭图标的 RGB8 编码检查

- 使用已归档的锁定 Chromium 141 与 Linux GCC Release、Vulkan、独立 Wayland 实际图像，复验 Select 的 `initial` 多选样例局部。两侧的官方 SVG 和原生字形证据确认同一图形、视口与覆盖掩码。40 个非零样本符合实际 6% 黑色标签底和 45% 黑色图标各自的 RGB8 合成结果。
- 同一组采集的局部诊断由 3 降至 0，覆盖量、轮廓距离和投影检查均通过。分别擦除 Web 和原生的同一个图标像素均产生精确编码失败。逻辑回归 `tests/demo_differential_layered_tests.py` 76/76，阈值和参考未调整。
- 此次证据只覆盖该局部及指定栅格路径。整页 pilot、meta 和 Windows 分平台验收仍需独立结果。
