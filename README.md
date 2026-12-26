# Chiaki Lab 1.0 R8 Adaptive · 1.0.0.8

基于 Lab R7 的实验源码，面向 Xbox Series S 的 1080p SDR 串流与 4K 固定刷新输出。只追加一个可选的帧调度模式。保留原有设置，升级后仍需主动选择新项。

**交付状态**　已做源码、资源、构建脚本与离线模拟检查。本包未包含 MSIX、APPX 或证书。尚未完成 Windows UWP 编译、签名、Xbox 覆盖安装和实际显示验证。暂无法判断转镜跳帧或输入延迟会有多大变化。

## 怎样切换

1. 先断开串流。沿用原来 1080p SDR、3840×2160 输出、FSR1/RCAS、Sharp 1.0 与 `F / SDR RGB FP32 2x`。无需改动码率、网络、音频、手柄或视频重排参数。
2. 在原有 `Frame pacing` 下拉框末尾选择 **Immediate L2 Adaptive (F)**，重新连接。旧设置不会自动切换，游戏中不能热切换。
3. 要切回 R7 普通 L2，断开后选择 **Immediate (latency 2, experimental)**，再连接即可。原有 Sync 和 Paced 仍是独立选项。无需卸载、更换包身份或清空配置。
4. 如需确认路径，看原 HUD 第 5 页的 `EASU F RGB CS`、`Sharp 1.0`、`RCAS FP32`、`SDR` 和实际输入输出尺寸。仅出现 268 仍不足以确认 F 生效。第 10 页的 `Early EASU` 是提前尝试次数，`kept` 是通过槽位及新旧帧检查的次数，两个数均非跳帧改善次数。

新模式只在刷新时钟可信、GPU 预算可用且当前帧有赶不上刷新的风险时检查交换链容量。槽位已空出就直接绘制。只有槽位正忙，才可能提前提交离屏转换和 EASU，取得槽位再执行 RCAS 并提交。没有固定整帧等待、额外缓冲、忙等追拍或插帧。普通 L2 原有的容量等待仍然存在。

**效果边界**　此前一张第 10 页照片的 slot wait P99 落在 0.25 ms 桶。若大部分卡顿发生时槽位都是空的，提前绘制可能很少触发。该模式无法补回源端重复画面、丢失的码流或在系统合成阶段丢掉的帧。不给出未经实测的改善比例、延迟承诺或验收结论。

## 沿用原有 Windows Actions 构建

在 Mac 上解压后进入包含本文件的目录。脚本沿用历史名称和仓库，只请求 Lab 分支。请使用已获仓库与工作流写入权限的 GitHub 账号。

```bash
cd ~/Downloads/Chiaki-Lab-1.0-R8
bash build-personal.sh --build
```

- 若实际解压位置不同，将第一行改成实际目录。需要 git 和已登录的 gh。脚本会显示仓库可见性，核对后输入 `1.0` 才会创建分支并请求构建。未传 `--build` 仅显示用法。
- 仓库为 `khrastal-cyber/chiaki-personal`，新分支为 `video/lab-1.0-r8-adaptive`。保留 R7 的上游锚点 `video/0077-latency-lab` 和提交 `7f055013788fd2ce15ed8e6c32458fe07e196642`。脚本把本包 Lab 源码覆盖到临时检出的锚点上，创建新分支。基准发生变化或同名分支已存在时停止，原分支不改动。
- [查看 Actions](https://github.com/khrastal-cyber/chiaki-personal/actions/workflows/xbox-personal-73.yml)。若分支已经创建而触发失败，在 Actions 中选上述 R8 分支重跑。确认运行名包含 `Chiaki Lab 1.0 R8 Adaptive`。成功后在 [Releases 草稿](https://github.com/khrastal-cyber/chiaki-personal/releases) 中找 `chiaki-lab-1.0.0.8-run-…` 对应 ZIP。保留 R7 原有 Windows x64 Debug 侧载配置。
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

详见 [R8-notes.md](R8-notes.md)，包括改动位置、保护条件、可选逐帧记录、性能风险及后续对照方法。日常使用不需要开启诊断。
