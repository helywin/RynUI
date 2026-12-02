# 保留原点平移后的横向字形相位

- Windows DPR 1.5 的 Select 占位文本中，锁定 Chromium 的 `o` 位于第一档四分之一像素相位，旧 native 提交第二档。逻辑原点 356 加上约 110.249985 的前进量时，过早的 `float` 相加恰好落在相位分界。
- 原点与前进量以双精度计算到物理相位选定为止。只添加回归测试时，Windows MSVC Release 的 `rynui.glyph_scene` 因整数物理平移改变相位而失败。修复后 `rynui.glyph_scene`、`rynui.glyph_atlas` 通过 2/2，clang-format 22.1.3 检查通过。
- `a23ecb83` 的 Windows DPR 1.5 完整 pilot 使用同一参考与 16 项原阈值。对应的 33 条 `o` 字形记录均从第二档回到第一档。40 张 Web 图的 SHA256 一致，13 张 native 图发生变化。
- Button、Input 通过，Select 诊断从 759 条降到 662 条，原有 122 条高对比文字颜色诊断归零。退出码为 1，运行错误为 0，`desktop_fallback=false`。配对运行耗时 1,661.359 秒，其中比较 1,135.562 秒。投影及剩余差异继续复验。
