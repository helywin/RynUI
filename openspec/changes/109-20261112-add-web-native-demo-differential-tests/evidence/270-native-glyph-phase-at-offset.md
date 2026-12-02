# 保留原点平移后的横向字形相位

- Windows DPR 1.5 的 Select 占位文本中，锁定 Chromium 的 `o` 位于第一档四分之一像素相位，旧 native 提交第二档。逻辑原点 356 加上约 110.249985 的前进量时，过早的 `float` 相加恰好落在相位分界。
- 原点与前进量以双精度计算到物理相位选定为止。只添加回归测试时，Windows MSVC Release 的 `rynui.glyph_scene` 因整数物理平移改变相位而失败。修复后 `rynui.glyph_scene`、`rynui.glyph_atlas` 通过 2/2，clang-format 22.1.3 检查通过。
- Windows 完整 D3D12 pilot 待验收。
