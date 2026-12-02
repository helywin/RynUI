# 透明组复算黑色字形墨迹

- Fontations 字形以实际提交的 gamma transfer 为依据，先按着色器的整数 A8 路径写入透明组，再分别按 Chromium 与 Vulkan llvmpipe 的组不透明度编码复算。
- Linux 私有 Wayland 与锁定 Chromium 141.0.7390.37 的 `opened` 原截图复放中，完整像素见证从 191 个增至 205 个。新增见证包括 9 个独立字形像素与 5 个阴影下的字形像素，其中 1 个两侧字节确实不同。任一侧擦除该点均可检出，原有见证全部保留。
- 该区仍有 3 项差异。Python layered comparison 87/87、shape witness 47/47，OpenSpec strict 109/109。完整 pilot 和 meta 待验收。
