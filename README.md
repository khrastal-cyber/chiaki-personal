# Chiaki Lab 1.0 R7 Chroma · 1.0.0.7

以已编译的 R6 为基础，更新同一 Lab 应用，不影响 Personal。先保留 R6 安装包。Mac 解压后执行 bash build-personal.sh --build 并按提示输入 1.0。脚本会向 khrastal-cyber/chiaki-personal 推送新分支 video/lab-1.0-r7-chroma 并请求 Windows Actions 构建。源码遵循仓库可见性，成功后生成草稿。

## 实机验证

保持普通 Immediate L2、1080p HEVC SDR NV12 输入、4K 输出、FSR1/RCAS 1.0、FP32。切换 FSR pipeline 后重连。第 5 页查看实际 EASU 标签，仅凭 opt 编号不能确认成功启用。

- K / SDR Luma + Sep Lanczos3，opt 524，K Sep L3。替换 R6 K，保留选项位置。先在 3840×540 RG32F 中做横向色度滤波，再在输出像素着色器中完成纵向滤波。两遍都用 R6 的六抽头权重，不在中途截断。增加约 15.82 MiB 工作纹理。
- M / SDR Luma + HW Bilinear，opt 1036，M HW Bilinear。一次硬件线性采样读取 UV，按解码面实际尺寸归一化并限制到有效色度区域。可能改变彩色细节。
- 两组共用亮度 FP32 EASU、R16F 亮度纹理、降噪 RCAS 1.0 和色彩转换。未知色度位置按中心处理。未满足条件或创建资源失败时可回退到原 RGB 路径。A、F 及 HDR 沿用 R6 行为。
- 第 5 页 Sharp/output 包含色度处理和 RGB 输出，K 包含两遍，比较时一起看 GPU 总耗时。每组同场景运行两分钟，拍第 5、9 页。若有卡顿再拍第 10 页。留意红蓝小字、远处招牌和发丝。比较 R6 K 需要用同条件的历史数据。旧离屏基准不覆盖 K/M。

本地运行 python3 source/check-build-payloads.py 和 python3 test-r4.py 验证载荷及离线逻辑。Windows FXC、UWP 编译和主机性能需另行验证。
