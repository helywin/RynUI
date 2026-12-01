# 未选值 Select 的搜索光标

- 单选可搜索 Select 的空查询使用主字体框定位光标，选中值有无不改变这套定位。LTR 与 RTL 定向用例同时检查非空查询恢复编辑行光标。
- Windows MSVC HEADLESS Debug 与 Release 各通过 3/3，Linux GCC Release 通过 3/3。Linux 独立后台 Wayland/Vulkan 抓帧中，虚拟菜单和异步菜单两个空查询光标均从 22px 高修正为与 Chromium 一致的 19px，位置与宽度也一致。
- Linux 原生 Select 独立序列的 10 个检查点通过语义断言。本阶段未运行 Windows 原生截图或完整配对与 meta。
