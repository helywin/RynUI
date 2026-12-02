# Select 异步弹层内按钮的描边

- Chromium 在选项之后才绘制按钮。取证器在已核对的弹层裁剪范围内查找唯一的阴影、填充与描边，并验证在它们之前的对应区域是不透明白色。同尺寸的灰、蓝描边各自绑定独立对照。
- Linux 私有 Wayland、Vulkan llvmpipe 和锁定 Chromium 141.0.7390.37 的 `async-delivered` 主视口原截图保持相同 SHA256。比较器在 340×40 区域验证 46 个两端字节不同的像素，13 项差异归零。分别擦除两侧任一像素均触发额外失败。
- 真实 Chromium 回归 1/1，Python shape witness 47/47、layered 86/86、clang-format 1256/1256、OpenSpec strict 109/109。使用 Linux GCC Release preset 生成的编译和链接命令单独构建了取证器。完整 pilot 和 MSVC 回归待测。
