# RynUI

简体中文 · [English](README.en.md) · [桌面接入指南](docs/desktop.md) · [示例源码](examples)

RynUI 是一个用 C++20 编写的原生桌面 UI 框架，适合做监控面板、数据管理工具等桌面应用。你可以用 C++ 声明组件，把文字、数值和控件状态绑定到数据。数据变化时，框架只更新受影响的部分。

组件和主题以 **Ant Design 6.6.5** 为设计基线。RynUI 使用系统字体和 GPU 绘制界面，无需内嵌浏览器。

**0.1.0** 支持从独立 C++ 工程启动单窗口应用。Windows x64 使用 Direct3D 12，Linux x64 提供 Vulkan 预览版。

## 先试试这四个示例

| 示例 | 可以试什么 | 程序名 |
| --- | --- | --- |
| [设备管理](examples/desktop/devices_page.cpp) | 搜索「车间」，按状态筛选，再编辑一条记录。清空设备名后点保存，试试表单校验。修改只在本次运行中保留。 | `rynui_device_manager` |
| [设备监控](examples/desktop/monitor_page.cpp) | 每秒查看本机 CPU 和内存用量，暂停采集后翻看最近 60 条记录。读不到温度时会显示不可用。 | `rynui_device_monitor` |
| [组件 Gallery](examples/token_gallery) | 切换主题、语言和布局方向，操作组件，展开对应的 C++ 源码。 | `rynui_token_gallery` |
| [计数器](examples/desktop_app/main.cpp) | 从一个独立工程看窗口怎么创建、按钮怎么响应点击、数字怎么更新。 | `desk` |

如果手头有[运行包](docs/desktop-package.md)，解压后就可以试用。两款设备示例都支持 `--dark` 和 `--compact`，可以同时使用。

- **Windows** 在解压目录的 `bin` 下打开对应的 `.exe`，例如 `bin/rynui_device_manager.exe`。
- **Linux** 保留 `bin` 和 `lib` 目录，从解压目录运行同名启动脚本，例如 `./rynui_device_manager --dark --compact`。

## 从源码运行

准备好 Git、CMake 3.25+、Ninja、Python 3.10+ 和 C++20 编译器。首次配置会下载并校验锁定的依赖。中文界面需要系统安装中文字体。

```bash
git clone https://github.com/helywin/RynUI.git
cd RynUI
```

下面只构建设备管理。要运行设备监控或 Gallery，把构建目标和启动命令中的 `rynui_device_manager` 一起换成表中对应的程序名。计数器使用单独的工程。

### Windows x64

在 Visual Studio 的 x64 开发者 PowerShell 中使用 MSVC。

```powershell
cmake --preset windows-msvc
cmake --build --preset windows-msvc-release --target rynui_device_manager
./out/build/windows-msvc/examples/Release/rynui_device_manager.exe
```

### Linux x64

使用 GCC。先按[构建说明](docs/development/building.md)安装 Fontconfig、Wayland 等开发依赖，运行时需要图形桌面和 Vulkan 驱动。

```bash
cmake --preset linux-gcc
cmake --build --preset linux-gcc-release --target rynui_device_manager
./out/build/linux-gcc/examples/Release/rynui_device_manager
```

## 写一个计数器

[独立工程](examples/desktop_app)可以单独构建 `desk`，无需编译 Gallery 和测试。按[接入指南](docs/desktop.md)运行原版，或用下面的完整程序替换工程副本中的 `main.cpp`。

```cpp
#include <ryn/rynui.hpp>
#include <string>

int main() {
    ryn::Signal<int> count{0};
    ryn::WindowOptions options;
    options.width = 360;
    options.height = 180;

    return ryn::run(options, [&] {
        const auto window = ryn::currentWindow();
        ryn::LayoutStyle area;
        area.width(ryn::bind([window] { return ryn::dp(window.size().width); }));
        area.height(ryn::bind([window] { return ryn::dp(window.size().height); }));

        ryn::FlexProps row;
        row.layout(area).align(ryn::FlexAlign::Center).justify(ryn::FlexJustify::Center).gap(ryn::SpaceSize::Middle);
        ryn::Flex(row, [&] {
            ryn::Text(ryn::TextProps{}.content(ryn::bind([&] {
                return ryn::String::from_utf8(std::to_string(count.get())).value();
            })));
            ryn::Button(ryn::ButtonProps{}.onClick([&] { count.set(count.get() + 1); }),
                        [] { ryn::Text(u8"+1"); });
        });
    });
}
```

点击 `+1` 会更新 `count`。文字通过 `ryn::bind` 读取计数，框架只更新受影响的内容。拖动窗口边缘时，布局会跟随窗口大小变化，数字和按钮始终居中。

如果数据来自后台线程，可以参考设备监控。[采样器](examples/desktop/system_sampler.cpp)每秒把新读数[投递到 UI 线程](docs/ui-dispatch.md)，[监控模型](examples/desktop/monitor.cpp)收到后更新当前读数和记录列表。

## 组件和主题

组件外观由主题和 [Design Token](docs/design-tokens.md) 控制，`LayoutStyle` 负责外部布局。默认、深色和紧凑主题可以在 Gallery 里直接切换。内置简体中文和美式英语语言包，支持[国际化](docs/i18n.md)和[双向文本](docs/bidirectional-text.md)。

[组件目录](gallery/ant-design/6.6.5/support-overlay.json)共七类 73 项。按原生桌面功能统计，**65 项已实现**，以下 **6 项部分支持**，具体范围见各自文档。

[Empty](docs/empty-result.md) · [Popover](docs/popover.md) · [Statistic](docs/statistic.md) · [Table](docs/table.md) · [Tour](docs/tour.md) · [Progress](docs/feedback.md)

其余两项中，[List](docs/list-migration.md) 已弃用，新代码请用 [Listy](docs/listy.md)。[Util](docs/util.md) 是 Web 端的 TypeScript 类型工具。

<details>
<summary>按分类查看 65 个已实现组件的文档</summary>

| 分类 | 组件 |
| --- | --- |
| 通用 | [Button](docs/button.md)、[FloatButton](docs/float-button.md)、[Icon](docs/icon.md)、[Typography](docs/typography.md) |
| 布局 | [Divider](docs/divider.md)、[Flex](docs/flex-space.md)、[Grid](docs/grid.md)、[Layout](docs/components/layout.md)、[Masonry](docs/masonry.md)、[Space](docs/flex-space.md)、[Splitter](docs/components/splitter.md) |
| 导航 | [Anchor](docs/anchor.md)、[Breadcrumb](docs/breadcrumb.md)、[Dropdown](docs/menu-dropdown.md)、[Menu](docs/menu-dropdown.md)、[Pagination](docs/pagination.md)、[Steps](docs/steps.md)、[Tabs](docs/tabs.md) |
| 数据录入 | [AutoComplete](docs/auto-complete.md)、[Cascader](docs/components/cascader.md)、[Checkbox](docs/checkbox.md)、[ColorPicker](docs/color-picker.md)、[DatePicker](docs/date-picker.md)、[Form](docs/form.md)、[Input](docs/input.md)、[InputNumber](docs/input-number.md)、[Mentions](docs/mentions.md)、[Radio](docs/radio.md)、[Rate](docs/rate.md)、[Select](docs/select.md)、[Slider](docs/slider.md)、[Switch](docs/switch.md)、[TimePicker](docs/time-picker.md)、[Transfer](docs/components/transfer.md)、[TreeSelect](docs/tree-select.md)、[Upload](docs/components/upload.md) |
| 数据展示 | [Avatar](docs/avatar.md)、[Badge](docs/tag-and-badge.md)、[Calendar](docs/calendar.md)、[Card](docs/card.md)、[Carousel](docs/carousel.md)、[Collapse](docs/collapse.md)、[Descriptions](docs/descriptions.md)、[Image](docs/components/image.md)、[Listy](docs/listy.md)、[QRCode](docs/qrcode.md)、[Segmented](docs/segmented.md)、[Tag](docs/tag-and-badge.md)、[Timeline](docs/timeline.md)、[Tooltip](docs/tooltip.md)、[Tree](docs/tree.md) |
| 反馈 | [Alert](docs/feedback.md)、[Drawer](docs/drawer.md)、[Message](docs/message-notification.md)、[Modal](docs/modal.md)、[Notification](docs/message-notification.md)、[Popconfirm](docs/popconfirm.md)、[Result](docs/empty-result.md)、[Skeleton](docs/skeleton.md)、[Spin](docs/feedback.md)、[Watermark](docs/components/watermark.md) |
| 其他 | [Affix](docs/components/affix.md)、[App](docs/app.md)、[BorderBeam](docs/components/border-beam.md)、[ConfigProvider](docs/config-provider.md) |

</details>

## 平台支持

| 平台 | 0.1.0 已验证范围 |
| --- | --- |
| [Windows x64](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/windows.md) | Windows 11、MSVC、NVIDIA RTX 5080、D3D12。验证了窗口交互、两个设备示例和四个程序解压后的启动。 |
| [Linux x64 预览](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/linux.md) | Ubuntu 24.04（WSL2）、GCC、Wayland、llvmpipe 软件 Vulkan。四个程序均通过解压启动检查，尚未验证 Linux 硬件 GPU。 |

首版通过源码接入，一次运行一个顶层窗口，二进制接口仍可能变化。跨物理显示器缩放、系统输入法和平台无障碍服务尚未全面验证。组件覆盖按原生功能统计，字体轮廓和抗锯齿会随系统变化。

## 更多资料

- **开发应用** · [公开头文件](include/ryn) · [国际化示例](examples/i18n_app) · [全局通知示例](examples/app_notice) · [资源与部署](docs/resources.md)
- **构建与调试** · [构建预设](CMakePresets.json) · [第三方依赖](docs/development/third-party.md) · [VS Code](docs/development/vscode.md) · [代码格式](docs/development/formatting.md)
- **框架设计** · [架构基线](docs/architecture.md) · [渲染器](docs/renderer-contract.md) · [跨平台调研](docs/research/multi-backend-portability.md)
- **组件与测试** · [Gallery 页面](docs/development/gallery-pages.md) · [Web 与原生对比](docs/development/demo-differential-testing.md) · [组件进度](docs/component-completion.md) · [已知问题](docs/open-issues.md)
- **参与开发** · [变更记录](openspec/changes) · [OpenSpec 工具](docs/development/openspec.md) · [Agent 协作规则](AGENTS.md)

遇到问题可以在 [GitHub Issues](https://github.com/helywin/RynUI/issues) 附上操作系统、构建预设和复现步骤。涉及排版或渲染时，也请注明显示缩放、显卡和驱动版本。
