# Chiaki Edge 1.0 E11 · Xbox Series X / S
在解压目录运行 bash build-personal.sh --build，使用 video/edge-1.0-e11-fast4k 分支。
## 同机对照
Xbox 4K60，应用内 3840×2160，HEVC SDR 1080p30，100 Mbps，Immediate L2，F / SDR RGB FP32 2x，FSR 1.0，锐化 1.0。手动选择 Fast 4K。旧 Fast 保留。
Fast 4K 沿用 Fast 的计时与启动策略。首张插帧后暂停 30 张真实帧。等 5 秒再比较同一段 30 秒的镜头移动。HUD 是提交率，GPU 计时不包含光流和最终复制。两种帧都保留同样的 FSR 路径。Fast 4K 不会自动切换分辨率或打开 FSR。
## 取舍
保留五层双向光流、亚像素修正、中值平滑和全分辨率合成。最细层缩小搜索范围，运动估计用四个双线性样点，合成比较两组矢量。矢量不一致且匹配误差大时倾向当前原图，局部可能出现顿挫。16 个着色器变体由 Windows FXC 构建。未实测锁帧及动态画质。
基于 Framelace d9c8a721ce75fc6496dc683d9b416a79f5be10ab，修改见 source/gpu.py。E11 仅供个人测试。
