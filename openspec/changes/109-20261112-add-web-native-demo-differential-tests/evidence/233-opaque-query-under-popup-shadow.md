# 异步弹层下的查询文字

- Linux 锁定 Chromium 141.0.7390.37 的 Select `async-delivered` 中，查询文字 `query` 先在不透明白底上绘制，随后在同一 compositor layer 依次叠加三道弹层阴影。实际绘制前缀保留文字和完整阴影顺序。比较独立核对字形墨迹、原生阴影顺序和两侧的实际像素。
- 使用同一 Chromium 截图与 Linux 私有 Wayland/Vulkan 原生回读复跑，45×22 逻辑像素区域的 22 项差异归零，其中包含 2 项缺少字形见证。独立核对了 108 个两端字节不同的像素。两端分别抹掉一个文字像素后均重新出现覆盖差异。
- 完整 Select 浏览器 adapter 1/1，layered comparison 83/83。参考截图和阈值沿用现有合同，整套双端验收仍待复验。
