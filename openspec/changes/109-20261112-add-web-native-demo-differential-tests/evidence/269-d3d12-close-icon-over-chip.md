# D3D12 多选标签关闭图标

- Windows MSVC Release、D3D12、锁定 Chromium 141，DPR 1.5。原 `initial` 截图中，15 物理像素的官方关闭图标在两个轴上都偏移半像素。按已提交的 SVG 路径重建边缘掩码，并在相同灰底上独立回读 D3D12 的 256 档混合结果。
- 21×22 像素区域中两端均吻合 64 个图标采样，其中 6 个像素有不同的 BGRA8 编码。原有 2 项轮廓和投影差异归零。保留灰底并擦除任一端的图标后，验收仍失败。
- layered comparison 91/91、shape witness 53/53。完整 Windows pilot 待验收。
