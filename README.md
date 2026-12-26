# Chiaki Lab R9 · 1.0.0.9

从用户已编译安装的 R8 源码包升级。保留 Lab 身份、签名流程和之前的七项设置，增加两个实验选项。未改 Personal。此 ZIP 为可提交 Windows Actions 的源码，打包、设备证书信任、覆盖安装和实际性能均待验证。

## 选择与回退

断开串流，在 Frame pacing 末尾选一项后重连。保持原 HEVC SDR、1080p 输入、4K 输出、FSR1/RCAS、锐化 1.0 和 F / SDR RGB FP32 2x。HUD 第 5 页确认 opt 268、EASU F RGB CS、RCAS FP32。第 2 页确认实际模式及 DXGI limit 2。

| 选项 | 用途 |
| --- | --- |
| Immediate L2 Adaptive (F) | R8 对照，保留原预算与采样 |
| L2 Adaptive V2 (F) | 使用 GPU 近期与长期耗时估计，负载上升快速跟随，回落时平滑收敛 |
| L2 Adaptive V2 Feedback (F) | 在 V2 上按可匹配的 DXGI 刷新记录修正预算 |
| Immediate (latency 2, experimental) | 普通 L2，随时可断开并切回 |

不自动替换原设置。新模式沿用 R8 的 SDR、分辨率、锐化、NV12、交换链及 GPU 查询条件。条件不足时按普通 L2 处理。时钟失锁、帧过旧、队列压力大或过载时临时停止提前处理。无整帧延时、插帧或新增队列。画质算法、网络、音频和输入均沿用 R8。

## 实现与边界

- V2 复用 R8 有效 GPU 时间戳总耗时，保留原预算下限。短期估计的上升和下降权重分别为 0.48 和 0.14，长期估计权重为 0.085，按平滑误差再增加至多 0.9 ms 预算。单样本偏差超过 2.5 ms 时，接下来 24 次有效计时路径的绘制由每 8 次尝试采样一次改为每 4 次一次，持续波动可再次触发。增加的查询有成本。未改变 F 着色器或分辨率。
- Feedback 会在刷新时钟有效时读取提交 ID，即便 HUD 诊断关闭。只根据成功关联、ID 连续、同步计数与呈现刷新计数一致、时间差合理的相邻观测更新。若两次观测跨两个刷新周期，CPU 在目标前已提交且匹配反馈晚于目标约半拍至两拍半，增加 0.375 ms 预算，最多 1.5 ms。其他有效稳定样本逐步衰减。缺失匹配不会作为掉帧增加预算。反馈持续缺失超 100 ms 后在下次有效规划清除修正，退回 V2 估计。时钟重置清除反馈。
- 增加预算只影响是否提前执行离屏转换和 EASU 的判断，不主动休眠。槽位空闲时照常绘制，长期空闲时两种模式可能与 R8 很接近。DXGI 同步点不能代表面板发光时间。举例而言，固定的合成延迟本身不会触发连续增加预算。不能保证减少所有跨拍或降低 GPU P99。
- 主要改动位于 source/gpu.py 的 AdaptiveR8、PresentProbe、Backend::renderLoop 及 source/stream-interface.py 的选项与保存逻辑。可直接阅读 reference/R9-changes.diff。测试和分析器沿用原文件名，已扩展 R9 支持。标识符中的 R8 代表兼容的原有接口。
- 可选记录沿用原有 lab-r8-trace.on 本地标记和 DXGI 诊断开关，默认关闭。新模式文件分别为 lab-r9-V2.bin 和 lab-r9-Feedback.bin。使用本包的 python3 analyze-r8.py lab-r9-Feedback.bin --csv feedback.csv 可导出 feedback_guard_us 与 feedback_pairs_since_reset。前者是估计预算的修正量，后者为重置以来可更新的反馈对数。文件头为 2 表示初始化回退。日常使用无需取文件。

## 对照方法

同场景同配置，每次重连预热 30 秒，分别运行 R8 Adaptive、V2、Feedback，下一轮反向。每轮匀速快速转镜 90 秒，另做几次左右急停反转。HUD 第 2 页取开始与结束的跨拍分子和分母增量，计算差值之比，同看 unseen IDs、reset 和第 10 页匹配覆盖率。第 9 页看入队至匹配刷新 P95/P99，第 10 页看运行期跳过与提前处理，第 5 页看 GPU 分布。各页百分位是累计统计，不能直接做前后相减。以多轮跨拍减少、漏采未上升、手感和画质无明显退步为保留依据。

脚本对 Git 传输使用 HTTP/1.1、协议 v1 和单分支浅克隆，不写全局配置。登录后只需按下方步骤执行。请留存 R8 安装包。当前未在真实仓库触发构建。

## Windows Actions 构建

在 Mac 上解压后进入包含本文件的目录。脚本沿用历史名称和仓库，只请求 Lab 分支。请使用已获仓库与工作流写入权限的 GitHub 账号。

```bash
cd ~/Downloads/Chiaki-Lab-1.0-R9
bash build-personal.sh --build
```

- 若实际解压位置不同，将第一行改成实际目录。需要 git 和已登录的 gh。脚本会显示仓库可见性，核对后输入 `1.0` 才会创建分支并请求构建。未传 `--build` 仅显示用法。
- 仓库为 `khrastal-cyber/chiaki-personal`，新分支为 `video/lab-1.0-r9-adaptive-v2`。保留 R7 的上游锚点 `video/0077-latency-lab` 和提交 `7f055013788fd2ce15ed8e6c32458fe07e196642`。脚本把本包 Lab 源码覆盖到临时检出的锚点上，创建新分支。基准发生变化或同名分支已存在时停止，原分支不改动。
- [查看 Actions](https://github.com/khrastal-cyber/chiaki-personal/actions/workflows/xbox-personal-73.yml)。若分支已经创建而触发失败，在 Actions 中选上述 R9 分支重跑。确认运行名包含 `Chiaki Lab 1.0 R9 Adaptive V2`。成功后在 [Releases 草稿](https://github.com/khrastal-cyber/chiaki-personal/releases) 中找 `chiaki-lab-1.0.0.9-run-…` 对应 ZIP。保留 R7 原有 Windows x64 Debug 侧载配置。
- 包身份为 `ChiakiXbox.Lab100`，发布者为 `CN=ChiakiXboxDev`。按约定沿用 R7 的临时自签名流程，每次构建会生成新证书。相同发布者名称无法保证设备接受新签名。保留 R7 安装包与证书。若设备拒绝更新，保留现有应用和数据，记录错误码，停止安装。不要卸载旧版或改用其他应用身份。
- 资产、依赖与许可沿用包内原有说明。构建仅生成草稿，未授权发布或制作 Personal。

## 离线自检

需要 Python 3、C11 和 C++17 编译器。测试从工作流对应的代码生成器直接提取实现，不访问主机或网络。

```bash
python3 source/check-build-payloads.py
python3 test-r4.py
python3 test-r8.py
bash -n build-personal.sh
```

[R8-notes.md](R8-notes.md) 为保留的历史说明。日常使用不需要开启诊断。
