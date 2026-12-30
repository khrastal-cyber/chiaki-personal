# Chiaki Lab R22 · Xbox · 1.0.0.22
在解压目录中执行 bash build-personal.sh --build。需要 git 和已登录的 gh。确认后上传至 GitHub 独立分支 video/lab-1.0-r22-immediate-l2 并请求 Windows 构建。公开仓库会公开源码，构建成功后查看草稿发布。
选择 Immediate L2。旧版 Improved 设置自动迁移至 L2。3 缓冲，DXGI limit 2，D3D11 对象复用。F 组 SDR 零拷贝 RCAS 1.0 在槽位忙且在途帧少于 2 时尝试提前处理。第 10 页可查看 Early EASU 和 kept。

Stream FPS 默认 60。30 FPS 使用 100 Mbps 目标，重新连接时生效。切回 60 FPS 保留原码率设置。
