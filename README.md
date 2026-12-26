# Chiaki Lab R15 · Xbox · 1.0.0.15
解压后进入目录，执行 python3 ../R15-upload.py，按提示确认后公开上传至 video/lab-1.0-r15-moonlight-l2，沿用原手动工作流和草稿发布。备用命令 bash build-personal.sh --build，二选一。
保留 Lab 身份和临时签名流程。覆盖安装失败时请保留原安装和设置。
选 Moonlight L2，保留 F 268，重连后第 2 页确认 DXGI limit 2。原 Moonlight Immediate 保留。
R15 保留 R14 的 F 组预热和提前提交。仅 Moonlight L2 调整双帧积压策略。连续八次队列有两帧，旧帧等待至少 1.2 周期、新帧至少 0.2 周期且解码间隔至少半周期，才跳过旧帧一次。空队列后保护 30 周期，追帧后冷却 180 周期。三帧及以上沿用原策略。
测试时在同一场景连续转镜头三分钟，比较第 4 页 Ready→draw 均值及第 10 页 runtime skips 增量。启动停顿单独看。
