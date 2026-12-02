# 白色画布上的字形与弹层阴影

- 字形直接绘制到已校准的白色画布时，比较器核对两端的字符、字体哈希、物理位置和独立遮罩。使用锁定 Chromium 的合成蒙版及 Vulkan 独立阴影样本分别复算最终 RGB8，并确认仅绘制阴影无法产生该墨迹。
- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141.0.7390.37 的 `virtual-drafted` 原截图回放中，38×25 区域由 7 项失败降至 5 项。两枚字形均获得独立墨迹证据，41 个两端字节不同的像素精确吻合。单独擦除任一侧的一个墨迹像素均触发额外失败。
- Python layered comparison 86/86、shape witness 46/46、OpenSpec strict 109/109。完整 pilot 待复验。
