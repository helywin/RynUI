# D3D12 彩色底面上的字形边缘

- Windows MSVC Release、隐藏 D3D12 与锁定 Chromium 141 的 `opened` 采样中，两端同一字体与字形的独立边缘栅格一致。复算验证了 88 组额外像素。独立 D3D12 控制回读 (63, 76, 87)，对应的 Web 像素为 (63, 77, 87)。
- 32×15 像素区域的余下 3 项覆盖度差异归零。保留浅蓝底色并分别擦除单端的字形像素，新增 3 项和 4 项诊断。
- 锁定 Windows Python 的 layered comparison 91/91、shape witness 53/53。完整 pilot 和真实故障注入待验收。
