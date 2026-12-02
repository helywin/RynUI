# 占位字形和插入光标的重叠

- 使用实测的一物理像素宽光标以及两端实际相同的占位字形遮罩。Chromium 先绘制光标，原生先绘制文字，比较器分别复算两次黑色写入的 RGB8，要求两端字节都吻合。
- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141.0.7390.37 的 `popup-proof-complete` 原截图中，22×27 区域的 3 项排版差异归零，逐一验证了 3 个字节不同的重叠像素。任一侧擦除该区一个字形像素仍会被检出。
- Python layered comparison 87/87、OpenSpec strict 109/109。完整 pilot 待复验。
