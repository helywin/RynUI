# 宽阴影按可见范围保留同一光栅路径

- Windows 实采中，Select 有 276 条联合差异集中在 340 逻辑像素宽弹层的同一组三层阴影。独立复现保持形状左侧、圆角、偏移、模糊及颜色，宽度取 210、220、260、340。DPR 1.5 时，含背景填充的锁定 R8 绘制次数依次为 4、3、3、1。固定 512 像素边界会让同一场景随远端宽度切换为 shader。
- 通用 SDL 覆盖提交用视口和半开硬裁剪限制上传像素，按设备允许的纹理尺寸分配。CPU 保留必要的滤波邻域，在模糊后提取可见像素。实采确认直接用最终裁剪区限制 Skia 滤波会改变部分边缘，新增回归对比完整与裁剪读回。
- 在相同 Windows D3D12/DXIL 设备上单独替换渲染单元，四个宽度均提交 4 次 R8 绘制，近侧同一区域的 4,032 个像素逐字节一致。340 宽度与同一台机器的锁定 Chromium 141 独立对照的最大偏差由 2 降至 1 个 RGB8 码值。
- 使用 `windows-msvc` 的 Release 实际运行 `rynui.composition_d3d12_hidden`，1/1 通过，包含宽度切换、分数硬裁边界、原有根绘制与局部合成。
- 在 `161b5887` 使用 WSL2 Linux、GCC 13.3、正式 `linux-gcc-release` preset 和私有 Wayland，开启锁定覆盖构建后运行 `ctest --preset linux-gcc-release -R '^rynui\.composition_vulkan_private$' --output-on-failure`。实际 Vulkan 读回 1/1 通过，用时 8.60 秒，使用软件渲染。完整 Select 配对和实体 Linux GPU 结果另行记录。
