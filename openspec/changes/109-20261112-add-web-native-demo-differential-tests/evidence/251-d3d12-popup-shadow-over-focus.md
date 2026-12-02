# Windows 弹层阴影覆盖 Select 焦点框

- Windows MSVC Release 隐藏 D3D12 与锁定 Chromium 141 在 DPR 1.5 下，使用同一张 `opened` Web 截图对应的实际绘制命令复放焦点框。按观测顺序合成弹层阴影，并使用实际 D3D12 取证器提交对应图元，两侧分别精确匹配原配对截图中 2,090 个重叠像素。
- 398×21 定向区域中，比较器接受了 1,668 对独立验证的不同 RGB8 值。原先达到报告上限的 64 项视觉诊断归零，裁片仍有 3 项字形诊断。Web 和原生分别擦去同一个焦点边缘像素均新增 7 项视觉诊断。
- 锁定 Windows Python 的 layered comparison 88/88、shape witness 48/48。完整 pilot 和真实故障注入待验收。
