# Windows 锁定配对复跑与普通系统字体入口

- `2545b31d` 使用 `windows-msvc-release`、锁定覆盖渲染、D3D12/DXIL、Chromium 141、DPR 1.5 和七件锁定字体。独立校准生成 16 个指标；`rynui.demo_differential_native_observation` 与 `rynui.effect_paint_d3d12_hidden` 2/2 通过。
- `run --suite pilot --reference locked` 执行并完成三例，Button 和 Input 通过。Select 保留 668 条诊断，其中视觉 611 条、文字 57 条，计数包含分块。整体退出码 1。总耗时 2146.682 秒，其中 preflight 467.373 秒、执行 290.046 秒、比较 1281.066 秒。此提交早于宽阴影渲染修复和 RGB8 弱覆盖修复。
- 同一构建使用 `tools/run_gallery_page_acceptance.py` 的普通系统字体入口复跑 Button、Input、Select，3/3 通过，完成 89 项检查和 46 次帧提交，确认系统字体、宿主输入区域与光标同步，无桌面回退。
- 三例另以系统字体路径采集 17 个检查点。留存的实际文字选择包括 Segoe UI Variable face 0 和 Microsoft YaHei UI collection face 1，均来自系统文件并经 FreeType 光栅化。系统字体的 Web 侧精确匹配、独立校准、OS IME 与辅助技术保持待验证。
- `1cf9a752` 重建原生校准控制程序后，用 `windows-msvc-release` 在 D3D12/DXIL、锁定 Chromium、DPR 1.5 和七件锁定字体上完成独立校准与 `run --suite pilot --reference locked`。16 项阈值与 `4dfafb5d` 逐项相同。三例均完成，Button、Input 通过，Select 有 449 条诊断，其中视觉 379 条、文字 70 条，与分块未截断计数一致。退出码 1，运行错误 0，无桌面回退。总耗时 2665.160 秒，其中 preflight 702.279 秒、执行 367.206 秒、比较 1454.504 秒。本次范围早于共享透明层文字和半物理像素描边修复。
- Windows 上两次锁定 Chromium Button 回归同时执行同一冷缓存键，2/2 完成实采，只发布一份参考，且无暂存目录残留。并发发布回归同时验证同键同图通过、同键异图继续报告参考漂移。
- 后续 Windows Select 实采完成 53 步及两侧各 10 个检查点。使用独立 oracle 验证 142 项断言，17 条投影回调的顺序与负载完全一致。删去一条回调的对照被检出，完整 meta 仍按平台验收追踪。
- Windows 同帧复算简化了热路径里的圆角距离、像素边界和证据预检查。初始检查点的分层比较 `cProfile` 累计耗时从 181.805 秒降到 167.996 秒。初始与异步交付两个检查点共 1,066 条度量，完整诊断和度量输出逐字节一致。另验证 40,000 个圆角距离值一致，定向 Python 回归通过 186 项。耗时为单检查点剖析结果。
- 分层比较按物理扫描线复用形状候选，并缓存同一来源域和 RGB8 输入的边界判定。保留实际像素、两侧绘制顺序、越界检查和固定阈值。沿用正式原帧，初始与异步交付的 1,066 项度量和完整诊断逐字节一致。使用同一实采异步交付分块，预热后交错取样，Python 进程 CPU 时间中位数为 50.680 秒和 45.359 秒。定向 Python 回归通过 203 项。
