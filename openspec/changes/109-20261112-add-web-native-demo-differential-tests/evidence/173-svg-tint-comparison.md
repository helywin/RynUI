# Select 下拉箭头的颜色核验

在 Linux 私有 Wayland Vulkan DPR 1 的 `0ca1caf3` 完整 pilot 中，Button 和 Input 通过，Select 仍失败。Filled Select 的下拉箭头在九个检查点各有 33 个 Web 像素比独立 RGB8 模型亮一级。独立 SVG 蒙版仍用于确认官方路径和墨迹。逐码配对只有在两端实拍同时符合模型时成立，其余像素继续按原有颜色、轮廓和覆盖度指标判定。

回放同一 Linux 实拍和 Windows D3D12 DPR 1.5 实拍，Filled 箭头的严格模型诊断分别由 33 条和报告上限 64 条降到 0，两平台各剩 3 条覆盖度诊断。禁用 Select 箭头两平台均保持 0 条。两平台分别改变上述两个箭头裁片单侧像素，共 8 次，均新增覆盖度诊断。Python 分层及官方 SVG 共 72/72，完整 paired 尚待复验。
