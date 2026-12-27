# Chiaki Lab R18 · Xbox · 1.0.0.18
在解压目录中执行 bash build-personal.sh --build。需要 git 和已登录的 gh。确认后上传至 GitHub 独立分支 video/lab-1.0-r18-immediate-l2 并请求 Windows 构建。公开仓库会公开源码，构建成功后查看草稿发布。
选择 Frame pacing 末项 Immediate L2 Improved 后重新连接。第 10 页显示实际 Buffers 和 D3D11 reuse。正常为 5 和 On，DXGI limit 2。若 5 缓冲交换链创建失败会重试 3。GPU 复用开关仅用于其他模式。原版 Immediate L2 (Original) 保留 3 缓冲。旧 Moonlight 设置回到原版。
