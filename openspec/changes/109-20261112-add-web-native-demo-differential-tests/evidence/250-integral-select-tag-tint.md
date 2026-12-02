# 多选标签圆角的整像素 DPR 验证

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 在 DPR 1 下的 `initial` 原截图复放中，56×24 标签的两端共用独立采样的圆角覆盖。16 对灰阶不同的边缘像素均按各自的 RGB8 编码精确复算。现有纯色边缘检查接受这种已验证的 6% 黑色填充。
- 同一 64×31 区域的差异从 3 项降到 0，在任一端擦除同一个边缘像素均产生 2 项差异。Windows 上既有的分数 DPR 裁剪测试和两端精确字节验证仍通过。
- Windows Python layered comparison 88/88、shape witness 47/47。完整 pilot 和真实故障注入待验收。
