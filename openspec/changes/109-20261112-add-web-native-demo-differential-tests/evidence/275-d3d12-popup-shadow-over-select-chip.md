# Windows Select 投影覆盖标签底色

- 锁定 Chromium 141 在 DPR 1.5 下重新采集 Select。实际投影层的命令证明，`virtual-mounted` 与 `async-mounted` 在前序带裁剪的文字之前保有透明区域，`async-delivered` 的共享绘制层拒绝该证明。
- `virtual-mounted` 第 3 张分块图的 SHA256 与原采集一致。以实时命令回执、独立 Skia 投影掩模和隐藏 D3D12 灰底回读复验该局部区域，398 对像素精确匹配，诊断从 13 条降到 11 条。保留标签底色并擦除任一端投影，两端各自触发差异。
- 锁定 Chromium 的 Select 自动测试 1/1 通过，用时 179.529 秒。形状对照 54/54、分层比较 92/92 通过。局部复验使用原校准阈值。
