# RynUI

简体中文 · [English](README.en.md) · **[在线体验](https://helywin.github.io/RynUI/)** · [组件文档](https://helywin.github.io/RynUI/#docs/table) · [Web 接入指南](https://helywin.github.io/RynUI/#docs/web)

RynUI 是一个 C++20 UI 框架，组件和主题以 **Ant Design 6.6.5** 为设计基线。用 C++ 声明界面，把文字、数值和控件状态绑定到数据。数据变化时，框架只更新受影响的部分。

## 在浏览器里试一笔订单

打开[订单管理](https://helywin.github.io/RynUI/)，点第一笔订单的「详情」，再点「确认发货」。订单状态和上方的统计会一起更新。你可以新建一笔订单、按客户筛选，或打开旁边的[源码](https://helywin.github.io/RynUI/#orders/code)，看看表格和表单怎么写。

| 示例 | 可以试什么 |
| --- | --- |
| [项目看板](https://helywin.github.io/RynUI/#board) | 按成员筛选，把任务从待办移到完成，再重新打开。 |
| [团队向导](https://helywin.github.io/RynUI/#onboarding) | 试试必填校验，选好方案后返回修改人数，核对费用。 |
| [设备管理](https://helywin.github.io/RynUI/#devices) | 搜索「车间」，按状态筛选，编辑或添加一条记录。 |
| [设备监控](https://helywin.github.io/RynUI/#monitor) | 暂停模拟采样，翻看最近的记录，再恢复更新。 |
| [计数器](https://helywin.github.io/RynUI/#counter) | 用一个 `Signal` 控制数字和按钮状态。 |

这些示例由 C++ 编译成 WebAssembly，在浏览器本地运行。刷新页面即可还原数据。监控示例使用模拟读数，不会访问你的设备。想把自己的界面放到网页上，可以从[构建和接入示例](docs/web.md#从源码构建)开始。

## 写一个计数器

原生桌面应用使用系统字体和 GPU 绘制。下面的程序在窗口中央显示一个数字和一个按钮。构建方法见[独立 C++ 工程](examples/desktop_app)和[桌面接入指南](docs/desktop.md)。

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

组件外观由主题和 [Design Token](docs/design-tokens.md) 控制，`LayoutStyle` 负责外部布局。可以在[在线示例](https://helywin.github.io/RynUI/)中切换浅色和深色主题。内置简体中文和美式英语语言包，支持[国际化](docs/i18n.md)和[双向文本](docs/bidirectional-text.md)。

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

| 平台 | 支持范围和验证环境 |
| --- | --- |
| [Web 预览](docs/web.md) | WebAssembly 应用优先使用 WebGPU，设备不可用时自动切换到 Canvas 2D。示例下方会显示当前模式。详见[浏览器限制](docs/web.md#渲染与限制)。 |
| [Windows x64](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/windows.md) | Windows 11、MSVC、NVIDIA RTX 5080、D3D12。验证了窗口交互和两个设备示例。 |
| [Linux x64 预览](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/linux.md) | Ubuntu 24.04（WSL2）、GCC、Wayland、llvmpipe 软件 Vulkan。尚未验证 Linux 硬件 GPU。 |

桌面版 0.1.0 通过源码接入，一次运行一个顶层窗口，二进制接口仍可能变化。跨物理显示器缩放、系统输入法和平台无障碍服务尚未全面验证。组件覆盖按原生功能统计，字体轮廓和抗锯齿会随系统变化。

## 更多资料

- **开发应用** · [公开头文件](include/ryn) · [国际化示例](examples/i18n_app) · [全局通知示例](examples/app_notice) · [资源与部署](docs/resources.md)
- **构建与调试** · [构建预设](CMakePresets.json) · [第三方依赖](docs/development/third-party.md) · [VS Code](docs/development/vscode.md) · [代码格式](docs/development/formatting.md)
- **框架设计** · [架构基线](docs/architecture.md) · [渲染器](docs/renderer-contract.md) · [跨平台调研](docs/research/multi-backend-portability.md)
- **组件与测试** · [Gallery 页面](docs/development/gallery-pages.md) · [Web 与原生对比](docs/development/demo-differential-testing.md) · [组件进度](docs/component-completion.md) · [已知问题](docs/open-issues.md)
- **参与开发** · [变更记录](openspec/changes) · [OpenSpec 工具](docs/development/openspec.md) · [Agent 协作规则](AGENTS.md)

遇到问题可以在 [GitHub Issues](https://github.com/helywin/RynUI/issues) 附上操作系统、构建预设和复现步骤。涉及排版或渲染时，也请注明显示缩放、显卡和驱动版本。
