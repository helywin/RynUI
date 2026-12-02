# RTL 输入的光标中心

- Windows MSVC Release、D3D12/DXIL、150% 缩放的 Select `virtual-drafted` 中，值为 `popup draft`、选区为 `[11,11]` 时，原生光标在样例相对坐标 x=246，锁定 Chromium 141 的实际绘制边界在 x=245。原生在本地行框里以实测插入位置为笔画中心，再按逻辑像素定位，宽度和字形基线保持一致。 [Chromium 固定版本的光标几何](https://github.com/chromium/chromium/blob/141.0.7390.37/third_party/blink/renderer/core/layout/inline/caret_rect.cc#L154-L249)
- 新二进制完成 10 个 Select 原生检查点和语义断言。光标移到 x=245 后，原生与 Web 的 6×27 物理像素探针逐码一致。光标覆盖的两列灰阶均为 `143,31`。
- 定向回归在旧代码上复现失败。Windows MSVC HEADLESS Debug、Release CTest 各通过 5/5，覆盖 100% 与 150% 场景、混排选区和现有 Input/Select 行为。Windows 原生 Release observation CTest 通过 1/1，双端全套仍待复验。
