# Chiaki Lab 1.0 R10 · Xbox Series S
包版本 1.0.0.10。沿用 Lab 身份及临时签名流程，覆盖安装仍待验证。若失败请保留旧版及设置，记录错误码。
## 构建
在 Mac 解压目录运行 bash build-personal.sh --build 或使用单独提供的 R10-upload.py。任选一种。确认后将公开上传到 video/lab-1.0-r10-fgpu，使用原工作流生成草稿。
## 变更
移除 Sync、Paced、Adaptive、V2、Feedback 的菜单和启动入口。原编号 4 至 8 启动时回落到 Immediate L2，0 至 3 保持。历史算法和离线回归夹具仍保留，旧版参考文件仅供追溯。
在原管线列表末尾追加 F2（2316，16×16 每线程一像素）、F3（4364，固定 4K RCAS 采样边界）、F4（6412，组合）。其余设置沿用。没有改动色彩公式、RCAS 降噪、音频、网络及输入。
## 测试
选 Immediate (latency 2, experimental)，1080p HEVC SDR，4K 输出，FSR1/RCAS，Sharp 1.0。每组重连，检查第 2 页 Immediate L2 与第 5 页选项编号、F RGB CS、FP32、RGBA16F。其他分辨率或 HDR 不作为有效实验。
按 F、F2、F3、F4、F 顺序，同地点预热 20 秒后连续转动 90 秒，诊断开关保持一致。记录第 2、5、9、10 页。复测最佳组和 F，观察边缘、细线、暗部与手感。出现异常切回 F 并重连。需实机验证画质与性能。
