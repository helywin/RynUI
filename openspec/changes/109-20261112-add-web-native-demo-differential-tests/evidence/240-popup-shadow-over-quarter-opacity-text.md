# Linux 100% 的阴影覆盖淡化文字

- Select `opened` 先绘制淡化文字，再绘制下拉弹层阴影。比较器以两端独立验证的字形遮罩和透明度合成为底色，按实际提交顺序应用后续阴影。完整栈的两个编码值均逐字节匹配时才归一化。
- 对同一对 Linux GCC Release、私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 截图，原 36×28 区域从 4 项差异降至 3 项。核对了 14 个阴影覆盖下的不同字节对。任一侧抹掉一个文字像素均重新报错。
- Python layered comparison 84/84、shape witness 46/46。完整双端 pilot 待复验。
