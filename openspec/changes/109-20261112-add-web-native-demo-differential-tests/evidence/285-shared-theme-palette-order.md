# 主题按声明顺序派生填充色

- 复查发现 `Dark → Default → Compact` 会在 Map 中重置颜色，但多个消费者只按算法列表是否包含 Dark 选色。现在 Theme 的派生与组件消费共用最终调色算法判断，Compact 保留其布局作用。同一组 Ant Design 中性填充用于 Select、Input、Skeleton、Rate 和 Segmented 原有颜色路径。
- 在 `42fa2b96` 的 Windows MSVC Release 工作副本上，同一公开 `ThemeConfig` 回归在修复前因 Map、Alias 和组件颜色不一致而失败，修复后定向 CTest 通过 9/9，覆盖 Theme、相关组件与原有 Token。
- 历史改动的基线检查使用 `42fa2b96` 的系统字体普通 Gallery 入口。隐藏 D3D12/DXIL 验收通过 Button、Input、Select 三例，执行 12 项检查并提交 89 帧。该范围覆盖系统字体与普通渲染路径，操作系统光标同步和 IME 未纳入此次检查。
