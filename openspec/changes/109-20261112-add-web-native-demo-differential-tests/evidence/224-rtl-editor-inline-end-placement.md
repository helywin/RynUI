# RTL 输入占位文字的行尾对齐

- Windows MSVC Release、D3D12/DXIL、150% 缩放的 Select `virtual-mounted` 实拍中，混排占位文字 `popup 内独立草稿` 的第二个 `p` 在原生落在第 3 个四分之一像素相位，锁定 Chromium 141 落在第 2 个。行尾对齐先按 1/64 逻辑像素确定行框位置，再选择物理字形相位，保留原始字体 advances。
- 修复后原生提交第 2 相位，字体、glyph 83 和基线原值保留。四个见证像素灰阶从 `236,194,242,243` 变为 `215,207,251,230`，与同一 Chromium 实拍逐码一致。新二进制完成 10 个真实检查点和全部原生语义断言。
- Windows MSVC HEADLESS Debug、Release 定向 CTest 各 5/5，覆盖 Ctrl/方向键和选择、行尾滚动、Select 组合与实际 Input 绘制发布。原生 Release observation CTest 1/1。完整双端验收仍待复验。
