# 按实际字形着色路径复算黑色墨迹

- 原生提交的字形使用 Fontations gamma transfer 时，黑色字形着色器先整数调制 A8。白底阴影和占位光标的比较均核对此提交字段，拒绝 direct coverage 路径。
- Linux 私有 Wayland、Vulkan llvmpipe 和锁定 Chromium 141.0.7390.37 的 `virtual-drafted` 原截图中，两枚字形的精确见证从 78 个增至 170 个，无旧见证丢失。任一侧擦掉一个新增见证像素均触发失败。该区剩余 5 项差异。
- 占位光标区域维持 0 项差异，两端擦除仍检出。Python layered comparison 87/87，OpenSpec strict 109/109。完整 pilot 待复验。
