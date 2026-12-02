# 同一 Chromium 绘制层上的弹层阴影和边线

- Linux 私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141 的 `async-delivered` 定向回放中，触发器边线和弹层阴影由 Chromium 在同一个未铺白的绘制层上依次合成。只采纳阴影前没有被其他绘制修改的像素。独立 Vulkan 回读验证原生绘制顺序。
- 17×17 像素区域验证了 28 组不同的 RGB8 像素，两条逐像素差异和两条局部覆盖差异归零。取样值在 Web 和原生分别为 221 和 223。擦除任一端均新增 4 项差异。
- Windows 旧 `opened` 区域使用重构后的 D3D12 回读再次验证了 3,052 组像素，保留 3 项裁图范围内的字形诊断。锁定 Python 的 layered comparison 89/89 和 shape witness 52/52，Node 语法检查通过。完整 pilot 和真实故障注入待验收。
