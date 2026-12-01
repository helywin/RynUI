# Select 编辑内容的组透明度

- 选中预览和光标保留原始油墨透明度，绘制到同一编辑内容组后统一应用预览透明度。边框和附加内容留在原有层次，输入查询时释放预览组。
- Windows D3D12 和 Linux 私有 Wayland/Vulkan Release 各通过 Select、Input 绘制快照及原生观测 CTest 3/3。两平台隐藏 Gallery 的 Button、Input、Select 分别完成 4、3、10 个检查点，语义断言通过。
- Linux `opened` 的重叠处单通道灰度从 193 变为 197，锁定 Chromium 同点是 198。针对该重叠的三处裁剪从 14 条失败降到 6 条，剩余绘制判定保留。完整配对和 meta 仍需复验。
