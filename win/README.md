# AirShare for Windows

状态：**已实现，交叉构建完成，待真实 Windows 完整验收**（v0.2.0）。原生 C Win32 服务 + .NET 10 WinForms 托盘 + WebView2。安装包不内置 .NET；缺少 .NET 10 Desktop Runtime 时由安装器自动下载安装。

- 目标系统：Windows 10/11 x64（安装器强制检查 64 位和 Win10 最低版本）
- 安装：`AirShare-0.2.0-Windows-Setup.exe`（管理员权限）
- 服务：SCM 服务 `AirShare`，LocalSystem，开机自启，失败自动恢复
- 托盘：登录启动；右键托盘菜单只有状态、隐身、附近设备、设置、手机扫码、退出。附近设备动态列出并可直接“发送给…”，选中后打开 640×540 发送窗口；收到请求时右下角弹出原生接收对话框，不打开主窗口
- 数据：`C:\ProgramData\AirShare\`
- 接收：`C:\Users\Public\AirShare\`
- 日志：`C:\ProgramData\AirShare\{airshare,service}.log`

## 架构

```text
AirShareTray.exe (WinForms/WebView2, 用户会话)
        │ HTTP 127.0.0.1:47824
AirShareService.exe (原生 C, Session 0, LocalSystem)
        │ CreateProcess
pythonw.exe -m airshare --service-mode --home ProgramData --downloads Public
```

- 服务不是计划任务，也不是 Electron；SCM 服务负责在开机后、用户登录前拉起后端。
- 服务在 Session 0 无法操作用户桌面，所以接收文件放 Public；托盘的设置弹窗负责“打开接收文件夹/后台日志”。
- 隐身模式：托盘菜单项“隐身”无括号；停止 UDP 广播并发送 bye；仍可主动发送，收到的请求会被拒绝。
- 发送窗口只保留“发送文件 给 设备名 → 拖拽区 → 传输进度”；没有顶栏、设备列表、留言、发送按钮和最近传输。拖入/选择文件即发送；目标设备离线时窗口自动关闭。
- 设置弹窗集中管理：设备名、隐身、随系统启动、接收文件夹、后台日志、手机加入。
- 没有“打开 AirShare”或“重新连接界面”；启动只进托盘。
- 托盘独立轮询 `/api/state`：发现 pending 请求时，在右下角弹出原生小对话框；接收默认选中，可拒绝，接收后显示进度并在完成时自动关闭。主窗口不打开，WebView 中的接收确认弹窗也被抑制。
- 从托盘菜单“退出托盘”会停止本机提醒（服务仍继续接收）；建议只关闭窗口。

## 安装器

安装器会：

1. 结束并删除旧批处理版遗留的 `AirShare` 计划任务，移除旧程序目录（保留已收文件）；
2. 安装 `tray/`、`service/`、自带 Python `runtime/` 到 `C:\Program Files\AirShare`；
3. 注册 SCM 服务 `AirShare` 与失败重启策略；
4. 添加 Windows 防火墙入站规则；
5. 创建桌面/开始菜单快捷方式和卸载项；
6. 写入当前用户登录启动托盘。

WebView2 缺失时，安装器会运行 Microsoft 官方 bootstrapper 安装；Windows 11 通常已内置。

安装器每次都会运行 Microsoft 官方 WebView2 引导程序（非静默，会显示 Microsoft 自己的下载进度），并检查运行时注册；界面初始化失败会写入 `C:\ProgramData\AirShare\airshare.log`。

安装器会检查 `Microsoft.WindowsDesktop.App` 10.x：
- 已存在则直接继续；
- 缺失则从 Microsoft 官方地址下载 .NET 10 Desktop Runtime，校验签名并静默安装；
- 下载/安装失败会中止安装并给出下载地址。**离线机器需要预先安装 .NET 10 Desktop Runtime。**

因此安装包不再携带 140 MB 左右的 .NET 运行时，Windows 安装包会明显变小。

## 构建

```bash
DOTNET=/path/to/dotnet ./win/scripts/build-installer.sh
# => dist/AirShare-0.2.0-Windows-Setup.exe
```

构建机需要：

- .NET 10 SDK（`dotnet publish` 交叉发布 win-x64，framework-dependent）
- MinGW-w64（`x86_64-w64-mingw32-gcc` / `windres`）
- NSIS（`makensis`）
- 仓库 `win/vendor/python-3.13.17-embed-amd64.zip`

## 源码

```text
service/AirShareService.c   原生 C Win32 SCM 服务包装器
service/service.rc          服务版本/icon 资源
tray/*.cs                   WinForms 托盘、WebView2、接收轮询

tray/IncomingDialog.cs      右下角原生接收对话框（接收/拒绝、进度、自动关闭）
tray/AirShareTray.csproj    .NET 10 Windows Desktop 项目（框架依赖）
installer/AirShare.nsi      NSIS 安装/卸载脚本
installer/AirShare.ico
licenses/                   .NET / WebView2 许可证
vendor/                     Python embed、WebView2 bootstrapper
scripts/build-installer.sh
```

需求与验收：[REQUIREMENTS.md](REQUIREMENTS.md)。服务机制：[../docs/SERVICE.md](../docs/SERVICE.md)。

## 已知限制

- Windows 包由 macOS 交叉构建；尚未在真实 Windows 上执行完整安装验收。
- 首次安装若缺少 .NET 10 Desktop Runtime，需要联网自动下载；完全离线环境请先手动安装运行时。
- 没有商业代码签名证书；SmartScreen 可能提示未知发布者。
- WebView2 是 Windows 系统界面组件；完全离线且缺少 WebView2 的机器需要预先分发运行时。
- 接收提醒依赖托盘进程；完全退出托盘后不会弹提醒。
