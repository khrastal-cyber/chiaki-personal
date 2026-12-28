# Chiaki Edge 1.0 R20
独立安装，首次使用需重新配对。保留 Lab R19。默认 Adaptive + Off。HUD 10 的 Edge 0/1/2 对应 Original/Continuous/Adaptive。
仅 Early EASU 支持缓冲。用同场景分别测 Off、8、16.68。delay 是额外等待目标和上限，不是实测总延迟。可能增加操作延迟。
Original + Off 为恢复基线。Continuous 允许替代参考帧，Adaptive 额外处理连续 FEC 异常及累计丢失。两者都包含解码故障计数和看门狗。可能短暂花屏。
Mac 在本目录执行 python3 build-edge.py。需要已登录 gh，确认后将向公开仓库提交独立分支并启动 Windows 工作流。备用 bash build-personal.sh --build，二选一。
