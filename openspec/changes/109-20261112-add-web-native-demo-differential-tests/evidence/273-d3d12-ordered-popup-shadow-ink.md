# Windows Select 投影与文字叠加

- 用 `windows-msvc-release` 构建锁定 Skia 校准器。在 Windows DPR 1.5 下，以已采集的锁定 Chromium 141 与隐藏 D3D12 的 Select `async-delivered` 图像验证 447 × 33 物理像素区域。
- 逐层 Skia 掩模与独立 D3D12 单层和整组回读精确匹配 14,751 对像素。该区域的诊断由 9 条降至 0 条，5 个字形身份合计保留 446 个可见墨迹证据点。保留投影并分别擦除 Web、native 的墨迹后，两侧都触发联合可见贡献差异，各报告至 64 条上限。
- 分层比较测试 92/92、形状对照测试 53/53 通过。Clang-format 22.1.3 校验 1,256 个源文件通过。局部复验使用原校准阈值，完整 Windows pilot 另行运行。
