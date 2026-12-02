# 上方弹层阴影覆盖 Windows 焦点框

- Windows 隐藏 D3D12 与锁定 Chromium 141 的 DPR 1.5 原截图显示，虚拟 Select 的弹层位于控件上方，阴影覆盖 340px 宽焦点框。原生取证器在弹层填充与焦点框取样区留有物理间隔时复放同一绘制顺序。
- `virtual-mounted` 原截图的 518×10 定向区域验证了 2,574 对不同的 RGB8 值。局部诊断从报告上限 64 项降到 33 项。分别擦除 Web 和原生的同一个边缘像素，新增 7 项和 8 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 49/49。完整 pilot 和真实故障注入待验收。
