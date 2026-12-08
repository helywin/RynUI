# Gallery 提交场景的裁切与漏画控制

- Windows MSVC Release、D3D12/DXIL、DPR 1.5 的正常、裁切及漏画场景各完成三个 Input 检查点。定向初始检查点使用同一锁定参考与冻结阈值，正常输入通过 159 项分层度量。
- 将真实字形实例的右侧裁切移至末字墨迹右边缘内 1 logical px。编辑内容、字节范围与字体来源一致，初始读回改变 32 个物理像素，比较器识别 3 条 typography 差异。
- 只从提交的绘制命令移除实际 `CloseCircleFilled` 字形。原有语义及保留绘制声明仍可观察，提交回执显示该字形缺失，初始读回改变 264 个物理像素。正式图标提交可见性产生首条 visual 诊断。
- 测试场景协议拒绝跨用例注入。Windows Release 的 native protocol、input 和 observation CTest 通过 3/3，Python 回归通过 55 项与 99 个子测试。普通系统字体入口通过 Button、Input、Select 共 3/3，完成 89 项检查和 46 次帧提交。完整平台 meta-test 仍按平台任务验收。
