# Chiaki Edge 1.0 E10 · Xbox Series X / S · 30 → 60
基于 Lab R22 的独立实验包，首次安装需配对。默认关闭帧生成。
在解压目录执行 bash build-personal.sh --build，由你确认后在 video/edge-1.0-e10-isolate 分支构建。不要使用已废弃的 E2。
## 首测
XSS 输出 60 Hz，Settings → Video 选择 HEVC SDR 或 H.264，先用 1920×1080 和 Frame Gen (SDR) → Fast。重连后请求 1080p30 / 100 Mbps，普通帧率和码率保留，关闭后恢复。支持 59.94 Hz。HDR 模式请先关闭帧生成。已知输出刷新率不在 59–61 Hz 时拒绝开启。无法读取 HDMI 刷新率时请自行检查。
在同一场景对比 Off + 30 FPS、Fast、Balanced，再测 4K。简洁 HUD 的 Real 与 FG 是每秒成功提交的真实帧和中间帧数，GPU 时间为插帧管线移动平均值，不含 FSR、呈现等待、解码或输入延迟。没有计时支持时为 0。详细 HUD 网络页含跳过数，第一帧无历史也会跳过。E4 先提交 12 张真实帧，再启用插帧。初始化错误回退 30fps。启动时临时保存 Off，统计到 30 张生成帧后恢复偏好。重启后 About 查看上次记录，LocalState/edge-e10.log 为完整启动记录。
## 实现及限制
从 Framelace d9c8a721ce75fc6496dc683d9b416a79f5be10ab 的 gui/src/frameinterpolator.cpp 移植光流算法。源码在 source/gpu.py 的 fgShaders 和 Backend 中，Windows SDK fxc 构建 12 个 Shader Model 5 变体。五层原始亮度图、双向 4×4 块运动估计、上一帧预测、矢量中值、亚像素修正、静态 HUD 与重影保护，生成独立 Y/UV 平面，复用现有色彩转换和超分。
针对 UWP 改用 DXGI 可等待交换链和 Present(1) 分两次提交，帧生成开启时覆盖常规呈现模式，不复刻 Qt 定时线程。积压、过期、重连会跳过生成。连续两个 10 秒窗口同时满足插帧 GPU 平均耗时超过 13.33 ms、估算丢失槽位超过 5% 时降一档，初始及降档后跳过一个窗口。估算按提交间隔，不能代表实际屏幕刷新。Fast 为最低档，降档不改保存的偏好。
仅支持 1080p SDR 输入、2×。插值依赖后一张真实帧，可能增加延迟。压缩噪点、转场与遮挡处可能出现伪影。需在 Windows SDK 和 Xbox 实测。

E8 诊断版。只在帧生成开启时按顺序测试金字塔复制、双向光流、运动估计、中值平滑和 Y/UV 合成。这五次仍显示真实帧，随后离屏测试一次完整合成，再启用插帧。所有 FG 阶段改用像素着色器。首次阶段检查会影响启动耗时。
Last FG startup 显示最后三条记录。stage 表示已进入，pass 表示该阶段后的真实帧提交成功。render SEH 是渲染线程异常码，系统直接终止时可能没有。完整记录在 LocalState/edge-e10.log。

E9 使用单独的 BGRA8 纹理作为生成帧输出。首个完整 GPU 探测帧只用于预热，不进入交换链。后续通过时限和队列检查才复制。首次记录 skipped 表示该生成帧被放弃，真实帧继续显示。若持续跳过，查看 HUD 的 FG 计数。

E10 Fast 诊断：首次生成帧被接受后，先提交 30 张真实帧，刷新历史再恢复连续插帧。Fast 不再创建额外的插帧计时查询，保留普通渲染计时。About 末行是最新记录，数字为已接受的生成帧数。Last FG startup 只能反映已写入的进度。
