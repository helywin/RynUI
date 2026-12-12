# 第一个 RynUI 桌面程序

用 C++20、CMake 3.25+、Ninja Multi-Config 和 Python 3.10+ 构建。Windows 请在 Visual Studio x64 开发环境中使用 MSVC。Linux 使用 GCC，需要 Fontconfig、Wayland 与 SDL、libdecor 的开发依赖。完整列表见[构建说明](development/building.md)和[第三方依赖](development/third-party.md)。默认 BUNDLED 在首次配置时准备锁定的依赖。应用只依赖系统字体，中文界面需要系统中有中文字体。

## 从独立工程开始

复制 `examples/desktop_app/` 到空目录，保留其中的 CMakeLists、presets 和 main.cpp。在这个目录里执行对应命令，替换源码路径。如果直接在源码树的示例目录中构建，可以省略路径参数。

```powershell
cmake --preset windows-msvc -DRYNUI_SOURCE_DIR=D:/code/RynUI
cmake --build --preset windows-msvc-release
cmake --install out/build/windows-msvc --config Release --component RynUIDesktop --prefix out/run
./out/run/bin/desk.exe
```

```bash
cmake --preset linux-gcc -DRYNUI_SOURCE_DIR=/path/to/RynUI
cmake --build --preset linux-gcc-release
cmake --install out/build/linux-gcc --config Release --component RynUIDesktop --prefix out/run
./out/run/desk
```

`desk` 是一个中英文计数器。独立工程关闭 `BUILD_TESTING` 和 `RYNUI_BUILD_EXAMPLES`，省去 Gallery 和验收字体。用自己的工程时，在 `add_subdirectory` 前由 Windows 父工程启用 RC。为最终可执行目标调用 `rynui_target_desktop(my_app)` 接入 `RynUI::Desktop` 和内嵌 shader。可选的 `rynui_install_desktop(my_app)` 提供运行文件安装规则。Linux BUNDLED 请保留安装目录内的启动脚本、bin 和 lib，入口脚本负责定位配套的窗口装饰插件。

## 窗口与生命周期

```cpp
#include <ryn/rynui.hpp>

int main() {
    ryn::WindowOptions options;
    options.title = u8"Hello · RynUI";
    return ryn::run(options, [] {
        const auto window = ryn::currentWindow();
        ryn::Button(ryn::ButtonProps{}.onClick([window] { window.close(); }),
                    [] { ryn::Text(u8"关闭"); });
    });
}
```

- 在主线程调用阻塞式 `run`。一次运行一个顶层窗口，关闭后允许再次运行。正常退出返回 0，参数、初始化或呈现失败返回非零并写入标准错误。当前没有稳定的二进制 ABI 承诺。
- 在挂载和回调中取得 `currentWindow()`。可复制的 `WindowRef` 只在本窗口的 UI 线程有效，窗口失效后不能操作下一次运行。用 `bind` 读取 `size()` 订阅逻辑宽高与显示比例。窗口及布局尺寸均为逻辑单位。
- 后台工作只捕获 `window.dispatcher()` 和独立数据。命令使用 `post`，可覆盖的进度使用独立 `latest` 流。队列默认上限 1024 条，每次处理最多 64 条，可在窗口选项中调整。处理满载和关闭的示例见[线程投递](ui-dispatch.md)。关闭不自动中断应用自建线程，应用须负责停止和回收。
- 按需帧只在有变化或有动画时提交。`stats()` 与 `onFrame` 提供累计帧数、已变更信号、各次同步前去重的脏节点数、布局次数、材质与几何更新数、上传字节和绘制次数。数据用于定位重复工作，不能直接换算为帧率。回调运行于 UI 线程，不应阻塞。
- `hidden` 使用隐藏窗口与真实 GPU 离屏读回，供自动验收使用。普通启动走窗口呈现路径。平台无关的组件、状态和布局可继续使用 `RynUI::RynUI`，HEADLESS 不创建桌面目标。

## 两个业务示例

在仓库根目录配置对应的普通预设，再构建 `rynui_device_monitor`、`rynui_device_manager` 和 `rynui_token_gallery`。设备应用支持 `--dark`、`--compact` 及两者组合。源码在 `examples/desktop/`。

监控页每秒在后台读取本机 CPU 和物理内存。CPU 使用率来自两次系统时间差，首个样本会等待下一次采样。Linux 在能识别的处理器热区提供温度，其他情况显示不可用。暂停保留最后读数，恢复后重新采样，清空只删除记录。最近 60 条记录按时间倒序显示，采样行对应到达 UI 的快照。窗口关闭后停止工作线程。

管理页包含 12 条本地示例记录。搜索名称、编号或区域，按状态筛选，分页后仍以设备编号编辑。空白名称和区域不能保存，取消丢弃草稿，新增后回到列表第一页。数据仅在本次运行保留。

两个页面共用主题间距、标题层级和操作区，初始窗口高度随主题和行高调整。拉高监控窗口可看到更多完整记录。窗口缩窄时按可用宽度布局，长名称单行省略，编辑器保留原值。原生字体的字形边缘可因平台而不同。测试检查控件边缘、基线、字号、行高、内容裁切与交互。

## 生成运行包

用相同源码的普通 BUNDLED Release 构建。先按上文构建独立工程，再从仓库根目录运行下列命令。将 `/path/to/desk` 替换为独立工程位置。Windows 将 `linux-gcc` 换为 `windows-msvc`，并使用相应开发环境。

```text
cmake --preset linux-gcc
cmake --build --preset linux-gcc-release --target rynui_device_monitor rynui_device_manager rynui_token_gallery
python tools/package_desktop.py --consumer-build /path/to/desk/out/build/linux-gcc
```

脚本安装、归档、解压到新的路径，校验内容并运行 4 个隐藏窗口检查。Linux 需要已安装 Mutter 和 dbus-run-session，所有窗口验收均在私有 Wayland 下运行。默认输出在 `out/desktop-release/`。包内有校验清单、示例源码、依赖声明和使用说明。包不含开发用静态库、编译工具、系统字体或驱动。详见[资源与部署](resources.md)。
