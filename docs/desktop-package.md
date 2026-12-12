# RynUI 0.1.0 桌面示例

解压后启动设备监控、设备管理或 Gallery。在 Windows x64 上打开 bin 里的同名 exe。在 Linux x64 上从解压目录运行同名启动脚本，例如 `./rynui_device_monitor`，保留同目录下的 bin 和 lib。

| 程序 | 用途 |
| --- | --- |
| rynui_device_monitor | 查看本机 CPU、内存和可用温度，暂停、恢复或清空最近记录 |
| rynui_device_manager | 试用搜索、状态筛选、分页和表单，数据只在本次会话保留 |
| rynui_token_gallery | 浏览组件、源码和主题 |
| desk | 最小独立工程的计数器 |

两款设备应用可以加 `--dark` 或 `--compact`。中文界面需要系统提供中文字体。Windows 使用 D3D12 和 MSVC 运行库，Linux 需要匹配的系统运行库、Fontconfig、图形桌面和 Vulkan 驱动。Linux 包含项目锁定的 libdecor 及 Cairo 插件。系统未提供 CPU 温度时监控页会显示不可用。

[桌面接入说明](docs/desktop.md)和 `examples/desktop_app` 引导你用完整 RynUI 源码构建自己的应用。运行包只含示例和接入材料。首版支持单窗口，尚未覆盖全部 Ant Design 功能、系统输入法实机组合或平台无障碍集成。项目采用原生文字和 GPU 渲染，字体轮廓和抗锯齿会随系统变化。

包内 SHA256SUMS 可用于核对文件，版本见 VERSION。依赖及来源见 [第三方说明](docs/development/third-party.md) 和 licenses 目录。Portions of this software are copyright © The FreeType Project (www.freetype.org). All rights reserved.
