# 锁定字体与 SVG 在浅色填充上的合成

Linux `linux-gcc-release` 私有 Wayland Vulkan llvmpipe 的真实回读中，禁用 Button 两字的 378 个物理像素分别用 Chromium N32 和原生 UNORM8 编码精确解释，实际 DPR 1。两侧的固定字体字形、位置及独立 Fontations A8 蒙版一致。

禁用 Select 的箭头使用相同的官方 SVG、独立 A8 蒙版及物理 viewport。Windows D3D12 DPR 1.5 的 70 个有墨像素和 Linux Vulkan DPR 1 的 40 个有墨像素全部逐端匹配。Web 使用整数蒙版合成。Vulkan SVG 读取浮点覆盖并按最近偶数转为 UNORM8。

在保留的真实裁片上，Linux Button 的 6 条文字诊断和两平台 Select 箭头各 3 条覆盖诊断归零。每组分别将 Web 或 native 的一个像素改动 1 个灰阶码，全部检出。分层回归 60/60。官方来源、裁片坐标和校准阈值未变。全量 pilot 和 meta 尚未通过。
