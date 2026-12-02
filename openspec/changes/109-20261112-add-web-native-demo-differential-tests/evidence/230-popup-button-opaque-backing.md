# 弹层内按钮边框的实际绘制顺序

- Linux 锁定 Chromium 141.0.7390.37 的 Select `async-mounted` 交付按钮位于有圆角裁剪的弹层内。回放实际 compositor layer 的白色背景与至按钮描边的绘制前缀，验证见证区域完全位于圆角裁剪内。原生侧仍以独立控件回读核验描边。
- 对照既有 Linux 私有 Wayland/Vulkan 截图，332×34 逻辑像素区域的 6 项局部视觉差异归零。分别抹掉 Web 或原生的一个边缘像素，两侧各自触发轮廓和覆盖率失败。阈值与参考截图沿用现有合同。
- 完整 Select 浏览器 adapter 1/1，Python shape witness 42/42、layered comparison 83/83。全套双端 pilot 仍待复验。
