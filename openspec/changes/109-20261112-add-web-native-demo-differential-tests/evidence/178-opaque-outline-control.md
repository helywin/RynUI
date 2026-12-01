# 白底圆角边框独立对照

- 通过 Chromium 实际绘制命令核对透明层上的白底、描边中心线和圆角几何，再在独立空白页面以相同几何与材质重画。原生侧仍从实际提交的白底和描边几何独立生成物理覆盖率。比较只在两侧分别匹配各自的 RGB8 时采用该证据。
- 固定 Chromium 在 Linux 1 DPR 和 Windows 1.5 DPR 的边缘对照共精确匹配 12,352 个像素。三个 Linux 真实局部诊断由 3 条降至 0，三个 Windows 对照局部继续通过。六处局部逐侧修改一处像素，12 次均新增失败。
- `linux-gcc-release` 和 `windows-msvc-release` 所需目标构建均通过，各平台原生观测 CTest 1/1 和实际 Chromium Select 回归 1/1。形状、分层和 runner Python 共 100/100。完整 Select 配对和故障注入仍待通过。
