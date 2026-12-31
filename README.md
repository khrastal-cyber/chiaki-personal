# Chiaki Lab R21 · Xbox UWP Store 构建版

基于 R21 修复暗屏版，保留串流逻辑、HEVC、FSR、HUD 和原有图标。仅改构建和提交包校验。独立分支 store/r21-x64，不覆盖 Dev 分支。商店身份不同，不能假设原有配对及设置会迁移。

## 首次构建

1. 在 Partner Center 创建应用，预留名称，打开产品标识页。进入 GitHub 仓库 khrastal-cyber/chiaki-personal 的 Settings → Secrets and variables → Actions → Variables，逐项创建 Repository variables。不要添加引号、密码、令牌或证书。

| 变量 | 填入内容 |
| --- | --- |
| STORE_NAME | Package/Identity/Name，非商店 ID、PFN 或显示名 |
| STORE_PUBLISHER | Package/Identity/Publisher，包含 CN= 的完整字符串 |
| STORE_PUBLISHER_DISPLAY | Package/Properties/PublisherDisplayName |
| STORE_DISPLAY | 已预留的应用显示名称 |
| STORE_VERSION | 可选，默认 1.0.21.0。更新时递增第三段，末段为 0 |

2. Mac 安装 git、gh 和 Python 3，执行 gh auth login。终端进入解压目录执行 bash build-personal.sh --build。检查目标仓库和可见性后输入 1.0。脚本从原固定基线创建新分支，上传代码并触发 Windows 构建。私有受众不会限制公开仓库的源码和构建产物访问。默认分支须已有 xbox-personal-73.yml 且支持 workflow_dispatch。
3. 在 Actions 查看本次运行。变量填错时修正变量并在 Actions 选择 store/r21-x64 重新运行工作流。分支已存在时脚本不会覆盖。下载 R21-Store-x64，解压 GitHub 外层 ZIP，提交其中的 .appxupload 或 .msixupload。请勿提交源码 ZIP。此流程不发布 Release，也不自动提交商店。
4. 在 Partner Center 核对 Xbox 设备、应用类别及 Private audience 账号范围，保存前再次核实可见性。提供隐私政策、实际数据处理说明、配对及审核测试步骤，确认品牌图片使用权、开源许可和对应源码提供方式。保留的 hevcPlayback 属于受限能力，按实际 HEVC 播放用途说明并等待审核。不会申请 expandedResources。

## 验证范围

python3 source/check-build-payloads.py 检查嵌入工作流的代码与源文件一致。生成工程的中间版本仍是开发身份，source/store.py 在 MSBuild 前替换，最终校验读取上传包内部的 x64 应用。目标为 Release、.NET Native、StoreUpload，不使用开发证书。若 Windows 编译失败或校验不通过，不上传构建产物。
提交前需在 Windows 验证 .NET Native 编译、WACK 支持的 API 和第三方 DLL，在 Xbox 测试配对、音视频、手柄、挂起恢复、防暗屏及 4K 内存占用。未验证的编译和审核结果不作保证。

微软文档
- https://learn.microsoft.com/windows/uwp/packaging/auto-build-package-uwp-apps
- https://learn.microsoft.com/windows/apps/publish/publish-your-app/msix/app-package-requirements
