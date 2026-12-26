# Chiaki Lab R14 · Xbox · 1.0.0.14
解压后进入目录，执行 python3 ../R14-upload.py，按提示确认后公开上传至 video/lab-1.0-r14-moonlight-l2，沿用原手动工作流和草稿发布。备用命令 bash build-personal.sh --build，二选一。
保留 Lab 身份和临时签名流程。覆盖安装失败时请保留原安装和设置。
选 Moonlight L2，保留 F 268，重连后第 2 页确认 DXGI limit 2。原 Moonlight Immediate 保留。
R14 在 Moonlight L2 的 4K SDR F 组预热 EASU 和 RCAS。绘制后余量至少 12ms 且在途旧帧少于两帧时，提前向驱动提交绘制命令，保持原 Present 时点。队列积压时，仅对已有更新帧且解码后等待至少四个周期的画面做额外清理。常规追帧后也抑制连续触发两帧追赶。预热可能增加首次出画前的等待。
测试时先观察进串流后的首次移动，再到机器人群连续转镜头。可在开始后 30 秒和游玩结束比较 HUD 第 2 页和第 10 页的增量。启动计数含首次提交后 30 秒。
