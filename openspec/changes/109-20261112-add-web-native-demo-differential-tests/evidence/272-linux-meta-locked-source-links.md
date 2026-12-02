# Linux meta 官方源码链接

- `b25301e9` 的 `meta-test --suite pilot` 在首个子运行前退出 1。普通三例已通过，失败来自保护快照拒绝了锁定 Ant Design 源码中的 `.claude/skills`。
- 在 WSL Ubuntu 24.04 核对官方归档 SHA256，确认 `.claude/skills`、`.cursor/skills` 和 `CLAUDE.md` 三条链接的原始目标。保护快照按归档记录保存链接目标，正式参考快照覆盖 5641 个条目。Linux ext4 对照接受原目标并拒绝重指向后的链接。
- Windows 锁定 Python 的 meta 机制测试通过 30/30。测试覆盖已知目标、未获归档证明的链接以及运行中重指向。
- 官方参考和比较阈值保持原锁定配置。真实 pilot meta 仍需完整重跑。
