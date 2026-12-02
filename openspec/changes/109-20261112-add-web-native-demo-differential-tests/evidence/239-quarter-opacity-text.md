# Linux 100% 的四分之一透明度文字

- Select `opened` 中的淡化文字先绘制到透明组，再合成到不透明白底。比较器确认两端字体、字形、设备位置和遮罩相同，并核对 Chromium N32 和 Vulkan llvmpipe BGRA8 各自的两次量化结果。
- 使用同一对 Linux GCC Release、私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 截图，36×28 区域的差异由 8 项降至 4 项。15 个两端字节不同的文字像素与独立预期逐字节相同。任一侧抹掉一个边缘像素均重新报错。
- Python layered comparison 84/84、shape witness 46/46。完整双端 pilot 待复验。
