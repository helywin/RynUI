# 同一绘制命令的外阴影合成

- 使用 `0c181f65` 的 Windows MSVC Release、D3D12/DXIL、实际 DPR 1.5 独立校准和复跑。三个用例都完成，Button 与 Input 通过。Select 记录 528 条诊断，其中视觉 454、文字 74，整体退出码 1。该次总耗时 2155.714 秒，完整 pilot 耗时预算仍待验证。
- Select 同一组绘制的两套独立模型逐点重现实采。锁定 Chromium 先在透明表面合成，D3D12 原先把各层分别写入目标。SDL 锁定路径现在以完整绘制命令为边界，按相同主体、镂空、颜色和裁剪合成一次。现有场景顺序、Effect 数据与公开组件 API 保持一致。
- Windows 原生 Select 实采重新覆盖全部 10 个检查点。之前同一组三层阴影有 276 条已定位的像素记录，最大 RGB8 码差从 3 降到 0。普通系统字体入口通过 Button、Input、Select 共 3/3，完成 89 项检查和 46 次帧提交。
- 正式 `windows-msvc-release` 的 `rynui.composition_d3d12_hidden` 通过 1/1。测试覆盖组内一张掩码、局部更新与恢复、不同颜色和显式绘制边界。逐条诊断回放沿用原始 Web 参考；完整新版配对由同机独立校准后执行。
- WSL2 Linux、GCC 13.3、`linux-gcc-release`、Vulkan 软件渲染与私有 Wayland 的同组测试通过 1/1，用时 7.79 秒。独立控制分别核对带白色主体和仅有阴影时的整组与逐层掩码字节。校验目标按 Skia 构建选项接入所需定义和实现，支持未启用 Fontations 的构建。定向 Python 回归通过 219 项和 88 个子测试。
