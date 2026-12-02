# Vulkan 复放弹层阴影与焦点框

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-mounted` 原截图中，实际绘制顺序和独立 Vulkan 回读精确验证了 1,200 个焦点框与弹层阴影重叠的像素。
- 将这组回读接入比较后，348×16 定向区域从 9 项差异降到 4 项。分别擦除 Web 和原生的同一个边缘像素，新增 5 项和 8 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 50/50。完整 pilot 和真实故障注入待验收。
