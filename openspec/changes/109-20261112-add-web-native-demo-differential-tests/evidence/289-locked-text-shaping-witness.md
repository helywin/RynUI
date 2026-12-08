# 锁定字体整形与分组几何

- 跨端几何按两侧共同的最小 UTF-8 区间比较。锁定 Chromium 141 在 24 px 的 `office` 中为连字提供三个相邻 Range。去除端点重叠后的实际覆盖宽度为 22.71875 logical px，锁定字体中的连字 advance 为 22.704 logical px。缺失区间和需要跨行合并的区间仍失败。
- 原生字形对照直接从锁定 SFNT 字节整形，逐 run 核对字形 ID 和 UTF-8 cluster，再核对已提交 atlas 与灰度墨迹。WSL Ubuntu 24.04 的定向 CPU 对照检验了拉丁连字、组合字、CJK 和希伯来文 RTL run。错误字体字节、分割 UTF-8 字符、整形与 atlas 同时使用错误字形、仅 atlas 错误以及擦除连字实心像素均被拒绝。
- 在 `dab1fa2a` 的 Button、Input、Select 实采上，回放读取了 47 份 native 主帧及分块中的 5,417 条提交记录。普通文字的 267 个物理字形 mask 在修复前后的范围和字节均逐一相同。各平台完整判定见对应实跑记录。
- Windows 定向 Python 测试通过 164 项，按环境跳过 1 项。clang-format 检查通过。
- 行归属复验使用相同 Linux 实采检查点，Button、Input、Select 分别有 144、517、4,386 个可打印区间，两侧行号逐项一致。原图保留时，单独错报 Web 换行或 Native 字形所属行仍会失败。Windows 的 regions、runner comparison、layered 定向测试通过 122 项。
- 本次覆盖共享分组、native 字形身份及局部墨迹。Web 复杂字形的实际位置和编辑选区的完整平台覆盖仍按 6.2 验证。
