# Windows 与平台通用回归

2026-12-12，Windows 11 x64，MSVC，Ninja Multi-Config。验证对象为 111 的 Canvas 后端、宿主边界与原有桌面入口。

- `windows-msvc-headless-debug` 和 `windows-msvc-headless-release` 定向 CTest 各 4/4 通过。覆盖 `canvas_renderer`、`scene_composition`、`scene_backend`、`backend_boundaries`。检查资源事务取消、失效资源、纹理行距、裁剪、图像旋转、字形覆盖、图层透明度、圆角遮罩、背景模糊和依赖反例。
- `windows-msvc-release` 构建设备管理、设备监控及相关测试。定向 CTest 3/3 通过，包含 `desktop_workflows`、`desktop_d3d12_hidden` 和 `desktop_pages_d3d12_hidden`。

窗口用例在隐藏的 D3D12 窗口运行。未验证物理跨屏或系统输入法。
