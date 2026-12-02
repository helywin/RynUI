# 白色底面上的完整弹层阴影

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-drafted` 原截图中，解析支撑范围未纳入某些很淡的阴影图元。使用两端已绑定的完整阴影栅格复算，同一取样点分别为 251 和 250。
- 349×45 像素区域的差异从 6 项降到 2 项。擦除任一端该像素，各新增 4 项差异，包含独立阴影尾部检查。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 53/53。完整 pilot 和真实故障注入待验收。
