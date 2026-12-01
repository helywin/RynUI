# Windows 小数缩放半透明边框复验

- Windows D3D12 与锁定 Chromium 在 1.5 DPR 下分别从原生填充几何和浏览器描边中心线生成覆盖率。颜色重放须在两侧各自匹配实际 RGB8，超出此几何与材质条件的像素继续使用已校准比较。
- 使用 MSVC `windows-msvc-release` 构建 Gallery、差分校准程序和原生观测测试。`rynui.demo_differential_native_observation` 通过 1/1。形状证据、分层比较和 runner Python 测试共通过 97/97。
- 在此前完整 Windows 运行留存的真实帧上重放四个 Select 圆角局部，相关诊断由 16 条降至 0。分别修改浏览器和原生截图的同一已验证像素，两次均产生诊断。此结果覆盖该描边测试，完整配对和故障注入仍待验证。
