# Linux 回归

2026-12-12，Ubuntu 24.04 x64（WSL2），GCC 13，Ninja Multi-Config，`linux-gcc-release`。设备管理、设备监控与相关测试目标构建成功。

定向 CTest 3/3 通过，包含 `desktop_workflows`、`desktop_vulkan_private`、`desktop_pages_vulkan_private`。两项窗口测试由 `tools/run_background_wayland.py` 运行在独立 Mutter Wayland 合成器上。实际使用 Vulkan/SPIR-V、llvmpipe（LLVM 20.1.2，256 bits），显示比例为 1。

这是软件 Vulkan 结果，未覆盖 Linux 硬件显卡、物理桌面、跨屏与系统输入法。
