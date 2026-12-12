# Windows 桌面验收

2026-12-12，Windows 11 专业工作站版 x64，MSVC，Ninja Multi-Config，BUNDLED。使用系统字体、NVIDIA GeForce RTX 5080、D3D12 和 DXIL，窗口报告的显示比例为 1.5。

- `windows-msvc-debug` 和 `windows-msvc-release` 分别构建公开 API、内嵌 shader 和两项桌面测试。对应预设执行定向 CTest，Debug 4/4、Release 4/4 通过。检查点击、调整窗口尺寸后的布局、后台唤醒、空闲停止提交、退出与重开。
- 每个配置完成两款应用共 20 个状态的离屏读回，覆盖默认、紧凑、深色、暂停、编辑和无效提交，检查系统字形、读回与统计数字裁剪。另在独立的非活动 Windows 桌面运行 Release `rynui_desktop_native_tests direct3d12 --present-on-reopen`，重开后窗口呈现成功。
- 独立工程关闭示例和测试，安装到新目录并限制搜索路径后正常启动。按[部署步骤](../../../../docs/desktop.md)打包，Windows x64 ZIP 解压到另一含空格路径，校验清单通过。计数器、监控、管理和 Gallery 共 4/4 通过搬移启动。Gallery 覆盖 Button 页。

未验证跨物理显示器、真实系统输入法组合、无障碍服务及其他显卡。没有以自动输入代替这些平台实测。
