# Linux 锁定参考正常 pilot

- `b25301e93fd275b6da1d9718bf42693ba44e8b5e`，WSL Ubuntu 24.04，`linux-gcc-release`，Vulkan llvmpipe，DPR 1，`desktop_fallback=false`。native observation CTest 通过 1/1。
- `run --suite pilot --reference locked` 退出 0。Button、Input、Select 通过 3/3，三例差异数均为 0，协议和运行错误为 0。报告计时 791.2 秒，其中比较 546.1 秒。
- 重新校准的 16 项阈值与 `6d992a4b` 的同平台校准逐项相同。正式报告保存在本地 `out/dec03-handoff-b25301e9-linux/paired`。Task 5.2 的故障注入和恢复仍在同一锁定批次验收。
