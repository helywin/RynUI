# Pilot 基础判定控制

变更 109 的 4.2 使用声明的目标 ROI、样例 context 和 guard。比较使用各侧实测 DPR 与固定容器锚点，不缩放图像。合成输出按画层和文字、图标的局部墨迹分别判定。

Linux `linux-gcc-release` 在 `db27c34c` 使用实际 DPR 1、私有 Wayland/Vulkan 与锁定 Chromium 运行独立控制。校准通过并发布有限 pilot profile，训练和留出各 6 组，含 5 次重复与 1 次重启，26 项负控制全部检出。

- 整体向右偏移 1 logical px 仍测得 1，硬上限为 0.25。
- 移除 12 × 12 图标后，局部墨迹质量误差为 1，同时报告图标缺失。
- 两侧同时移除字形并保留边框后，仍报告独立轮廓和字形缺失。

在 Windows 对同版本源码执行 `demo_differential_regions_tests.py`、`demo_differential_runner_comparison_tests.py`、`demo_differential_layered_tests.py` 和 `demo_differential_formal_icon_tests.py`，共 94 项 Python 回归通过。

## Linux 锁定 Pilot

`db27c34c` 使用 `linux-gcc-release` 执行 `run --suite pilot --reference locked --offline --dpr native`。原生使用私有 Wayland/DBus、Mutter 46.2、隐藏窗口、Vulkan/SPIR-V 和 Mesa llvmpipe 25.2.8。浏览器为锁定的 Chromium 141.0.7390.37。两侧使用固定七文件字体链、DPR 1 和 1280 × 900 物理像素，`desktop_fallback=false`。

Button、Input、Select 分别完成 4、3、10 个检查点和 13、10、53 条动作回执。三例的独立语义断言及两侧归一化 callback trace 一致，无逻辑、布局或采集错误。复核两侧全部 34 张主图的 SHA256，以及 17 张原生主图的已完成 fence 和 scene revision 绑定。

命令返回 1。Input 通过，Button 有 119 条视觉或文字诊断，Select 有 1251 条。5.1 记录三例真实采集和机器判定已执行。要求正常路径与故障恢复均通过的 5.2 仍待验收。
