# Chiaki Lab R13 · Xbox · 1.0.0.13
解压后进入目录，执行 python3 ../R13-upload.py，按提示确认后公开上传至 video/lab-1.0-r13-moonlight-l2，沿用原手动工作流和草稿发布。备用命令 bash build-personal.sh --build，二选一。
保留 Lab 身份和临时签名流程。覆盖安装失败时请保留原安装和设置。
选 Moonlight L2，保留 F 268，重连后第 2 页确认 DXGI limit 2。原 Moonlight Immediate 保留。
R13 在绘制开销估计较低且队列为空时，利用原刷新前等待时间额外检查最多 1 ms。连续 8 次出现两帧积压且新旧帧均超过年龄门槛才额外跳过旧帧，额外追帧间隔至少 180 个周期。三帧及以上沿用原策略。不能填补上游无帧的时间。
