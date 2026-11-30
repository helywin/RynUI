# 静止 SVG 图标的 RGB8 覆盖率

- 以同一官方路径、实际物理视窗和原生遮罩为输入，分别计算白色图标在 Chromium N32 与 Vulkan llvmpipe BGRA8 的组内混合，再应用实际合成组透明度。两侧分别检查精确像素，保留校准阈值与其他字形判定。
- 重放 Linux 私有 Wayland/Vulkan 与锁定 Chromium 的 Button `initial`、`hovered`、`tabbed`。三个 23×16 物理像素裁剪均通过，每个裁剪的 22 个非零遮罩像素精确匹配两侧回读。把原生红通道 114 改成 Web 同点的 115，仍在该像素报告错误。
- 证据限于三个加载图标裁剪。完整 Button 检查点、pilot 与 meta 仍需独立验收。
