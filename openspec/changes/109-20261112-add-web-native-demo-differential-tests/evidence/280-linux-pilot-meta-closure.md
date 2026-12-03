# Linux 真实 pilot 故障注入与恢复

- `fbe9244172b4fcd69cba9743af90b131e93f65d0`，WSL Ubuntu 24.04，`linux-gcc-release`，私有 Mutter Wayland、Vulkan llvmpipe、锁定 Chromium 141.0.7390.37，实测 DPR 1。native observation CTest 通过 1/1。
- `meta-test --suite pilot --reference locked` 退出 0，7/7 子运行通过外层校验。首次正例及 3 次恢复均为 Button、Input、Select 通过 3/3。
- 三次真实注入均退出 1。Button padding +1 仅让 Button 失败，首条为 `initial` 的 `token`。错误提交仅让 Input 失败，首条为 `rejected-edit` 的 `logic`。重复回调也仅让 Input 失败，首条为 `accepted-edit` 的 `logic`。Select 在全部 7 轮通过。
- 7 轮的参考、用例、校准及源码绑定相同，16 项数值阈值复核一致，`desktop_fallback=false`，无参考缓存发布。子运行合计 5,550.325 秒，最后一次恢复耗时 824.032 秒。原始报告位于 Linux 本地 `out/dec03-handoff-fbe92441-linux/meta/runs`。
