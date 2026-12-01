# Underlined 底边斜接

锁定 Chromium 的 Underlined Select 四边各占 1 logical px，只有底边有颜色。相邻透明边与底边斜接。Windows DPR 1.5 的 1970 个回读像素与斜接面积模型一致。修复前的原生回读与矩形模型一致，两个端点共差 6 个像素。

原生渲染用同一个底边图元表达完整边框和斜接端点，在物理像素方框内积分覆盖。保留现有 hard clip 和 112 字节实例步幅。差分从实际提交的底边几何恢复多边形。

Linux `linux-gcc-release` 构建通过，定向 CTest 8/8，其中包括私有 Wayland/Vulkan 原生回读。分层 Python 回归 59/59。真实 Select fixture 完成 10 个检查点，未发现语义问题。DPR 1 的左右端点及邻接 guard 共 108 个像素，通过独立多边形面积检查。专项 GPU 测试另以模拟场景比例 1、1.5、2 校验两端，平台实测 DPR 为 1。

Windows `windows-msvc-release` 构建通过，定向 CTest 8/8，其中包括隐藏 D3D12 原生回读。真实 Select fixture 完成 10 个检查点，未发现语义问题。平台实测 DPR 1.5，左右端点及邻接 guard 共 108 个像素通过独立多边形面积检查。
