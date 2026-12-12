# RynUI

[简体中文](README.md) · English · **[Try the live apps](https://helywin.github.io/RynUI/?lang=en)** · [Component docs](https://helywin.github.io/RynUI/?lang=en#docs/table) · [Web guide](https://helywin.github.io/RynUI/?lang=en#docs/web)

RynUI is a C++20 UI framework with components and themes based on **Ant Design 6.6.5**. Declare the interface in C++ and bind text, values and control states to your data. RynUI updates only the parts of the interface that depend on a change.

## Ship an order in your browser

Open [Orders](https://helywin.github.io/RynUI/?lang=en), choose 详情 (Details) on the first row, then 确认发货 (Ship). Watch the order status and totals change together. Add an order, search by customer, or open the [C++ source](https://helywin.github.io/RynUI/?lang=en#orders/code) alongside the app to see how the table and form work.

| Example | Try it |
| --- | --- |
| [Kanban](https://helywin.github.io/RynUI/?lang=en#board) | Filter by team member, finish a task and reopen it. |
| [Team setup](https://helywin.github.io/RynUI/?lang=en#onboarding) | Check required fields, choose a plan, then go back and change the seat count to update the estimate. |
| [Devices](https://helywin.github.io/RynUI/?lang=en#devices) | Search for `DV-00`, filter by status and edit or add a device. |
| [Monitor](https://helywin.github.io/RynUI/?lang=en#monitor) | Pause simulated readings, scroll through the log and resume. |
| [Counter](https://helywin.github.io/RynUI/?lang=en#counter) | See how one `Signal` controls both a number and a button state. |

The examples run locally as C++ compiled to WebAssembly. Refresh to reset the data. The monitor uses simulated readings and never accesses device sensors. The site navigation and hints are available in English. The apps and most guides are in Simplified Chinese. See [how to build and embed an app](docs/web.md#从源码构建).

## Build a counter

Native desktop apps draw with system fonts and the GPU. This program centers a number and a button in a resizable window. See the [standalone project](examples/desktop_app) and [desktop guide](docs/desktop.md) for build instructions.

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

Clicking `+1` changes `count`. The text reads the value through `ryn::bind`, so the change only updates the parts of the UI that depend on it. Resize the window and the number and button stay centered.

For an example with background work, see the device monitor. A [worker](examples/desktop/system_sampler.cpp) posts readings to the [UI thread](docs/ui-dispatch.md) once a second. The [monitor model](examples/desktop/monitor.cpp) updates the current values and the log.

## Components and themes

Themes and [design tokens](docs/design-tokens.md) control how components look. `LayoutStyle` controls how they fit into a layout. Try light and dark themes in the [live apps](https://helywin.github.io/RynUI/?lang=en). RynUI includes Simplified Chinese and US English [locale packs](docs/i18n.md) and supports [bidirectional text](docs/bidirectional-text.md).

The [component catalog](gallery/ant-design/6.6.5/support-overlay.json) covers 73 entries in seven categories. **65 are implemented** for native desktop use. The following **six have partial support**. Each guide describes what works.

[Empty](docs/empty-result.md) · [Popover](docs/popover.md) · [Statistic](docs/statistic.md) · [Table](docs/table.md) · [Tour](docs/tour.md) · [Progress](docs/feedback.md)

Of the two remaining entries, [List](docs/list-migration.md) is deprecated in favor of [Listy](docs/listy.md), and [Util](docs/util.md) provides TypeScript helpers for the web.

<details>
<summary>Browse all 65 implemented components by category</summary>

| Category | Components |
| --- | --- |
| General | [Button](docs/button.md), [FloatButton](docs/float-button.md), [Icon](docs/icon.md), [Typography](docs/typography.md) |
| Layout | [Divider](docs/divider.md), [Flex](docs/flex-space.md), [Grid](docs/grid.md), [Layout](docs/components/layout.md), [Masonry](docs/masonry.md), [Space](docs/flex-space.md), [Splitter](docs/components/splitter.md) |
| Navigation | [Anchor](docs/anchor.md), [Breadcrumb](docs/breadcrumb.md), [Dropdown](docs/menu-dropdown.md), [Menu](docs/menu-dropdown.md), [Pagination](docs/pagination.md), [Steps](docs/steps.md), [Tabs](docs/tabs.md) |
| Data entry | [AutoComplete](docs/auto-complete.md), [Cascader](docs/components/cascader.md), [Checkbox](docs/checkbox.md), [ColorPicker](docs/color-picker.md), [DatePicker](docs/date-picker.md), [Form](docs/form.md), [Input](docs/input.md), [InputNumber](docs/input-number.md), [Mentions](docs/mentions.md), [Radio](docs/radio.md), [Rate](docs/rate.md), [Select](docs/select.md), [Slider](docs/slider.md), [Switch](docs/switch.md), [TimePicker](docs/time-picker.md), [Transfer](docs/components/transfer.md), [TreeSelect](docs/tree-select.md), [Upload](docs/components/upload.md) |
| Data display | [Avatar](docs/avatar.md), [Badge](docs/tag-and-badge.md), [Calendar](docs/calendar.md), [Card](docs/card.md), [Carousel](docs/carousel.md), [Collapse](docs/collapse.md), [Descriptions](docs/descriptions.md), [Image](docs/components/image.md), [Listy](docs/listy.md), [QRCode](docs/qrcode.md), [Segmented](docs/segmented.md), [Tag](docs/tag-and-badge.md), [Timeline](docs/timeline.md), [Tooltip](docs/tooltip.md), [Tree](docs/tree.md) |
| Feedback | [Alert](docs/feedback.md), [Drawer](docs/drawer.md), [Message](docs/message-notification.md), [Modal](docs/modal.md), [Notification](docs/message-notification.md), [Popconfirm](docs/popconfirm.md), [Result](docs/empty-result.md), [Skeleton](docs/skeleton.md), [Spin](docs/feedback.md), [Watermark](docs/components/watermark.md) |
| Other | [Affix](docs/components/affix.md), [App](docs/app.md), [BorderBeam](docs/components/border-beam.md), [ConfigProvider](docs/config-provider.md) |

</details>

## Platform support

| Platform | Scope and verification |
| --- | --- |
| [Web preview](docs/web.md) | The WebAssembly apps use WebGPU when available and fall back to Canvas 2D. The active renderer appears below each example. See [browser limitations](docs/web.md#渲染与限制). |
| [Windows x64](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/windows.md) | Windows 11, MSVC, NVIDIA RTX 5080 and D3D12. Tests covered window interaction and both device workflows. |
| [Linux x64 preview](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/linux.md) | Ubuntu 24.04 on WSL2, GCC, Wayland and software Vulkan via llvmpipe. Hardware GPU testing on Linux is still pending. |

The native 0.1.0 release integrates from source and supports one top-level window at a time. The binary interface may change. Testing is incomplete for mixed-DPI monitors, system input methods and platform accessibility services. Component coverage tracks native behavior. Glyph shapes and antialiasing vary by system.

## Further reading

Most detailed guides are in Simplified Chinese.

- **App development** · [Public headers](include/ryn) · [Localization example](examples/i18n_app) · [Notifications example](examples/app_notice) · [Resources and deployment](docs/resources.md)
- **Build and debug** · [CMake presets](CMakePresets.json) · [Dependencies](docs/development/third-party.md) · [VS Code](docs/development/vscode.md) · [Code style](docs/development/formatting.md)
- **Framework design** · [Architecture](docs/architecture.md) · [Renderer](docs/renderer-contract.md) · [Portability](docs/research/multi-backend-portability.md)
- **Components and testing** · [Gallery pages](docs/development/gallery-pages.md) · [Web and native comparisons](docs/development/demo-differential-testing.md) · [Component status](docs/component-completion.md) · [Known issues](docs/open-issues.md)
- **Contributing** · [Changes](openspec/changes) · [OpenSpec tools](docs/development/openspec.md) · [Agent guidelines](AGENTS.md)

When reporting a bug on [GitHub Issues](https://github.com/helywin/RynUI/issues), include your OS, build preset and steps to reproduce it. For layout or rendering problems, please also include display scaling, GPU and driver version.
