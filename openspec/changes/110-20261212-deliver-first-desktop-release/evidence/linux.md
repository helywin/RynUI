# Linux 桌面验收

2026-12-12，Ubuntu 24.04.3 LTS x64（WSL2），GCC 13.3，Ninja Multi-Config，BUNDLED。使用系统字体、独立 Mutter Wayland 与 Vulkan/SPIR-V。显示比例为 1，设备为 llvmpipe（LLVM 20.1.2，256 bits）。Linux 为软件 Vulkan 验证的预览范围。

- `linux-gcc-release` 构建后定向 CTest 4/4 通过，覆盖公开 API、内嵌 shader、桌面生命周期及两个工作流。检查点击、调整尺寸、后台唤醒、空闲停止提交与退出。重开后在私有 Wayland 窗口完成呈现。
- 两款应用共 20 个状态完成离屏读回，覆盖默认、紧凑、深色、暂停、编辑和无效提交，检查系统字形、读回与统计数字裁剪。
- 独立工程关闭示例和测试，安装后可单独启动。按[部署步骤](../../../../docs/desktop.md)打包，Linux x64 tar.gz 解压到另一含空格路径，校验清单通过。确认程序解析到包内 libdecor 并包含 Cairo 插件。计数器、监控、管理和 Gallery 共 4/4 通过搬移启动。Gallery 覆盖 Button 页。

全部窗口来自 `tools/run_background_wayland.py` 创建的独立合成器。未验证 Linux 硬件 GPU、物理桌面、跨屏、系统输入法组合或无障碍服务。
