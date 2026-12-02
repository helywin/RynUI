# Linux 弹层内焦点框使用实际回读

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `virtual-drafted` 原截图中，332px 宽输入框的焦点框使用独立 Vulkan 回读。取样范围与 Chromium 实际弹层裁剪内已验证的框体一致，外围仍使用常规差分检查。
- 340×11 定向区域的 5 项差异归零。分别擦除 Web 和原生的同一个边缘像素，新增 5 项和 6 项差异。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 50/50。完整 pilot 和真实故障注入待验收。
