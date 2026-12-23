# Chiaki Lab R6 SDR · 1.0.0.6

基于 R5 Paced，沿用 Lab 身份，升级会覆盖原 Lab。保留原来的六种呈现模式。运行 bash build-personal.sh --build 上传新分支并触发 GitHub Actions，源码会随仓库可见性公开，成功后生成草稿。

## 对照测试

使用 1080p SDR NV12、4K 输出、FSR1/RCAS 1.0、FP32、Immediate L2、关闭附加提前渲染。切换 FSR pipeline 后重连。原有选项索引不变。第 5 页以实际 EASU 标签为准。
- A / Compute EASU / PQ LUT，opt 12，CS FP32，原始对照。
- F / SDR RGB FP32 2x，opt 268，F RGB CS。专用固定倍率 EASU 和 RCAS，沿用 A 的色彩转换。未做实机像素一致性验证。
- K / SDR Luma + Lanczos3 2x，opt 524，K Luma PS。R16F 亮度中间纹理。以灰度输入复用 FidelityFX FP32 内核，最终将降噪 RCAS、6×6 Lanczos3 色度重建及 RGB 转换合并。按色度位置调整采样，未知按中心处理。与 chiaki-ng 思路相近，非逐像素复刻。K 的转换成本计入 Sharp/output。无专用标签表示未启用或回退。HDR 和非目标格式走原版计算路径。
- 每组同场景预热 60 秒，记下第 10 页 runtime skips，再按相同路线运行 120 秒，记录第 2、5、9、10 页及 skips 增量。分位值含预热，GPU 每八帧采样。检查彩色小字、人物头发、霓虹边缘及灰阶。离屏旧测试不覆盖新路径。

## 调度核对

chiaki-ng 的 qmlmainwindow.cpp 在 direct_pending_frame 保存最新帧。开启混帧且串流活跃时按屏幕刷新间隔安排提交，否则参考配置的视频帧间隔。throttleFramePresentation 扣除历史渲染和交换估计，有积压时缩短目标周期。普通 L2 等 DXGI 空位后取最新帧，本次不增加节拍等待。改变调度应另做独立测试。
