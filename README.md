# Chiaki Personal 1.0 · Xbox UWP

独立安装包 ChiakiXbox.Personal100，版本 1.0.0.3。首次启动请在 General 重新配对，按需重新填写 Home Assistant 设置。原测试版可以保留。

## 在 Mac 上启动 Windows 构建

解压至下载目录，确保 Git 和 GitHub CLI 已安装，gh auth status 显示的账号有仓库写入和 Actions 权限。执行

```bash
bash ~/Downloads/Chiaki-Personal-1.0-R3/build-personal.sh --build
```

核对仓库 khrastal-cyber/chiaki-personal 和可见性。输入 1.0 会将源码推送至新分支 video/personal-1.0-r3 并请求 GitHub Actions 构建。公开仓库的源码会公开。脚本从 video/0077-latency-lab 的 7f055013788fd2ce15ed8e6c32458fe07e196642 开始，基线变化或目标分支已存在时停止。不会覆盖旧分支。

[查看构建](https://github.com/khrastal-cyber/chiaki-personal/actions/workflows/xbox-personal-73.yml) 。分支已创建但触发失败时，在 Run workflow 选择 video/personal-1.0-r3。成功后从 [Releases 草稿](https://github.com/khrastal-cyber/chiaki-personal/releases) 下载并按原 Xbox 开发者模式流程部署。构建依赖工作流下载的上游代码和 Windows 工具链。

## 界面与实机验收

首页及设置共用 personal-scene.png。冰川白背景在 3840 × 2160 画布合成，机身和手柄来自 3840 × 3840 产品图。UWP 请求按 3840 像素宽解码。最终显示清晰度受 Xbox 应用渲染尺寸及输出设置影响。背景与串流分辨率独立。

1. 确认旧版仍在。首页检查边缘、文字和焦点，进入设置逐页试用方向键、A 和 B。切换音频模式时检查相关行同步隐藏。返回并重启检查保存。
2. 配对后用 Local Connect 连接。测试 V12 和 V20 二次带宽声明，目标可选 100、150、200、250 Mbps。目标为请求值，PS5 实际输出随场景变化。
3. 在同一游戏场景检查 HUD 开关、声音、手柄、HDR、FSR、CAS、恢复串流及断开。确认休眠操作可取消。HUD 沿用 0078 的采样策略。关闭浮层后仍有后台计时。
4. 本地可运行 python3 source/check-build-payloads.py。离线校验不包含 Windows 编译、Xbox 显示及实际性能测试。

## 1.0 串流菜单

LB + LT + RB + RT 呼出右侧菜单，上下移动，A 选择，B 返回。详细 HUD 模式下，选中 Performance HUD 后可左右翻页。断开与休眠均需再次确认，默认选中 Cancel。
