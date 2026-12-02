# 按实际阴影覆盖选择焦点框取证

- Linux Vulkan 的 `virtual-mounted` 扩展复放发现，直接用独立焦点框像素重算其上的弹层阴影，会把局部诊断从 9 项增到 28 项。比较器依两端已经绑定的弹层阴影像素覆盖，把独立焦点框 GPU 回读用于未被覆盖的像素。
- 原 348×16 裁片复验恢复至 9 项，结果逐项一致。`opened` 焦点框仍从 5 项归零，两端的单像素擦除均新增 6 项诊断。
- 锁定 Windows Python 的 layered comparison 89/89、shape witness 50/50。完整 pilot 和真实故障注入待验收。
