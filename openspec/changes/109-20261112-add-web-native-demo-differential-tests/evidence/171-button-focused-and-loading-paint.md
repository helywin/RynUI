# Button 焦点环与加载态边角

Linux 私有 Wayland、Vulkan llvmpipe、DPR 1 的真实 Button 采集显示，焦点环与填充在两端使用不同绘制顺序。加载态先在独立表面合成阴影和填充，再对整组应用透明度。比较器根据实际采集到的顺序、颜色、边框和表面范围，分别重算 Chromium 与原生的 RGB8 编码。只有两侧的实际像素都与独立重算一致，才将该像素计为同一视觉来源。

`linux-gcc-release` 正式构建 Gallery、校准控制及 native observation target 成功，定向 CTest 1/1，Python 94/94。使用原真实截图和同一校准阈值重放初始、悬停、焦点、加载四个检查点，均为 0 条诊断。在焦点环和加载态分别更改两侧的单个像素，4/4 均在改动位置检出。完整 Linux paired 和 Windows 复验待完成。
