# Chiaki Lab R12 · Xbox
1.0.0.12。保留 Lab 身份和临时签名流程，覆盖安装如失败请保留原安装及设置。
在解压目录执行 python3 ../R12-upload.py 或 bash build-personal.sh --build，二选一。确认后公开上传 video/lab-1.0-r12-moonlight-l2，沿用原手动工作流及草稿发布。
选 Moonlight L2，原 F 268，重连后第 2 页检查 DXGI limit 2。保留 Moonlight Immediate 的原逻辑作为回退。
新模式保留 5 缓冲、刷新预测与空队列策略。仅已呈现过画面且收到带随机访问标志的断流恢复包时免除额外三帧预热。初次启动、损坏帧检查、关键帧请求保持原样。不会填补上游无帧的时间。
