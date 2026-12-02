# Windows 灰边按钮硬阴影尾部

- Windows MSVC Release、隐藏 D3D12、锁定 Chromium 141，实测 DPR 1.5。Select `initial` 第二分块的 `gallery.select.focus` DOM 宽度为 112.328125 logical px。浏览器实际阴影、白色填充和 1 px 描边命令共同确认绘制宽度为 112 logical px，重采分块图 SHA256 与 `a23ecb83` 相同。
- 独立 Chromium 对照和 GPU 回读分别精确复现两端阴影尾部的全部 504 个像素。D3D12 对照提交原始 caster 及位移 `(0, 2)`。比较器只接纳位于 caster 下方、已验证白底上的精确编码对。固定阈值下局部诊断从 1 条降为 0，分别擦除单个焦点阴影像素后两侧各出现 2 条诊断。
- `windows-msvc-release` 校准器构建成功。真实 Chromium Select 自动测试 1/1 通过，用时 185.670 秒。分层比较 92/92、形状 witness 56/56 通过。本次完整 pilot 等待单独复跑。
