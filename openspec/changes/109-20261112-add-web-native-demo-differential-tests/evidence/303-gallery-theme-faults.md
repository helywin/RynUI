# Gallery 正常入口的视觉故障控制

- Windows MSVC Release、D3D12/DXIL、DPR 1.5 使用同一 Gallery 构建和锁定 Chromium 参考作定向对照。Button 与 Input 的正常初始检查点分别通过 47 项和 159 项分层度量。普通系统字体入口通过 Button、Input、Select 共 3/3，完成 89 项检查和 46 次帧提交。
- 测试场景通过同一 Theme 入口施加独立控制。Button 背景偏色改变 13,208 个物理像素，圆角由 6 增至 8 logical px 改变 212 个物理像素，降低主按钮填充 alpha 改变 13,914 个物理像素。三者都出现视觉诊断，圆角同时出现实际 Token 差异。原有 padding 控制的实际 Token 为 8 对 7 logical px，定宽样例的像素字节相同。
- Input 实际字体字号由 14 增至 15 logical px，三个检查点分别改变 1,035、1,614、1,614 个物理像素。已验证的配对字形回执产生 typography 诊断。两侧字号均超出已校准范围或语义文字无法配对时仍判校准失败。
- 正式 Windows Release 的 native protocol、input 和 observation CTest 通过 3/3。定向 Python 回归通过 55 项和 97 个子测试。定向像素对照使用已冻结的阈值和参考，完整端到端 meta-test、实际缺图标及裁切注入继续由相应任务追踪。
