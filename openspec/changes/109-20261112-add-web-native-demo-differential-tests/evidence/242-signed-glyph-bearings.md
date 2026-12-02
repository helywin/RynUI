# 字形取证扫描有符号 bearing

- 位图墨迹采样与完全遮挡判断共用位图原点。物理像素边界包含横向和纵向 bearing，交会后再检查裁剪区与实际非零墨迹。
- Linux Select `virtual-drafted` 的 Vulkan 实际截图中，两枚含负纵向 bearing 的字形由原先只遍历 10 和 21 个像素恢复为 72 和 116 个。原扫描各漏掉 17 和 34 个未被不透明填充遮挡的深色高覆盖像素，两处字形仍需验证完整着色链。
- Python layered comparison 85/85，覆盖正负横向 bearing、负纵向 bearing、透明区和局部遮挡。
