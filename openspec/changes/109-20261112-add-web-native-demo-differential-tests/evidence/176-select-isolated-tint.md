# Filled Select 独立合成层复验

- 固定 Chromium 141.0.7390.37 的真实绘制命令显示，Filled Select 的半透明黑底与正文、箭头先画在透明层上。Linux 使用控件自己的层，Windows 1.5 DPR 使用合并后的层。证据记录底色命令、实际边界及同层文字和路径，只有验证到该组合才按透明层的 RGB8 编码重放。
- 从同一官方请求重新截图，目标 tile 的 PNG SHA256 与既有真实配对帧一致。Linux 两处局部诊断由 9 条降至 0，Windows 由 8 条降至 0。分别修改两侧正文与箭头的一个像素，8 次局部比较仍产生诊断。
- Linux 与 Windows 各运行一项真实 Chromium Select 回归并通过，覆盖两个缩放条件下的同层成员和 disabled 对照。分层比较 Python 64/64，`node --check`、OpenSpec doctor、strict 109/109 和 diff 检查通过。完整配对和故障注入仍待复验。
