# 纸飞机 (AirShare)

> 把文件，轻轻送过去。

AirShare 是一个**不经过云端**的局域网文件传递项目。桌面端安装一次后作为后台服务常驻，手机/平板通过浏览器“手机互传”加入；文件只在本地网络流动。

这是 AirShare 的 monorepo，按目标平台拆分项目目录。当前 **macOS、Windows** 已发布，**Linux 桌面端**和 **Android TV 遥控端**已提供 MVP。**iOS 和 Android 不提供独立客户端或安装包**，统一通过浏览器“手机互传”加入。

![AirShare macOS 原生 App](docs/macos-app.png)

## 平台状态

| 平台 | 目录 | 状态 | 说明 |
| --- | --- | --- | --- |
| macOS | [`mac/`](mac/README.md) | ✅ 已实现 | Swift/AppKit + WKWebView；用户级 launchd 服务；菜单栏；接收提醒 |
| Windows | [`win/`](win/README.md) | ✅ 已实现（交叉构建，待真实 Windows 验收） | 原生 C SCM 服务 + 原生 .NET Framework 4.8 WinForms 托盘；NSIS 安装器 |
| Linux | [`linux/`](linux/README.md) | 🚧 MVP，待真机验证 | GTK3 + WebKitGTK 4.1；系统 Python + systemd user service；已生成 .deb |
| 手机（iOS / Android） | — | ✅ 无需安装 | 浏览器扫码后通过“手机互传”使用；不提供独立 App/二进制 |
| Android TV | [`tv/`](tv/README.md) | 🚧 MVP，待真机验证 | 轻量 TV 代理；电脑端控制截屏、录屏、安装 APK；无 ADB 依赖 |

## 已实现能力

- **自动发现**：UDP 组播 + 子网广播，同一 Wi-Fi、热点、蓝牙 PAN 均可；支持手动添加地址。
- **接收确认**：接收方必须明确点“接收文件”；拒绝、过期、取消都有状态。
- **原生接收对话框**：Mac/Windows 在角落弹出接收/拒绝、进度条，完成后自动关闭，不打开主窗口。
- **目录结构**：文件夹按相对路径落盘，不覆盖已有文件；隐藏文件重命名。
- **接收提醒**：窗口隐藏时也会带回窗口并弹出确认；macOS 还发系统通知，Windows 托盘响铃/弹提醒。
- **菜单栏直达设备**：macOS 发送窗口默认 640×400、只显示发送区和进度；菜单栏直接列出附近设备，选中后打开窗口并自动选中该设备。
- **拖入即发送**：已通过菜单选好设备后，把文件拖进窗口就直接发起发送，不再需要点“发送”。
- **后台常驻**：macOS 用户级 launchd；Windows 真正 SCM 服务（LocalSystem，开机启动、失败恢复）。
- **少依赖安装**：macOS App 内置 Python；Windows 安装器内置 Python，托盘使用 Windows 10/11 自带的 .NET Framework 4.8，**不使用 WebView2**，无需下载 .NET 运行时。
- **隐身模式**：开启后停止局域网广播并让附近设备移除自己，别人看不到你、不能向你发请求；你仍能看到设备并主动发送。设置会持久化。
- **接收位置可配置**：macOS 在设置窗口中更改接收文件夹，配置持久化并重启服务；Windows 服务当前固定使用 Public 目录。接收文件直接落盘，不再套日期子目录；重名自动加 `(1)`，不覆盖。
- **手机加入**：桌面端生成二维码/访问码，iOS/Android 用浏览器扫码即可收发，无独立 App/安装包；本地 UI 无外部资源。
- **Android TV 控制（MVP）**：电视端轻量代理，电脑端发现后打开控制页，可截屏、录屏、发送 APK；不需要 ADB。
- **Linux 桌面（MVP）**：提供 GTK + WebKitGTK 窗口和 `.deb`；复用同一后端和 Web UI，后台服务由 systemd 用户单元管理。

## 仓库结构

```text
mac/                 macOS 原生 App、launchd 服务管理、构建脚本
win/                 Windows 原生服务、原生 WinForms 托盘、NSIS 安装器
linux/               Linux 需求与未来实现目录
tv/                  Android TV 轻量代理与电脑端遥控设计
shared/              Python 核心、HTTP/发现协议、Web UI、测试
docs/                设计、服务、蓝牙说明与截图
licenses/            Python / PyInstaller / QR 等许可证
dist/                本地构建产物（.gitignore，不提交）
```

`shared/` 不是独立的“桌面端”；它提供协议、发现、传输状态机、HTTP API 和响应式 Web UI。macOS/Windows 分别提供原生外壳与系统服务；Linux 将复用这套后端；Android TV 作为被电脑控制的独立代理。

## 快速开发

```bash
cd shared
python3 -m airshare                 # 前台运行，打开浏览器
python3 -m airshare --no-browser    # 仅服务
python3 -m unittest discover -s tests -v
```

## 下载

安装包统一发布在本仓库的 Releases：[GitHub Releases](https://github.com/david0506g/airshare/releases) · [Gitee Releases](https://gitee.com/david0506/airshare/releases)。

| 平台 | 版本 | 安装包 |
|---|---|---|
| **Windows** | 0.2.2 | [GitHub Windows 安装版](https://github.com/david0506g/airshare/releases/tag/windows-v0.2.2) · [Gitee Windows 安装版](https://gitee.com/david0506/airshare/releases/tag/windows-v0.2.2) |
| **macOS** | 0.2.2 | [GitHub DMG](https://github.com/david0506g/airshare/releases/tag/macos-v0.2.2) · [Gitee DMG](https://gitee.com/david0506/airshare/releases/tag/macos-v0.2.2) |

源码采用 MIT License 公开；安装包不进入源码 git 历史。

## 构建

### macOS

```bash
/usr/bin/python3 -m venv .venv-build
.venv-build/bin/pip install pyinstaller
PYTHON="$PWD/.venv-build/bin/python3" ./mac/scripts/build-app.sh --rebuild-backend
# => dist/纸飞机.app, dist/纸飞机-0.2.2.dmg
```

要求 macOS 12+ Apple Silicon、Xcode command line tools。构建脚本检测到 `Developer ID Application` 证书时会签名；当前产物已完成 Developer ID 签名、Apple 公证并 staple。详见 [`mac/REQUIREMENTS.md`](mac/REQUIREMENTS.md)。

### Windows

```bash
DOTNET=/path/to/dotnet ./win/scripts/build-installer.sh
# => dist/AirShare-0.2.2-Windows-Setup.exe
```

构建机需要 .NET SDK（用于编译 net48 参考程序集）、MinGW-w64、NSIS；目标机器需要 Windows 10/11 自带的 .NET Framework 4.8，不需要 Python、WebView2 或额外 .NET 运行时。安装器需要管理员权限注册服务。详见 [`win/REQUIREMENTS.md`](win/REQUIREMENTS.md)。

> 仓库不提交 `dist/` 中的二进制安装包。构建产物、SHA256 和 Release 附件在本地生成；发布时上传到 Gitee Releases。

仓库地址：[gitee.com/david0506/airshare](https://gitee.com/david0506/airshare)。

## 文档

- [后台服务与系统集成](docs/SERVICE.md)
- [架构与协议设计](docs/DESIGN.md)
- [蓝牙、热点与 Wi-Fi](docs/BLUETOOTH.md)
- [第三方许可证](THIRD_PARTY_NOTICES.md)

## 安全边界

AirShare 面向**可信局域网**：无云盘中转、无账号、无遥测；当前**没有传输层加密**，文件与 UI 都是明文 HTTP。请只在家庭、个人热点或可信办公网络使用，不要把 47824 端口暴露到公网。

## 限制

- 当前没有断点续传；单次最多 500 个文件；仅 IPv4。
- 手机（iOS/Android）是运行中桌面服务的客户端，只通过“手机互传”使用；不做手机到手机直连。
- Windows 包是在 macOS 上交叉构建的，尚未在真实 Windows 上做完整验收；首次部署请先测试服务、防火墙、原生托盘和接收对话框。
- macOS 已用 Developer ID 签名、公证并 staple；Windows 没有商业代码签名证书，SmartScreen 可能提示“未知发布者”。

## 许可

MIT License。第三方组件许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

AirShare 与 Apple AirDrop、Google Quick Share、Microsoft Nearby Sharing 无关联。
