# Chiaki Bitrate Lab 78 · Xbox V12 / V20

本包为 0.0.78.1 实验源码，基于 Xbox 0077 提交 7f055013788fd2ce15ed8e6c32458fe07e196642。包标识 ChiakiXbox.VideoLab78，与 0077 分开安装。如果装过 0.0.78.0，本包会更新该实验版。首次使用独立包请重新配对并配置 HA。构建按固定版本检出 Chiaki-ng 和子模块，仍需联网。

## 在 Mac 上启动构建

解压至“下载”目录。需要 Git、GitHub CLI 和对 khrastal-cyber/chiaki-personal 的分支、工作流写入权限。若尚未登录 GitHub CLI，请先执行 `gh auth login`。在终端执行

```bash
bash ~/Downloads/chiaki-0078-ABCD/build-0078.sh --build
```

核对仓库和可见性后，输入 0078 回车才开始。公开仓库的新分支源码也会公开。脚本在临时目录检出并校验 0077，仅创建 video/0078-abcd-lab 分支，随后请求运行 Windows 2022 构建。旧基线不匹配或已存在同名分支时会停止。仅运行脚本、不带 --build 可查看用法。

在 [Actions](https://github.com/khrastal-cyber/chiaki-personal/actions/workflows/xbox-personal-73.yml) 查看 Chiaki Bitrate Lab 78 - V12 + V20 ABCD。如果新分支已经推送但触发失败，在 Actions 手动选择新分支运行 xbox-personal-73.yml。构建成功后到 [Releases](https://github.com/khrastal-cyber/chiaki-personal/releases) 的未发布草稿查看 0.0.78.1。保留 0077，核对安装包身份后再安装。失败时查看首个失败步骤的完整日志。

## 如何做对照

在 Video 选择 Manual target / adaptive，使用 Streaming test 切换组别，每次切换后重新连接。首次默认 B、100 Mbps。Standard / adaptive 走 A，不使用手动请求。做对照时避免使用 Fixed target，保持分辨率、HDR、帧率、音频和网络不变。

手动选 200 Mbps、60 fps 时，各组参数如下，单位为 Mbps。

| 组别 | 协议 | LaunchSpec | STREAMINFOACK 带宽 |
| --- | --- | --- | --- |
| A | V12 | 100 | 不带该字段 |
| B | V12 | 100 | 200 |
| C | V20 | 100 | 不带该字段 |
| D | V20 | 100 | 200 |

A、C 仍发送 ACK。四组启动声明都取设置值和 100 的较小值。B、D 二次声明按设置值发送，保留 60 fps 上限 250、30 fps 上限 120 的限制，Xbox 界面仍为 1080p60。C、D 必须收到主机的 V20 确认，超时、版本不符或初始化失败时结束连接，可手动切回 A 或 B。V20 按立体声及触觉路径验证，未实现多声道播放。

1. 先在 100 Mbps 下验证连接与画面、声音、手柄、HA。A、B、C、D 分别走同一段高动态场景。若仅 C、D 失败，先记录协商信息，无需提高请求。
2. 通过后将手动设置统一调至 200 Mbps，复测四组。每次预热后连续跑相同的 60 秒，建议重复三次。A 对 B、C 对 D 分别判断二次声明的影响。A 对 C、B 对 D 分别判断协议路径的影响。
3. 打开 HUD 的 Detailed / Network，记录实际协议、Launch、ACK、PS5 target、Video RX 的 60 秒均值、UDP、丢帧和提交帧率。ACK sent 仅说明本地发送成功。PS5 target 是 CONNECTIONQUALITY 中主机报告的动态目标，字段缺失或超过 5 秒时分别显示 missing 或 stale。即使有目标，也要看实际视频码率和流畅度。
4. 若出现花屏、爆音、掉帧或重连，回到 A、100 Mbps 复核，必要时使用原 0077。

## 实现及验证范围

构建先在固定 Chiaki-ng 上应用 source/v20/transport.patch 及配套实现，再注入 Xbox 收包、缓冲、重排、纠错及诊断逻辑，并校验生成结果。保留原音频、D3D11VA、HDR、FSR、CAS、手柄和 HA 路径。Advanced 原有优化项保留，Video 原先四个实验提示移出并关闭。

Video RX 按 Annex-B 视频回调中含画面的字节和实际经过时间计算，排除单独的参数集、UDP 包头、独立纠错单元及后加的本地补头。统计在入队筛选之前，需同时看解码与提交结果。UDP 涵盖更多流量。关闭 HUD 后跳过包级流量计量锁和常规统计窗口更新，重开时重建窗口。会话、纠错、拥塞反馈、主机回报及必要的解码呈现状态仍在运行。DXGI 额外诊断默认关闭。

本地通过了 9 份内嵌构建脚本、7 份 V20 文件、固定上游归档可复现部分的补丁顺序、清单、91 项图标和 protobuf 消息检查。离线测试还覆盖 144 组 ACK 条件、9 组协商失败样例、视频解析、模拟音频与触觉、帧重组、本地加解密往返及反馈报文。部分接口使用模拟实现，归档未覆盖完整上游和真实丢包恢复。构建启动脚本只在临时 Git 仓库使用模拟 gh 验证。尚未执行完整 Windows UWP 构建、Xbox 安装或 PS5 联机测试。没有实测 200 Mbps 的结论。
