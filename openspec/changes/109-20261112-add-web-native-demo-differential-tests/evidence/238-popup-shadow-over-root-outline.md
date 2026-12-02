# Linux 100% 的弹层阴影与底层描边

- Select `opened` 的灰色描边在 Chromium 根图层 10 绘制。核对该描边的填充和描边命令以及之前的不透明白色，再使用回放取得实际底色。比较器按顺序应用已验证的弹层阴影源。
- Linux GCC Release、私有 Wayland、Vulkan llvmpipe 与锁定 Chromium 141.0.7390.37 的同一对截图中，268×40 区域的差异由 13 项降至 5 项，核对了 290 个两端字节不同的像素。任一侧抹掉一个边缘像素后均重新报错。
- Linux 实际浏览器用例 1/1，Python shape witness 46/46、layered comparison 83/83。完整双端 pilot 待复验。
