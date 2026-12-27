# Chiaki Personal 1.0 R6 · 1.0.0.6

在解压后的目录运行 bash build-personal.sh --build，核对仓库并输入 1.0。需要 Git、GitHub CLI 和已登录的仓库写权限。脚本从固定的 0077 基线创建 video/personal-1.0-r6，上传改动并请求 Windows Actions 构建。成功后检查 Releases 草稿。覆盖更新 Personal，不用卸载。若设备提示不受信任，请核对本次构建的 ChiakiXboxDev.cer。

## 串流设置

推荐 1080p60 HEVC SDR、Match HDMI 4K、Zero Copy、Early EASU / late slot (RCAS)、FSR 1.0、Sharpness 1.0 和 F RGB CS。重新连接后核对 HUD 第 5 页的 EASU F RGB CS 和第 10 页的 late slot attempts。格式、尺寸或着色器不满足条件时走兼容路径。

新装默认 Early EASU、FSR 1.0、锐化 1.0、F RGB CS、视频和网络快速路径及 D3D11 对象复用。升级保留原有开关，原 L2 Sync 映射到 Immediate L2，原 F 保留，其余旧管线映射到 Standard。乱序预算沿用旧值，未设置时为 16 ms。

R6 沿用 Personal R5 的包标识、资源和界面布局。视频包池扩展为 6×256 KiB、3×512 KiB、2×1 MiB。缩小 GPU 查询持锁范围，保留原版 Immediate L2 和独立 Early EASU。没有引入 Lab 专用的调度实验或额外管线。

可用 python3 source/check-build-payloads.py 校验工作流，用 python3 test-r4.py 检查文件和统计逻辑，后者需要 C++17 编译器。
