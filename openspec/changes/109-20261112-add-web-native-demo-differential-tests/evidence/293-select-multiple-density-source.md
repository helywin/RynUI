# 多选项高度与起始留白来自同一主题计算

- 复核多选留白与芯片密度改动。历史计算把 `sizeXS / 2` 当作 `paddingXXS`，两者在 Default 默认 Seed 下同为 4，切到 Compact 后会分成 2 和 4。空编辑区与自定义前缀也曾直接使用普通 Input 的中号留白，遗漏选项 margin 与主题边框宽度。
- 使用锁定的 Ant Design 6.6.5 源码 `4a39f548`，在 Windows 的锁定 Chromium 141、DPR 1.5 下，从实际 DOM 读取 Default、Compact、`lineWidth=2`。已选项起始偏移均为 4 逻辑像素，对应高度 24、20、24。空编辑区和带自定义前缀的起始偏移分别为 12、8、10。
- Select 以 `paddingXXS` 同时派生已选项高度、内容留白和编辑区起始偏移。共享 Input 消费内部逻辑留白值，保留普通 Input 的 Token 和组件入口。动态切换主题和覆盖 Input 留白时，保留已选项身份和编辑器，不重建。
- 在旧 Windows MSVC Release 核心上运行新增回归，Compact 项按预期失败。修复后用 `windows-msvc-headless-debug` 和 `windows-msvc-headless-release` 各通过 13 项定向 CTest，包含 Select 状态、生命周期、Input 变体、双向文字和外部布局。当前记录覆盖主题与布局，Windows 新提交的完整原生配对另行追踪。
- 复核弹层时，锁定 Chromium 在 Default、Compact 和 `lineWidth=2` 的实际 Select 弹层上均读到 4 逻辑像素内边距，首项横纵偏移也均为 4。旧原生配方在 Compact 使用 `sizeXS / 2`，定向 CTest 复现失败。共享主题计算集中派生 `sizeXXS`，Select、AutoComplete、TreeSelect、Mentions 和 Dropdown 由该值获得弹层内边距。非默认 Seed 与显式组件覆盖通过回归。Windows `windows-msvc-release` 的受影响主题和组件 CTest 通过 10/10。
- `fed9c5a0` 的 Windows `windows-msvc` Release Gallery 用 D3D12/DXIL 和实际系统字体完成 Button、Input、Select、TreeSelect 的既有隐藏运行入口，4/4 通过，共 15 项检查、119 次帧提交，无桌面回退。
