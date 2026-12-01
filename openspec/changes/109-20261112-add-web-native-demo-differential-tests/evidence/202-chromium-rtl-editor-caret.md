# Chromium RTL 编辑光标的真实绘制层

- 固定 Chromium 141 在 RTL Select 弹层中输入 LTR 草稿后，文本选择仍在末尾。DOM Range 返回文字右边缘，绘制层位于左边缘，命令为单个 `drawPaint`。重复按键和后台抓帧复现了两个边缘的差异。
- 比较端使用 Chromium 声明为 `Caret` 的真实绘制层，并核对焦点、折叠选区、文本祖先和材质。未取得所需绘制层时保留失败。快照与比较阈值沿用原口径。
- Linux 固定 Chromium 的真实 Select 交互 1/1、定向 Python 72/72、OpenSpec strict 109/109 通过。原生 RTL 光标几何及完整配对待验收。
