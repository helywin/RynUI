# 描边采样覆盖原始边界和偏移阴影

- 按钮阴影向下偏移 2px 时，描边仍位于原框。独立原生取证器同时采样原框与偏移框的边缘，保留原先覆盖的阴影区域并补齐顶部。
- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141.0.7390.37 的 `virtual-mounted` 原截图中，36×34 区域由 7 项失败降至 4 项。两处此前漏采的顶部像素得到独立 RGB8 证明，在任一侧擦除一个像素均触发额外失败。
- Linux GCC Release preset 生成的编译和链接命令用于单独构建取证器。clang-format 1256/1256、OpenSpec strict 109/109。完整 pilot 和 MSVC 待复验。
