# Select 空查询的聚焦光标

锁定 Chromium 的真实 Select 在展开以及选中收起后都保留聚焦。LayerTree 绘制命令记录的光标为 1×19 logical px，两个检查点的位置一致。原生收起后原先以完整编辑行高绘制光标，Windows DPR 1.5 的提交几何为 1.33×21.33 logical px。

可搜索的单选 Select 已有选中值且查询为空时，聚焦光标使用输入起始边和字体盒。正常文本输入和合成态继续使用编辑器自己的光标位置。浏览器观测覆盖独立的实际合成层，同时保留现有样例的绘制材质校验。

Windows `windows-msvc-release` 构建和 2 项定向 CTest 通过。锁定 Chromium 定向用例通过。隐藏 D3D12 的真实 Select 完成 10 个检查点且语义错误为 0。展开和选中收起的提交几何均与 Chromium 一致，收起后两行有墨像素为 RGB 31，相邻像素为 RGB 255。拒绝打开和失焦后均未观测到光标。

Linux `linux-gcc-release` 构建和 2 项定向 CTest 通过。锁定 Chromium 定向用例通过。私有 Wayland Vulkan llvmpipe 在 DPR 1 完成真实 Select 的 10 个检查点，语义错误为 0。展开及选中收起的提交几何与 Chromium 一致，两个光标像素为 RGB 31，相邻像素为 RGB 255。
