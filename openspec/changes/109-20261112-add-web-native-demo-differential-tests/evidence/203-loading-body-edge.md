# Windows Loading Button 的最终圆角填充

- 独立圆角采样保留该组合层的分数覆盖边缘，即使两种理论绘制得到同一个 RGB8 值。Chromium 的实际裁剪重放可以替换 Web 预测，已有原生预测和比较阈值继续生效。
- GCC Release 生成独立样本后，复用实际 Windows D3D12 抓帧及固定 Chromium 抓帧比较最终态全图，原有三条诊断降为零。对两侧分别改动同一个实际边缘像素，两次均检出。另一个单通道差异继续由固定轮廓阈值比较。
- 定向 Python 38/38 通过。本阶段的新增采样器只在 Linux 编译，Windows 完整 pilot 和 meta 仍需使用集成版本验收。
