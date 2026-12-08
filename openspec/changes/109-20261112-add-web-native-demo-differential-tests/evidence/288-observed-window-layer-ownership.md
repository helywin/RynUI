# 窗口层归属与分块回放

- Web 使用 Chromium 实际样例根的后端节点 ID 和绘制节点祖先链判定窗口层。Native 使用提交记录中的 `window_layer`。窗口层及其保护带使用主帧，文档层在物理像素坐标内连接实际分块。
- 使用 `dab1fa2a` 的 WSL Ubuntu 24.04、`linux-gcc-release`、私有 Wayland、Vulkan llvmpipe、DPR 1、锁定 Chromium 141 热跑采集回放。Button、Input、Select 的 17 对检查点和两侧 60 份分块通过证据检查。Select 的 5,061 个 Web 绘制条目中有 171 个窗口层条目，逐条归属与有效旧观察一致。文档分块覆盖完整，窗口层和保护带都在两侧主帧范围内。
- Windows Python 定向测试通过 134 项，按环境跳过 1 项。负例覆盖名称带 `.popup` 的文档节点、无该后缀的门户节点、缺块、错误裁图、边缘外漏与刚性原点偏移。虚报宿主边界的双侧实采负例见 [宿主边界证据](284-observed-context-host-bounds.md)。本次回放验证实际几何与裁切范围，平台像素结论见各自实跑记录。
