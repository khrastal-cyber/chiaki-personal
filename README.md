# Chiaki Lab R11 · Xbox
Lab 1.0.0.11，沿用 Lab 身份与临时证书流程。未验证设备覆盖安装，失败时保留旧版和设置。
解压后在包目录运行 python3 ../R11-upload.py 或 bash build-personal.sh --build，二选一。确认后公开上传到 video/lab-1.0-r11-moonlight 分支，沿用手动工作流和草稿发布。
在 Frame pacing 选择 Moonlight Immediate，FSR pipeline 选择 F / SDR RGB FP32 2x。重连后第 2 页确认 Moonlight Immediate，第 5 页确认 opt 268。可切回原 Immediate L2。旧 F2/F3/F4 自动映射 F。
移植 Xbox 60 帧 Immediate 路径。复用原有队列、渲染耗时估算与分段等待，按 Moonlight 的硬件刷新计数和 QPC 时间估算周期，保留异常样本保护。5 缓冲 FLIP_DISCARD 失败时尝试 FLIP_SEQUENTIAL。保留 Chiaki 解码、GPU 资源回收和 F 着色器。未移植 PC 协议及输入。test-r4.py 为离线测试，不测 Xbox 帧率。
