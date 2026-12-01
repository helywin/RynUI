# Select RTL 弹层与富内容

虚拟弹层的选项行现在使用完整的内侧宽度，标签沿行内起始边排布。弹层富内容继承 Select 当前方向。单行 Input 根据继承的方向放置短文本和空光标，保留已有前后缀布局及显式段落方向。Web 记录实际弹层宿主的 CSS 方向，对比器通过所属 Select 核对这段作用域。

Windows MSVC HEADLESS Release 和 Linux GCC Release 的 Select、Input 定向组件回归分别通过 8/8。Linux Vulkan 私有 Wayland 实际完成十个 Select 检查点，行为断言通过。在打开虚拟弹层及编辑草稿两个检查点，选项文字都处于宽 340 的弹层右侧。Windows 锁定 Chromium 的 Select 弹层回归通过，确认 RTL 弹层与 LTR 触发器属于各自的配置作用域。39 项 Python 协议、延迟挂载和 pilot 定义测试通过。配对像素比较待正式复跑。
