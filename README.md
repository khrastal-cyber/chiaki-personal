# Chiaki Pace P1 · Xbox UWP

基于 Chiaki Lab 1.0 R21 暗屏修复版制作，包版本 1.0.0.1。菜单保留 R21 的四个选项，另外提供 Immediate L2+ 和 Early EASU+ / Late Slot。两项都不会启动历史 Sync 或 Adaptive 调度。

## 并排安装

| 项目 | Chiaki Lab R21 | Chiaki Pace P1 |
| --- | --- | --- |
| Xbox 应用名 | Chiaki Lab | Chiaki Pace |
| 包标识 | ChiakiXbox.Lab100 | ChiakiXbox.PaceAB1 |
| PhoneProductId | 256f1b4e-fb99-45b6-96de-7e43ba57574a | 6e05f762-51c7-41e4-a0b8-7ae66a02c9a9 |
| 包版本 | 1.0.0.21 | 1.0.0.1 |

两款应用使用独立的本地设置。第一次启动 Chiaki Pace 时需要重新配对 PS5。保留原来的 Chiaki Lab，安装时选择新生成的主包。图标沿用 R21，可通过应用名和主页左上角的 Pace 字样区分。两个新选项都在同一个测试应用内。

## 从 Mac 发起构建

解压后，进入包含 build-personal.sh 的目录。沿用原来的 GitHub CLI、Git 和 Windows Actions 构建方式，目标仓库为 `khrastal-cyber/chiaki-personal`，需要在本机登录有该仓库权限的 GitHub 账号。

```bash
bash build-personal.sh --build
```

确认脚本输出的仓库及可见性，按提示输入 `1.0`。脚本只创建新分支 `video/pace-1.0-p1-l2-early`，不更新原来的 Lab、Edge 和 Personal 分支。若目标分支已存在，脚本会停止。若需重跑，在 Actions 中选择同一新分支运行 `xbox-personal-73.yml`。构建时需要联网获取已指定的 Chiaki-ng 版本、UWP 依赖和工具。

通过 Windows 编译及包校验后，到仓库的 [Releases](https://github.com/khrastal-cyber/chiaki-personal/releases) 查找 `chiaki-pace-1.0.0.1-run-…` 草稿，下载其中的安装包压缩文件。按以往的 Xbox 开发者模式流程安装主包，需要时添加 Dependencies/x64 下的依赖。源码 ZIP 本身不能直接安装。运行构建会把源码推送至上述仓库，公开仓库中的代码也会公开。

## 建议先测两组

进入设置的 Frame pacing，断开串流后切换模式并重连。首次默认选择 Immediate L2+，沿用 HDMI 输出分辨率，预设 V12、HEVC SDR、Zero Copy、F 组、FSR 1.0、锐化 1.0。D3D11 对象复用默认勾选，L2、L2+ 和 Early+ 强制复用。码率、Video Fast Path 和 Network Fast Path 请在各轮保持一致。第 5 页看到 F RGB CS 以及 3840×2160 的 RT 与 SC，可确认使用了目标 4K 渲染路径。

| 对照 | 主要观察 | 实现 |
| --- | --- | --- |
| Immediate L2 → Immediate L2+ | 连续转镜头时的顿挫和急停手感 | 请求 DXGI 上限 2。正常拿到槽位但更新帧抢先到达时，取消旧帧后的冷却从 30 次调度缩短到 3 次，异常仍按 30 次处理。在途帧达到 2 时，额外非阻塞复查已完成的 GPU 任务。 |
| Early EASU / late slot (RCAS) → Early EASU+ / Late Slot | 轻推摇杆、快速反向、急停后的画面响应 | 请求 DXGI 上限 1。开始绘制前如有更新的解码帧，尝试无等待换帧。超分已启动后保留当前成果，正常等槽期间到来的新帧留给下一次绘制。 |

两个新模式均尝试提高渲染线程优先级。在分段超分的最后一步，若零超时查询已取得显示槽位，就直接做 RCAS，省去显式 Flush 和解锁再加锁。若槽位忙，仍执行原有的 Flush，释放设备锁后等待。没有增加缓冲数量、预测刷新或主动延时。保留 R21 的非阻塞 Present、解码和着色器。

## 怎么读数据

日常先关闭 HUD 体感比较。采样时对照两组都开启相同诊断，固定同一游戏、场景和画质。建议先预热 30 秒，再进行至少 60 秒相同的转镜头和急停动作。基础模式和加号模式交替各测两轮。进入串流菜单后切换到 Detailed HUD 并翻页。

| 页码 | 重点 |
| --- | --- |
| 2 · Presentation | 开启 DXGI presentation diagnostics 后看 Adjacent cadence 的 >1 次数与分母。提交成功不代表每帧都显示。 |
| 4 · Pipeline timing | Late slot 记录阶段耗时和中止次数。 |
| 5 · HDR / FSR | 比较 F RGB CS、GPU P95/P99，确认输出分辨率相同。 |
| 9 · Video Lab | 开启 DXGI 诊断后对比 to matched refresh 的 P95/P99。结合第 10 页的 Matched coverage 判断采样是否充足。此数据从客户端入队开始，无法代替手柄到屏幕的端到端测量。 |
| 10 · Frame Pacing | 顶部显示实际模式、状态和 DXGI limit。Early EASU / kept 对独立 Early 模式也有统计。kept 仅表示通过分段处理，不能当作已显示帧数。 |

- Split no flush / flush 为分段处理时直接取得槽位和仍需提交离屏任务的次数。priority 显示系统是否接受了优先级请求。
- L2+ 的 Flight recheck / reopened / blocked 分别表示复查次数、降回 2 帧以内且满足提前处理条件的次数、仍无法提前处理的次数。short cooldowns / steps 分别为短冷却触发次数和所有冷却消耗的调度次数。若 Early EASU 为 0，先看 F 组、零拷贝、锐化和 DXGI 上限，槽位一直可用也会导致提前处理次数为 0。
- Early+ 的 Newer frame taken before draw 只统计取帧后、开始绘制前被更新帧替换的次数。没有这个时间窗口内的新帧时，数值为 0 属正常情况。
- 出现 slot fallback、slot errors 或大量 busy 时，请连同第 2 页一起记录。旧版的 GPU P95 和第 4 页数据都不等同于操作延迟。

## 离线验证与源码位置

在安装了 Python 3、C 和 C++17 编译器的 Mac 上，可运行 `bash build-personal.sh --check`。该命令仅检查构建载荷、渲染循环模拟、收流队列、应用清单和资源，不上传、不连接 PS5。Windows UWP 的实际编译、签名和 Xbox 上的性能需要另行验证。

- `source/gpu.py` 开头为构建时输出的 C++，搜索 L2Plus、EarlyPlus、retireCompleted 和 paceStats 即可定位新增代码。
- `source/stream-interface.py` 开头为实际 C# 界面，搜索 NativePace、PaceName 和 PacingPage4 可定位选项及 HUD。
- 工作流内嵌载荷已与 source 目录同步。校验程序要求二者一致。旧版的 R8 笔记和相关测试仅供历史回归参考，当前可用选项以本文件为准。

