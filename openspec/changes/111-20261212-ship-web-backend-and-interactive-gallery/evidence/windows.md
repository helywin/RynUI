# Windows 与平台通用回归

2026-12-12，Windows 11 x64，MSVC，Ninja Multi-Config。

- `windows-msvc-headless-debug`、`windows-msvc-headless-release` 定向 CTest 各 14/14。四个渲染与架构检查覆盖 Canvas 资源事务、失效、纹理行距、裁剪、图像、字形、图层透明度、圆角、背景模糊和依赖边界。另十项覆盖文字排版、编辑、焦点、光标、清除、输入会话与多行文本。
- `windows-msvc-release` 构建设备管理、设备监控及相关测试。定向 CTest 3/3，包含 `desktop_workflows`、`desktop_d3d12_hidden` 和 `desktop_pages_d3d12_hidden`。

窗口用例在隐藏的 D3D12 窗口运行。未验证物理跨屏或系统输入法。
