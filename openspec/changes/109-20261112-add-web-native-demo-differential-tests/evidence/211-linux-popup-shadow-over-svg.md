# Linux 弹层阴影覆盖正式图标

- 使用锁定 Chromium 141 与 Linux GCC Release、Vulkan、独立 Wayland 的实际 `virtual-mounted` 归档图像。基于已核对的 SVG 和原生字形覆盖、白色底材，以及完整软阴影源序，136 个样本逐码符合各自 RGB8 合成，84 个样本在两平台间编码不同。
- 单个图标的局部诊断由 11 降至 5，剩余诊断仍报告。分别擦除 Web 和原生的同一像素，贡献平面检查均能检出。逻辑回归 `tests/demo_differential_layered_tests.py` 77/77，固定版参考与阈值未改。
- 本结果仅覆盖具备完整来源证明的 1× 图标和阴影合成。附近文本、焦点描边、整页 pilot 与 meta 仍需各自复验。
