# 从浏览器开始

打开[在线示例](https://helywin.github.io/RynUI/)，点第一笔订单的「详情」，再点「确认发货」。表格里的标签和上方的待发货、运输中数量会一起更新。右侧的「组件」列出当前页面用到的控件，点「查看源码」可定位到实际编译的 C++ 文件。

## 还能试什么

- [项目看板](https://helywin.github.io/RynUI/#board)可以按成员筛选，编辑任务，开始、完成或重新打开一项任务。
- [团队向导](https://helywin.github.io/RynUI/#onboarding)可以试填表单、返回改选方案、核对费用和提交。示例不会创建真实账户或扣款。
- [设备管理](https://helywin.github.io/RynUI/#devices)复用了桌面应用里的筛选、分页和编辑表单。[设备监控](https://helywin.github.io/RynUI/#monitor)使用模拟采样，浏览器不会读取设备传感器。
- [计数器](https://helywin.github.io/RynUI/#counter)展示如何用一个 Signal 同时更新文字与按钮状态。

首次访问时，进度条下方是本次构建生成的界面预览。加载期间可以先看源码和文档，进度条消失后就能操作应用。数据只保存在本页内存中。重置、切换应用或刷新会清除本次修改。分享链接只记录示例与阅读位置。

按 Tab 在应用内切换焦点，按 Esc 后再按 Tab 可以离开。手机上用顶部菜单切换示例，向下滚动可查看组件和代码。窄屏下，订单和设备表格优先显示名称、状态与操作，点「详情」或「编辑」可查看其他字段。看板用页签切换任务状态，向导和监控会按可用宽度重排。屏幕比最小布局还窄时，点「原始大小」可横向滑动查看。

## 从源码构建

以下命令在 Linux x64 或 WSL2 的 Bash 中执行。准备 Git、CMake 3.25 或更高版本、Ninja、Python 3.10 或更高版本和 Emscripten SDK 5.0.7。SDK 放在项目外，首次构建需要网络。

```bash
git clone --depth 1 --branch 5.0.7 https://github.com/emscripten-core/emsdk.git ../emsdk
../emsdk/emsdk install 5.0.7
../emsdk/emsdk activate 5.0.7
source ../emsdk/emsdk_env.sh
cmake --preset web-emscripten
cmake --build --preset web-emscripten-release --parallel 4
python3 -m venv out/site-env
out/site-env/bin/python -m pip install --require-hashes -r web/requirements.txt
out/site-env/bin/python tools/build_web.py
python3 -m http.server 8080 --bind 127.0.0.1 --directory out/web-pages
```

浏览器访问 `http://127.0.0.1:8080/`。构建脚本使用 SDK 自带的 Node.js 运行刚编译的 Wasm，为各示例生成亮色、暗色及窄屏预览。只需发布静态文件，服务器需要正确提供 JavaScript 模块。应用需要支持 WebAssembly 异常、Canvas 2D 和 DecompressionStream 的浏览器。站点按相对路径加载资源，可以挂在项目子目录下。直接双击 HTML 文件会受浏览器本地文件策略限制。

## 接入自己的页面

CMake 目标 `RynUI::Browser` 提供浏览器宿主。先从[计数器源码](../web/counter.hpp)开始，把视图作为函数接入[示例入口](../web/showcase.cpp)。视图通过 `Binding<WindowSize>` 读取逻辑宽高。浏览器调整尺寸时，绑定重新计算布局，应用数据保持不变。

```cpp
#include <ryn/browser.hpp>
#include <ryn/flex.hpp>
#include <ryn/typography.hpp>
#include <emscripten.h>

extern "C" EMSCRIPTEN_KEEPALIVE void mount(float width, float height, float scale) {
    ryn::mountBrowser({{width, height, scale}}, [](ryn::Binding<ryn::WindowSize> view) {
        auto width = ryn::bind([view] { return ryn::dp(view.get().width); });
        ryn::Flex(ryn::FlexProps{}.layout(ryn::LayoutStyle{}.width(width)), [] {
            ryn::Text(u8"Hello, RynUI");
        });
    });
}
```

自行嵌入时，将此入口导出给 Emscripten。参考[页面加载逻辑](../web/player.mjs)，每个模块创建一个 [BrowserHost](../src/platform/browser/host.mjs)，传入画布与同一定位容器中的文本输入节点。把生成的 `host.js`、`webgpu.js` 和 `scene.wgsl` 放在同一目录。使用 HTTPS 或本机地址打开页面，浏览器才有机会提供 WebGPU。

```js
import { BrowserHost } from "./host.js";

const gpu = await BrowserHost.prepareRenderer();
const host = new BrowserHost(module, canvas, editor, reportError, gpu);
host.installFonts([regular, fallback, semibold, semiboldFallback]);
host.viewport(width, height, scale);
module._mount(width, height, scale);
```

这里的 `_mount` 对应上面导出的 C++ 入口，四份字体均用 ArrayBuffer 传入。若将两种字重的补充字形单独分发，首帧后可调用一次 `addFallbacks([regular, semibold])` 扩展字库。设备丢失时宿主会更换画布元素，外部代码应读取 `host.canvas` 或通过 `host.onSurface` 接收新画布。离开应用时调用 `destroy()`，业务计时器由应用自行取消。

## 渲染与限制

组件、布局、命中测试、文本整形与字形栅格化都在 C++ 中运行。两条渲染路径读取同一套[逻辑场景和上传事务](renderer-contract.md#web-canvas-后端)。示例底部会显示当前使用的模式。

- **WebGPU** 直接绘制背景、文字、图片和常用特效，复用已经上传的字形与图片。浏览器支持时优先使用。
- **WebGPU + CPU** 表示这一帧使用了背景模糊、渐变等当前需要软件绘制的效果。下一帧仍可继续用 GPU 绘制。
- **Canvas 2D** 在浏览器未提供 WebGPU、初始化失败或设备丢失时启用。普通悬停只重绘变动区域，窗口缩放和复杂合成可能需要整帧重绘。高像素密度下，连续动画会更吃 CPU。

体验站使用随站点分发的 Noto Sans 和 Noto Sans CJK SC 子集。首屏只等示例文字所需的字形，随后在后台加载其余常用汉字，输入内容不会发到服务器。加载期间，个别输入的汉字可能暂时缺字。加载失败时可在示例底部重试。罕用字、部分字符和表情仍可能缺字。使用自有内容时可更换字体。浏览器的文本输入和剪贴板受浏览器焦点及权限限制。当前示例没有实现多窗口、系统文件对话框或完整的屏幕阅读器语义树。

原生窗口、系统字体和桌面 GPU 的接入方式见[第一个 C++ 程序](desktop.md)。

## 验证站点

在生成网页的同一份源码下运行以下命令。第一项检查目录、源码、许可和发布文件范围。第二项使用 Playwright 在项目子路径启动本地服务，用无头 Chromium 操作六个示例，并将截图写入 `out/`。

```bash
python3 tests/web_assets.py
out/site-env/bin/python -m pip install playwright==1.65.3
out/site-env/bin/python -m playwright install chromium --only-shell
out/site-env/bin/python tests/web_showcase.py --screenshots out/web-check
```

已有 Chromium 时可以跳过浏览器下载，用 `--executable` 指定可执行文件。要确认设备确实提交了 WebGPU 绘制，可在有可用适配器的环境执行下面两项。第一项还会模拟适配器拒绝和设备丢失，第二项分别在 1 倍和 2 倍像素密度下连续移动鼠标，记录 GPU 与软件回退的耗时，计时期间不读回画布像素。

```bash
out/site-env/bin/python tests/web_showcase.py --executable /path/to/chrome --require-webgpu
out/site-env/bin/python tests/web_hover.py --executable /path/to/chrome --require-webgpu
```

浏览器测试加 `--url https://helywin.github.io/RynUI/` 可复验线上版本。检查默认使用当前 Git 提交，也可用 `--revision` 指定生成页面的完整提交号。
