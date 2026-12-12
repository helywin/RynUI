# 0.1.0 首版核对

交付源码为 `0077947b9cebf453227bcfca6c767bc84070327a`。此后仅更新本 change 的验收摘要和任务状态。运行包、校验文件、截图和原始日志保存在本机 out 目录。

## 平台通用

- Windows 11 x64、MSVC、Ninja Multi-Config。按 `windows-msvc-headless-debug` 与 `windows-msvc-headless-release` 构建并执行定向 CTest，两种配置各 57/57 通过。包含线程投递、响应式生命周期、帧调度、资源、主题、布局、输入、表格、表单、统计、分页及两个应用工作流。HEADLESS 构建未引入桌面或 SDL 渲染目标。
- 两个工作流覆盖浅色和深色、常规和紧凑、100%、125%、150%、200% 缩放共 16 种组合，每组检查常规和窄窗口。检查标题与操作区、内容边缘、行高、基线、文字裁剪、控件间隔、焦点和缩放取整。覆盖监控启停与旧消息、清空与 60 行上限，以及管理页筛选、分页、编辑、错误校验、取消、保存与长名称省略。
- 修复纵向 Flex 在临时宽度下锁定子项高度的问题，Flex 与 Space 复用摆放更新的测量结果。统一主题中性色、图标留白和滚动条间隔。紧凑主题的三份旧基准仅同步五个弹层间距与对应标识，沿用已生效的 `sizeXXS` 规则，未改变差分阈值。文本校验沿用编辑器的 Unicode 空白分类。
- 运行 `python scripts/format-code.py --check`、`openspec doctor --json`、`openspec validate --all --strict --no-interactive` 和 `git diff --check` 通过。

## 交付边界

[Windows](windows.md) 和 [Linux](linux.md) 分别验证四个程序。两个归档的 SHA-256、包内清单及版本均已核对。两端 Gallery 内嵌的源码摘要一致，示例与框架的变更文件也和 Linux 构建输入一致。范围内未遗留已复现的关键阻塞。

首版提供单窗口源码接入，管理示例仅保留会话数据。传感器不可用时明确显示缺失。109 保留独立验收状态。本轮不承诺 Chrome 逐像素一致、稳定二进制 ABI 或全量组件及平台实机覆盖。
