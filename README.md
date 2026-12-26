# Chiaki Lab R16 · Xbox · 1.0.0.16
解压后进入目录，执行 python3 ../R16-upload.py，按提示确认后公开上传至 video/lab-1.0-r16-immediate-l2，沿用原手动工作流和草稿发布。备用命令 bash build-personal.sh --build，二选一。
保留 Lab 身份和临时签名流程。覆盖安装失败时请保留原安装和设置。
选 Frame pacing 第三项 Immediate (latency 2, experimental)，保留 F 268，重连后第 2 页确认 Immediate L2 和 DXGI limit 2。
R16 仅调整原版 L2。渲染线程提高到 Above Normal。短时间连续解码时最多暂存两帧，获得提交机会后复查旧帧，解码后等待达到 12ms 或入队超过或达到 20ms 时优先新帧。无新增定时等待。保留 R15 的 Moonlight L2 供对比。
