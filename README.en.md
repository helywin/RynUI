# RynUI

[简体中文](README.md) · English · [Desktop guide](docs/desktop.md) · [Examples](examples)

RynUI is a C++20 framework for native desktop apps such as monitoring dashboards and data management tools. You declare components in C++ and bind text, values and control states to your data. When the data changes, RynUI updates just the parts of the UI that depend on it.

Components and themes follow **Ant Design 6.6.5**. RynUI draws directly to a native window using system fonts and the GPU, with no embedded browser.

**0.1.0** lets you build a single-window app in your own C++ project. Windows x64 uses Direct3D 12. A Vulkan preview is available for Linux x64.

## Try the four examples

| Example | What to try | Program |
| --- | --- | --- |
| [Device manager](examples/desktop/devices_page.cpp) | Search for `DV-00`, filter by status, then edit a record. Clear the device name and save to see the validation message. Changes last until you close the app. | `rynui_device_manager` |
| [Device monitor](examples/desktop/monitor_page.cpp) | Watch CPU and memory usage update once a second. Pause to inspect the last 60 log entries. CPU temperature appears when a supported sensor is available. | `rynui_device_monitor` |
| [Component Gallery](examples/token_gallery) | Switch themes, languages and layout direction. Try a component and expand its C++ source. | `rynui_token_gallery` |
| [Counter](examples/desktop_app/main.cpp) | See how a standalone project opens a window, handles a click and updates a number. | `desk` |

If you have a [desktop package](docs/desktop-package.md), extract it first. Both device apps accept `--dark` and `--compact`, separately or together.

- **Windows** — Open the executable in the extracted `bin` directory, such as `bin/rynui_device_manager.exe`.
- **Linux** — Keep the `bin` and `lib` directories together and run the launcher from the package root, for example `./rynui_device_manager --dark --compact`.

## Build from source

Install Git, CMake 3.25+, Ninja, Python 3.10+ and a C++20 compiler. The first configure step downloads and verifies the pinned dependencies. The device examples use Chinese labels, so install a system font with Chinese glyphs.

```bash
git clone https://github.com/helywin/RynUI.git
cd RynUI
```

These commands build just the device manager. To try the monitor or Gallery, replace `rynui_device_manager` in both the build and launch commands with the program name from the table. The counter has its own project.

### Windows x64

Use MSVC in an x64 Developer PowerShell for Visual Studio.

```powershell
cmake --preset windows-msvc
cmake --build --preset windows-msvc-release --target rynui_device_manager
./out/build/windows-msvc/examples/Release/rynui_device_manager.exe
```

### Linux x64

Use GCC and install the Fontconfig, Wayland and other development packages listed in the [build guide](docs/development/building.md). Running the examples requires a graphical desktop and a Vulkan driver.

```bash
cmake --preset linux-gcc
cmake --build --preset linux-gcc-release --target rynui_device_manager
./out/build/linux-gcc/examples/Release/rynui_device_manager
```

## Build a counter

The [standalone project](examples/desktop_app) builds `desk` without the Gallery or test suite. Follow the [desktop guide](docs/desktop.md) to run it as supplied, or replace `main.cpp` in your copy with this complete program.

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

Themes and [design tokens](docs/design-tokens.md) control how components look. `LayoutStyle` controls how they fit into a layout. Switch between default, dark and compact themes in the Gallery. RynUI includes Simplified Chinese and US English [locale packs](docs/i18n.md) and supports [bidirectional text](docs/bidirectional-text.md).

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

| Platform | What we tested for 0.1.0 |
| --- | --- |
| [Windows x64](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/windows.md) | Windows 11, MSVC, NVIDIA RTX 5080 and D3D12. Tests covered window interaction, both device workflows and launching all four programs after extraction. |
| [Linux x64 preview](openspec/changes/110-20261212-deliver-first-desktop-release/evidence/linux.md) | Ubuntu 24.04 on WSL2, GCC, Wayland and software Vulkan via llvmpipe. All four programs launched after extraction. Hardware GPU testing on Linux is still pending. |

RynUI integrates from source and supports one top-level window at a time. The binary interface may change. Testing is incomplete for mixed-DPI monitors, system input methods and platform accessibility services. Component coverage tracks native behavior. Glyph shapes and antialiasing vary by system.

## Further reading

Most detailed guides are in Simplified Chinese.

- **App development** · [Public headers](include/ryn) · [Localization example](examples/i18n_app) · [Notifications example](examples/app_notice) · [Resources and deployment](docs/resources.md)
- **Build and debug** · [CMake presets](CMakePresets.json) · [Dependencies](docs/development/third-party.md) · [VS Code](docs/development/vscode.md) · [Code style](docs/development/formatting.md)
- **Framework design** · [Architecture](docs/architecture.md) · [Renderer](docs/renderer-contract.md) · [Portability](docs/research/multi-backend-portability.md)
- **Components and testing** · [Gallery pages](docs/development/gallery-pages.md) · [Web and native comparisons](docs/development/demo-differential-testing.md) · [Component status](docs/component-completion.md) · [Known issues](docs/open-issues.md)
- **Contributing** · [Changes](openspec/changes) · [OpenSpec tools](docs/development/openspec.md) · [Agent guidelines](AGENTS.md)

When reporting a bug on [GitHub Issues](https://github.com/helywin/RynUI/issues), include your OS, build preset and steps to reproduce it. For layout or rendering problems, please also include display scaling, GPU and driver version.
