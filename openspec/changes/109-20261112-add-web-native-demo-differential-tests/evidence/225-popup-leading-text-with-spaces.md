# 异步弹层合成图层中的占位文本空格

Linux 私有 Wayland/Vulkan（`linux-gcc-release`）、固定 Chromium 141.0.7390.37、DPR 1。Select `async-mounted` 的实际 Chromium LayerTree 在命令 5 绘制占位文本、命令 8 开始弹层阴影裁切。占位文本中的两个 ASCII 空格只有 advance，缺少字形轮廓和 baseline。曾因空格没有 baseline 拒绝整条绘制证据。观察器和比较器现在用实际 UTF-8 字节范围验证无墨迹的空格，仍要求可见字形与同条绘制命令的 baseline 一致。缺普通字形、NBSP 冒充空格和纯空格均不能建立此证据。

固定浏览器的 `WebBrowserTests.test_full_select_deferred_children_have_real_portal_instances_and_input_receipts` 1/1，另有 layered 83/83 和 shape witness 42/42。新 Web 截图与既有实际配对 tile 的 SHA256 一致。用其真实绘制记录重放该占位文本区域，726 个有字形的不同像素分别吻合各自的合成结果，局部诊断从上限 64 条降至 3 条。分别删除 Web 或 native 同一位置的 1 个可见像素均产生新失败。阈值、官方资源与真实整例判定保持原合同，三例 pilot 仍待全绿。
