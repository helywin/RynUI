# 受控输入故障的逻辑判定

Linux 私有 Wayland/Vulkan（`linux-gcc-release`）、固定 Chromium、DPR 1。真实 `input-reject-commit` 故障采集完整。在 `rejected` 检查点，native 实际接受了 `acceptedx` 且光标在索引 9，Web 保留 `accepted` 且光标在索引 8。旧比较器将不同值的跨端光标位置差误报为协议错误（退出 2），丢失了已有的真实逻辑诊断。

比较器现在先校验 native 光标自身的颜色、尺寸及编辑区，再用相同值校验跨端位置。值已分歧时，两侧光标仍参加常规像素比较。重放同一对真实故障帧时，独立 oracle 保留两条 `logic` 诊断，受影响检查点另有 60 条视觉或文字差异。真实正常帧前后均为零诊断。layered 83/83、meta 单元 29/29。

新版本 `c0b06e57` 在同一 Linux 真实环境完成五次校准后，定向 `run --case antd665.input.controlled-edit.v1 --fault input-reject-commit --reference locked` 返回 1。首条差异为 `rejected-edit` 的 `logic`，共 66 条诊断，参考缓存未发布。完整三例 pilot 和 meta 仍待验证。
