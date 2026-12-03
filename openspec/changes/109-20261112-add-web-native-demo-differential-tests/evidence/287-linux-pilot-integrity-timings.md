# Linux pilot 完整性与耗时

- `dab1fa2a3d32e6e1aedf3d651cab191a238a23c2`，WSL Ubuntu 24.04，`linux-gcc-release`，私有 Mutter Wayland、Vulkan llvmpipe、锁定 Chromium 141.0.7390.37，实测 DPR 1。native observation CTest 通过 1/1，重新校准的 16 项阈值逐项一致。
- `run --suite pilot --reference locked` 冷跑和热跑均退出 0，Button、Input、Select 均为 3/3。冷跑 1,013.117 秒，参考缓存 3 次未命中及 3 次发布。热跑 1,013.865 秒，3 次命中并执行真实浏览器复验，零发布。热跑预检 239.205 秒、比较 558.490 秒，超过 300 秒目标。该运行早于后续比较和校准扫描提速。
- Button 实际输出首帧后向本次拥有的 Gallery 进程发送 SIGABRT。普通 runner 保留退出 4 的 JSON/JUnit，适配器退出 250，进程与私有 Wayland socket 均清理，零参考缓存发布。冷、热及崩溃三轮均为 `desktop_fallback=false`，崩溃运行的窗口进程只连接私有 Wayland。
- 锁定 Web 源版本改错时外层 meta 退出 1。基于先前实际 pilot 报告，单独移除一个 case、清空观察流、清空首张 GPU 图和跳过真实 pointer-down 回执，外层 meta 各退出 1。错误 profile 版本、宽松 mask 和与保护区域相交的 mask 由普通 runner 预检拒绝，各退出 2，均保留失败报告且未启动样例。故障和基线证据保存在各自本地 `out/`。
