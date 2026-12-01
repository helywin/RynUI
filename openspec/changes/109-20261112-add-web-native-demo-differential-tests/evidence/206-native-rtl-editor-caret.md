# RTL 单行 Input 中 LTR 草稿的光标

- 真实 Select 弹层中输入 LTR 草稿时，继承 RTL 布局的普通单行 Input 将逻辑起止光标放在段落边缘。文字留在原来的字形位置，物理键位、选区覆盖和 preedit 仍使用编辑器自己的规则。
- Windows MSVC HEADLESS Debug 与 Release 各通过 5/5，Linux GCC Release 通过 6/6。私有 Wayland/Vulkan 的 10 个语义检查点通过。实际草稿光标从右侧移到左侧，由 22px 高变为 19px，四个几何值和七个检查像素与固定 Chromium 一致。
- 本阶段未执行 Windows 原生抓帧或完整三例配对与 meta。
