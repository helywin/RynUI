# 构建 RynUI

RynUI 的正式构建统一使用仓库内的 `CMakePresets.json` 和 `Ninja Multi-Config`。不要使用 Visual Studio generator、MinGW 或手写 build directory 代替 preset 验收。

## 基础要求

- CMake 3.25 或更高版本。
- Ninja。
- 支持 C++20 的工具链。
- Windows：带有 x64 C++ tools 的 Visual Studio，编译器必须为 MSVC。
- Linux：GCC 或 Clang，以及提供 `Fontconfig::Fontconfig` 的 Fontconfig 2.13 或更高版本开发包。
- 对 SDL_GPU 后端，原生 `BUNDLED` 构建会下载锁定的 shader host tool 输入。选择 `SYSTEM` 或交叉编译该后端时需要一份可在构建主机执行的 SDL_shadercross CLI。

Linux 原生 Gallery 还通过 pkg-config 要求 `wayland-client >= 1.18` 的头文件和链接库，用于有限自动验收的 `wl_surface.frame` 同步。Arch/EndeavourOS 由 `wayland` 提供，Debian/Ubuntu 对应 `libwayland-dev`；默认 bundled SDL/libdecor 的其他开发依赖见 [第三方依赖](third-party.md)。此依赖仅链接 example/native Gallery，普通交互运行不启用有限验收同步；Core、renderer/common 和 HEADLESS 不依赖 Wayland SDK。后台窗口验收必须使用私有 compositor runner，不回退到用户桌面。

私有 compositor 的临时 socket 使用系统临时目录，由 runner 创建权限为 `0700` 的独立 runtime 并在退出时清理。原始日志仍写入仓库 ignored `out/`。不要把 socket 放在 WSL drvfs 等不支持 Unix socket 或目录权限的源码挂载盘上。

`CMakeUserPresets.json` 已被忽略，可用于个人路径和本机 cache variable 覆盖；不要把这些值写入共享的 `CMakePresets.json`。

默认 preset 使用锁定归档的 `BUNDLED` 依赖模式。系统或 package-manager 提供的 SDL3 使用带 `-system` 后缀的 configure/build/test preset；完整规则与锁定值见 [第三方依赖](third-party.md)。

## Web 预设

在 Linux x64 或 WSL2 的 Bash 中激活 Emscripten SDK 5.0.7，确认设置了 `EMSDK`。以下命令只构建浏览器宿主及其 WebGPU 和 Canvas 渲染依赖。

```bash
source /path/to/emsdk/emsdk_env.sh
cmake --preset web-emscripten
cmake --build --preset web-emscripten-release --target rynui_browser
```

应用目标链接 `RynUI::Browser`。宿主使用 `<ryn/browser.hpp>` 和 `src/platform/browser/host.mjs` 对接页面，库本身不依赖 SDL、窗口系统、系统字体或桌面 shader 工具。资源边界见 [Web Canvas 后端](../renderer-contract.md#web-canvas-后端)。

## 编辑器

仓库自带 `.vscode/` 配置，用于 C/C++ IntelliSense：include 路径、宏和语言标准集中在该目录，任何 preset 都会生成 `compile_commands.json`。配置来源、生效条件和排查方式见 [VS Code 使用说明](vscode.md)。

自有 C++ / HLSL 的统一格式与检查命令见 [代码格式](formatting.md)。

## Windows / MSVC

推荐从普通 PowerShell 运行仓库包装脚本。脚本只负责定位 Visual Studio、进入 x64 Developer Environment，随后仍通过 presets 完成全部操作：

```powershell
./scripts/build-windows.ps1 -Configuration Debug
./scripts/build-windows.ps1 -Configuration Release
```

使用已有 SDL3 CMake package：

```powershell
./scripts/build-windows.ps1 -Configuration Debug -DependencyMode SYSTEM `
  -Sdl3Root D:/deps/SDL3 `
  -ShadercrossExecutable D:/tools/shadercross.exe
```

需要丢弃旧 CMake cache 并重新探测工具链时，加上 `-Fresh`。

Windows presets 在 configure、build 和 test 中设置 `VSLANG=1033`，优先使用英文诊断；只有中文编译器资源的机器仍会回退到中文。工程会在 UTF-8 控制台重新探测实际 `/showIncludes` 前缀，避免 CMake 的诊断解码差异让 Ninja 丢失头文件依赖。已有构建树若出现乱码前缀或头文件修改后没有重编译，先 `cmake --fresh --preset windows-msvc`，再对使用的 configuration 执行 `cmake --build --preset windows-msvc-debug --clean-first`（Release 使用对应 preset）；仅重新链接不能修复新旧对象的 ABI 混用。configure 与 build 应使用相同控制台编码。

如果已经位于 Visual Studio Developer PowerShell，也可以直接执行：

```powershell
cmake --preset windows-msvc
cmake --build --preset windows-msvc-debug
ctest --preset windows-msvc-debug
```

根工程会检查 generator 和编译器。Windows 上没有解析到 MSVC，或 generator 不是 `Ninja Multi-Config` 时，configure 会立即失败。

### Gallery 交互与滚动测量

交互体验和性能测量使用 Release configuration，在上述 Developer PowerShell 中执行：

```powershell
cmake --build --preset windows-msvc-release --target rynui_token_gallery --parallel 2
./out/build/windows-msvc/examples/Release/rynui_token_gallery.exe
```

`--scroll-acceptance` 会短暂打开原生窗口、自动滚动并退出，输出实际 DPI/视口、平均/p95 及同步/上传计数。启动预热不计入滚动采样；请勿同时运行构建或其他性能测试。此结果不替代高刷显示器的手动体验验收；本轮范围与数据见 [100 证据](../../openspec/changes/100-20261029-reduce-gallery-scroll-synchronization/evidence/02-gallery-scroll.md)。

## HEADLESS / Recording 合同构建

在 x64 Visual Studio Developer Environment 使用独立 preset：

```powershell
cmake --preset windows-msvc-headless
cmake --build --preset windows-msvc-headless-debug
ctest --preset windows-msvc-headless-debug
cmake --build --preset windows-msvc-headless-release
ctest --preset windows-msvc-headless-release
```

该 preset 选择 `RYNUI_PLATFORM_BACKEND=HEADLESS` 与 `RYNUI_RENDER_BACKENDS=RECORDING`，关闭原生 examples；保留 FT/HB/utf8proc 和锁定验证字体，跳过 SDL/libdecor、shader host tool、shader 输出与系统字体。后端变量是编译期列表，不是运行时设备探测；支持矩阵见 [renderer 合同](../renderer-contract.md)。

## 离线 shader（SDL_GPU）

`rynui_shaders` target 从 `shaders/` 中的 Quad、Glyph、RoundedEffect HLSL 离线生成 vertex/fragment 的 DXIL 与 SPIR-V：

```powershell
cmake --build --preset windows-msvc-debug --target rynui_shaders
```

输出位于对应 build tree 的 `generated/shaders/`。原生 `BUNDLED` 模式会构建锁定的 host CLI；要使用已准备的工具，可以在任意模式传入：

```powershell
cmake --preset windows-msvc `
  -DRYNUI_SHADERCROSS_EXECUTABLE=D:/tools/shadercross.exe
```

configure 会执行 `shadercross --help` 验证 override。交叉编译不会尝试执行 target binary；未提供 host override 时会立即失败。

SDL 示例会将生成的 shader 内嵌进 exe；Windows 使用原生 `.rc` / `RCDATA`，普通启动不依赖旁置
`shaders/` 或固定验收字体。默认系统字体、固定字体验收的显式准备目标及自有 `.rc` 接入见
[资源与部署](../resources.md)。

## Linux / GCC

Linux 示例通过 Fontconfig 读取当前桌面 `sans-serif` 与 `zh-cn` 默认字体。Fontconfig 是显式 REQUIRED 的平台服务；缺少开发包时 configure 会直接失败，不会把硬编码字体路径或 `fc-match` 子进程当作回退。

```bash
cmake --preset linux-gcc
cmake --build --preset linux-gcc-debug
ctest --preset linux-gcc-debug
```

把后缀换成 `release` 即可构建和测试 Release configuration。

## Linux / Clang

```bash
cmake --preset linux-clang
cmake --build --preset linux-clang-debug
ctest --preset linux-clang-debug
```

## 当前 targets

| Target | 职责 | 允许的直接依赖 |
|---|---|---|
| `rynui_reactive` | 响应运行时基础层 | 无 |
| `rynui_runtime` | 持久化 UI Runtime | `rynui_reactive` |
| `rynui_layout` | Layout 核心 | `rynui_runtime` |
| `rynui_graphics` | 平台无关图形层 | `rynui_layout` |
| `rynui_platform_sdl` | SDL init、Window 与输入/系统服务 | `SDL3::SDL3`、`rynui_input` |
| `rynui_renderer_common` | 场景事务、共同 GPU resources / draw 合同 | `rynui_graphics`、`rynui_text_scene` |
| `rynui_renderer_recording` | 拥有上传数据、范围/顺序/代际测试 | `rynui_renderer_common` |
| `rynui_renderer_sdl` | GPU binding、pipelines、uploads 与 present | 共同 renderer、SDL 宿主与 `SDL3::SDL3` 等内部 targets |
| `rynui` / `RynUI::RynUI` | 公开组件与平台无关 API | 组件、图形、响应式、字符串与主题 |
| `rynui_desktop` / `RynUI::Desktop` | [可选的单窗口宿主](../desktop.md) | 公开组件、系统字体、SDL renderer 与 SDL3 |

CMake 在 configure 阶段核对这些直接依赖，并扫描 `include/ryn/`，阻止公开 API 提前出现通用 `Modifier` 类型。公开 API smoke test 只依赖当前 facade；平台与 renderer 测试分别链接最小内部 target。示例应用会检查自身没有链接仅供构建使用的 `SDL3_shadercross` library。

Windows 的 SDL/GPU 生命周期实测记录见 [Windows GPU 生命周期验收](../validation/windows-gpu-lifecycle.md)。
