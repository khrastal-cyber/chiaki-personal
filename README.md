# Chiaki Lab 1.0 R5 · 1.0.0.5
## R5 Paced 安装与对比

从 Lab R4 升级时保留原安装，安装新包并按需信任本次签名证书。Chiaki Personal 使用另一包身份。原来选中的模式不会自动改变。断开串流，手选 Frame pacing 第六项 Immediate L2 Paced 后重新连接。

参考 moonlight-xbox 的 Streaming/Pacer.cpp、FrameQueue.cpp、moonlight_xbox_dxMain.cpp、Common/DeviceResources.cpp 与 pch.h，按 Chiaki 后端重新实现 60 FPS 客户端策略。PS5 协商未动。Paced 独立线程通过 WaitForVBlank 和 DXGI 刷新统计预测下一次刷新，使用最多 512 个间隔与微小漂移修正。输出不可用时轮询统计，统计未就绪时使用 HDMI 估算周期。优先 5 缓冲 Flip Discard，不支持时尝试 Flip Sequential，设备延迟上限 2。取帧前预留 CPU 渲染移动平均和 1.5 ms，初值 3 ms，上升系数 0.25、下降 0.05，逾期加倍。解码队列高水位 3、容量 5，I 帧优先，过载交替丢新旧，取出后还剩两帧及以上则追赶一帧。释放锁后等到目标时刻，再持设备锁调用 Present(0,0)。空周期不提交。可能增加线程开销、队列延迟和阻塞时间。

同场景分别测 L2、Sync、Paced 各 10 分钟，开启 DXGI 诊断，记录 HUD 1、2、4、5、9、10 页。先验证切页、断开、重连、挂起恢复。第 10 页 VBlank 1 代表最近一次硬件等待成功，0 代表未成功或正在启动。empty 是没有新帧的周期，含启动时间。overflow 是入队丢帧，catch-up 是取帧追赶，均已计入 skips。render late 是 CPU 在目标后才完成渲染指令记录，不能等同实际屏幕丢帧。预算含安全余量。Paced 不走 Sync 的提前 EASU 和等待槽位逻辑。

## 以下保留 R4 Sync 的设计与验收说明

本包用于生成 Xbox UWP 实验版。未包含签名安装包。构建入口和 Windows 依赖与 R3 一致。与 Chiaki Personal 并存，首次使用请重新配对 PS5。

## 主要变化

在 Frame pacing 列表末尾增加 Immediate L2 Sync。升级沿用原选择，首次安装仍以 L1 为默认。需要手动选择第五项并重新连接。普通 L2 可随时作为下一次连接的对照。未改动协议、码率协商、网络接收、音频、输入、HA 或着色器算法。

仅 Sync 在会话内启动额外的刷新观察线程。它约每 4 ms 查询 DXGI 的 SyncRefreshCount 和 SyncQPCTime，查询失败时延长至 32 ms。无需阻塞在 WaitForVBlank 上。最多保存 512 个有效间隔样本。获取第一组有效时间锚点后可按 HDMI 标称周期启动，样本充足后按实测周期预测。无可靠时间时不人为等待目标，不切换用户选择。DXGI 报告统计中断或布局重设时重新采样。

共享刷新截止时间，按 CPU 提交耗时、GPU 分段计时和近期迟交情况更新预算。允许最多 0.6 ms 的末段候帧请求，帧到即唤醒。系统唤醒可能有偏差。没有可用帧时仍按事件等待。交换链空位等待受剩余预算限制，超出预算后允许一次非阻塞提交。仅在离目标提交窗口很近时做最多 0.3 ms 的精细对齐，提前完成较多时直接提交。未增加固定排队。Sync 仍使用 Present(0, DO_NOT_WAIT)。

提前渲染仅适用于实际 DXGI limit 2、有等待对象、EASU + RCAS 且锐度大于零的场景。仅在空位暂时不可用且预算足够时执行。已开始的离屏帧如超过 16 ms、等来了新帧并且剩余时间充足，才允许放弃重画。待取队列仍仅保留最新帧。未改变 R3 的 GPU 查询频率和 HUD 开关资源生命周期。

## Xbox 验收

1. 两次测试使用同一场景、4K 输出、同一码率和锐度。开启 Detailed HUD 和 DXGI presentation diagnostics。先用普通 L2，再试 Sync。分别连接，确认第 2 页实际 DXGI limit 为 2。系统拒绝 L2 时底层仍可能只能提供 1。
2. 稳定 30 秒后和连续游玩 10 分钟后各记录 1、2、3、4、9、10 页。匀速平移镜头，比较运行期跳帧、超过 25/50 ms 的提交间隔、匹配刷新覆盖率和 P95/P99。第 9 页只统计匹配成功的部分帧，不能用作端到端输入延迟。第 10 页计数和分位数从视频后端启动起累计，重置视频后端会清零。60 秒帧率来自约 250 ms 轮询的累计差分。
3. 在关闭和开启 DXGI 诊断两种条件下，分别反复开关 HUD、跨第 9/10/1 页翻页、隐藏后恢复、断开重连、重置解码器、休眠和恢复。普通模式应显示 Observer off。Sync 检查样本数有增长，未能获取有效统计时会显示 No valid clock yet。若 HUD 崩溃，请保留崩溃记录及当时页码。
4. 运行期跳帧或 >25 ms 间隔应减少，同时检查实际跟手感、音频和匹配刷新尾延迟。若变差可手动选回普通 L2。没有预设自动切换。

## 第 10 页口径

- startup/runtime 按首帧成功提交后 30 秒分界。warmup 单列，不计入 skips。
- slot/draw/other 记录替换时渲染线程所在阶段，只能说明发生时间。Recovery 为清空待取队列，epoch 为已取帧失效，aborted 为提前渲染中止，busy 为 Present 拒绝，other 包括遮挡。
- Submit gap 是成功提交间隔。slot wait 和 lock 对应等待对象调用及绘制、提交两次设备锁采样。P95/P99 使用 0.25 ms 分桶。
- late/targets 记录在 Present 调用前已经晚于目标的次数。不能作为最终漏显帧数。slot budget hits 单独记录 Sync 的空位等待超时，包含零等待。
- kept 是提前渲染过程中已有新帧、仍保留当前帧的次数。timed 是短时提交对齐次数。Matched coverage 为可匹配刷新帧数占成功提交数量的比例。需在连接前开启 DXGI 诊断。
- HUD 隐藏后后台基础计数仍累计。Sync 的刷新观察独立于 HUD，可能引入额外开销，尚无 Xbox 性能实测。

在源码目录执行 `python3 source/check-build-payloads.py` 和 `python3 test-r4.py`。后者需要 C++17 编译器，校验原始解压目录的哈希并运行独立算法测试，不代替 Windows 构建。

## 构建与安装

独立安装包 ChiakiXbox.Lab100，版本 1.0.0.5。独立保存设置。请保留 R3 并手动对齐两端的测试参数。

## 在 Mac 上启动 Windows 构建

解压至下载目录，确保 Git 和 GitHub CLI 已安装，gh auth status 显示的账号有仓库写入和 Actions 权限。执行

```bash
bash ~/Downloads/Chiaki-Lab-1.0-R5-Paced/build-personal.sh --build
```

核对仓库 khrastal-cyber/chiaki-personal 和可见性。输入 1.0 会将源码推送至新分支 video/lab-1.0-r5-paced 并请求 GitHub Actions 构建。公开仓库的源码会公开。脚本从 video/0077-latency-lab 的 7f055013788fd2ce15ed8e6c32458fe07e196642 开始，基线变化或目标分支已存在时停止。不会覆盖旧分支。

[查看构建](https://github.com/khrastal-cyber/chiaki-personal/actions/workflows/xbox-personal-73.yml) 。分支已创建但触发失败时，在 Run workflow 选择 video/lab-1.0-r5-paced。成功后从 [Releases 草稿](https://github.com/khrastal-cyber/chiaki-personal/releases) 下载并按原 Xbox 开发者模式流程部署。构建依赖工作流下载的上游代码和 Windows 工具链。

## 界面与实机验收

首页及设置共用 personal-scene.png。冰川白背景在 3840 × 2160 画布合成，机身和手柄来自 3840 × 3840 产品图。UWP 请求按 3840 像素宽解码。最终显示清晰度受 Xbox 应用渲染尺寸及输出设置影响。背景与串流分辨率独立。

1. 确认旧版仍在。首页检查边缘、文字和焦点，进入设置逐页试用方向键、A 和 B。切换音频模式时检查相关行同步隐藏。返回并重启检查保存。
2. 配对后用 Local Connect 连接。测试 V12 和 V20 二次带宽声明，目标可选 100、150、200、250 Mbps。目标为请求值，PS5 实际输出随场景变化。
3. 在同一游戏场景检查 HUD 开关、声音、手柄、HDR、FSR、CAS、恢复串流及断开。确认休眠操作可取消。HUD 沿用 0078 的采样策略。关闭浮层后仍有后台计时。
4. 本地可运行 python3 source/check-build-payloads.py。离线校验不包含 Windows 编译、Xbox 显示及实际性能测试。

## 1.0 串流菜单

LB + LT + RB + RT 呼出右侧菜单，上下移动，A 选择，B 返回。详细 HUD 模式下，选中 Performance HUD 后可左右翻页。断开与休眠均需再次确认，默认选中 Cancel。
