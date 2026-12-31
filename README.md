# Chiaki Edge 1.0 E13 · Xbox Series X / S
在解压目录运行 bash build-personal.sh --build。分支 video/edge-1.0-e13-early。
选择 Fast 4K Early。对照档 Fast 4K。旧 Balanced 和 High 设置回到 Off。
保持 4K60、HEVC SDR、100 Mbps、Immediate L2、F / SDR RGB FP32 2x、FSR 1.0、锐化 1.0。
启动仍先插一张再恢复 30 张真实帧。稳定后提前执行离屏光流、插帧超分以及后续真实帧 EASU。写入交换链前等待时隙。
Fast 4K Early 保留约 25 ms 的帧龄限制和积压保护，取消连续两次真实帧晚提交后强制跳过下一次插帧的规则。
B 是插帧前因超时或积压而跳过的累计次数，A 是中间帧绘制成功后未通过复制前检查的累计次数。均按连接累计，不包含全部跳帧。HUD 只统计提交，无法确认实际扫描输出。GPU 均值不包含光流。

保留五层双向光流、亚像素修正、中值平滑和全分辨率合成。最细层缩小搜索范围，运动估计用四个双线性样点，合成比较两组矢量。矢量不一致且匹配误差大时倾向当前原图，局部可能出现顿挫。16 个着色器变体由 Windows FXC 构建。未实测锁帧及动态画质。
基于 Framelace d9c8a721ce75fc6496dc683d9b416a79f5be10ab，修改见 source/gpu.py。E12 仅供个人测试。
