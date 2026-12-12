# Web 验收

2026-12-12，[在线示例](https://helywin.github.io/RynUI/) 的发布版本为 [54defb81](https://github.com/helywin/RynUI/commit/54defb81cea5d94a570ea6458e3dbe6419df2ae7)。[GitHub Actions](https://github.com/helywin/RynUI/actions/runs/48965198331) 只构建、检查和发布 Pages。浏览器、性能与桌面回归均在本地执行。

- Ubuntu 24.04 x64（WSL2 和 GitHub Actions），Emscripten 5.0.7，Ninja Multi-Config。用 `web-emscripten` 配置，构建 `web-emscripten-release`。`tools/build_web.py` 生成站点，`tests/web_assets.py` 校验 140 个文件（含 24 张同版 Wasm 首帧预览）和 12 份许可声明。公网站点的 JS 模块、样式与 WGSL 文件均与本地发布构建逐字节一致。
- Windows 11，MSVC，`windows-msvc-headless-debug` 和 `windows-msvc-headless-release`，本轮定向 CTest 各 2/2。覆盖局部与整帧结果、透明叠加、纹理更换、遮罩、设备重绘和依赖边界。格式检查 1302 个文件通过，OpenSpec doctor 正常，严格校验 111/111。
- 公网 Chrome 158，`tests/web_showcase.py --require-webgpu` 通过六个应用、悬停跟随与清除、输入、触控、缩放、主题、空闲停帧和下载重试。适配器拒绝时可以使用 Canvas 2D。销毁设备后，订单变更、搜索和输入焦点保留。81 个文档入口无需加载 Wasm、WebGPU 模块或应用字体，44 处组件跳转与源码行一致。中英文 README 各 9 个在线入口通过。
- 本地 Edge 158 和 Chrome 158 验证 WebGPU。Firefox 159 和 Chromium 153 验证软件回退。Chrome 使用 NVIDIA Blackwell 硬件适配器，六个示例各对照亮色 1 倍和暗色 1.5 倍，切换为软件绘制后的 12 组静态画面 RGB 最大单通道差为 2/255。看板“进行中”波纹在减少动态效果、进入文档或离开页面后停止。
- 本地用相同 Chrome、两份发布构建和相同的 40 次悬停轨迹复测。2 倍像素密度下，旧版 `7694a786` 每次重绘整张画布，主线程帧回调耗时中位数 242.35 ms。新版 Canvas 2D 局部重绘 6.8 ms，WebGPU 直接绘制 1.4 ms。
- 公网 `tests/web_hover.py --require-webgpu`，Chrome 158，1440 × 1024，普通动画，预热后每组扫过订单行 40 次，计时期间不读回像素。在 2 倍像素密度下，WebGPU 主线程帧回调耗时中位数 1.0 ms，P95 1.5 ms，悬停不重复上传纹理。从接收指针事件到队列完成回调中位数 5.45 ms，P95 6.3 ms。软件回退帧回调中位数 6.1 ms，P95 6.9 ms，提交区域中位数占画布 12.18%。计时不含物理显示器刷新时间。

首次访问受网络影响，单独在 Chrome 计时，冷缓存约 3.0 秒出现预览，52.8 秒可操作，缓存后重载约 1.16 秒。预览是构建时画面，监控采样时间会随构建改变。大面积模糊等特殊效果仍走软件路径。触控和输入法合成由自动化模拟。未验证实体手机、系统输入法或 Safari。罕用字和部分表情可能缺字。
