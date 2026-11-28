# AirShare for Windows

状态：**已实现，交叉构建完成，待真实 Windows 完整验收**（v0.2.0）。原生 C Win32 服务 + 原生 .NET Framework 4.8 WinForms 托盘（无 WebView2）。目标机使用 Windows 10/11 自带的 .NET Framework 4.8，不下载 .NET 运行时。

- 目标系统：Windows 10/11 x64（安装器强制检查 64 位和 Win10 最低版本）
- 安装：`AirShare-0.2.0-Windows-Setup.exe`（管理员权限）
- 服务：SCM 服务 `AirShare`，LocalSystem，开机自启，失败自动恢复
- 托盘：登录启动；右键托盘菜单只有状态、隐身、附近设备、设置、手机扫码、退出。附近设备动态列出并可直接“发送给…”，选中后打开 640×540 发送窗口；收到请求时右下角弹出原生接收对话框，不打开主窗口
- 数据：`C:\ProgramData\AirShare\`
- 接收：默认 `C:\Users\Public\AirShare\`，可在设置里更改；接收完成后自动打开该目录
- 日志：`C:\ProgramData\AirShare\{airshare,service}.log`

## 剪贴板发送

发送窗口内按 `Ctrl+V`：文件按原文件发送；图片保存为 PNG；纯文本为 `.txt`；富文本优先 `.rtf`，否则 `.html`。

## 架构

```text
AirShareTray.exe (原生 WinForms, 用户会话)
        │ HTTP 127.0.0.1:47824
AirShareService.exe (原生 C, Session 0, LocalSystem)
        │ CreateProcess
pythonw.exe -m airshare --service-mode --home ProgramData --downloads Public
```

- 服务不是计划任务，也不是 Electron；SCM 服务负责在开机后、用户登录前拉起后端。
- 服务在 Session 0 无法操作用户桌面；默认接收目录是所有用户可访问的 Public，设置里可更改。更改会立即通过本机 API 切换当前后台进程的接收目录，并写入 `C:\ProgramData\AirShare\receive-dir.txt` 供服务下次启动使用。
- 隐身模式：托盘菜单项“隐身”无括号；停止 UDP 广播并发送 bye；仍可主动发送，收到的请求会被拒绝。
- 发送窗口只保留“发送文件 给 设备名 → 拖拽区 → 传输进度”；没有顶栏、设备列表、留言、发送按钮和最近传输。拖入/选择文件即发送；目标设备离线时窗口自动关闭。
- 设置弹窗集中管理：设备名、隐身、随系统启动、接收文件夹（含“更改…”）、后台日志、手机加入、赞赏支持。
- 菜单保留“打开接收文件夹”和使用设备入口；没有“打开程序”或“重新连接界面”。
- 托盘不要以管理员身份运行；管理员进程会被 Windows UIPI 阻止接收 Explorer 拖拽。安装器完成页通过 Explorer 启动普通权限托盘。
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

Windows 10/11 自带 .NET Framework 4.8；安装器会检查该版本，缺失时提示手动安装。**不安装 WebView2，也不下载 .NET 运行时**，因此没有界面引擎和运行时安装进度问题。

主界面是原生 WinForms：发送窗口、设置窗口、二维码窗口和接收对话框都不经过浏览器。二维码由本机后台生成 PNG，托盘只负责显示。

## 构建

```bash
DOTNET=/path/to/dotnet ./win/scripts/build-installer.sh
# => dist/AirShare-0.2.0-Windows-Setup.exe
```

构建机需要：

- .NET SDK（编译 net48 参考程序集）
- MinGW-w64（`x86_64-w64-mingw32-gcc` / `windres`）
- NSIS（`makensis`）
- 仓库 `win/vendor/python-3.13.17-embed-amd64.zip`

## 源码

```text
service/AirShareService.c   原生 C Win32 SCM 服务包装器
service/service.rc          服务版本/icon 资源
tray/*.cs                   原生 WinForms 托盘、发送页、设置、二维码、接收轮询

tray/IncomingDialog.cs      右下角原生接收对话框（接收/拒绝、进度、自动关闭）
tray/AirShareTray.csproj    .NET Framework 4.8 WinForms 项目
installer/AirShare.nsi      NSIS 安装/卸载脚本
installer/AirShare.ico
licenses/                   Python / QR 许可证
vendor/                     Python embed
scripts/build-installer.sh
```

需求与验收：[REQUIREMENTS.md](REQUIREMENTS.md)。服务机制：[../docs/SERVICE.md](../docs/SERVICE.md)。

## 已知限制

- Windows 包由 macOS 交叉构建；尚未在真实 Windows 上执行完整安装验收。
- 极旧的 Windows 10 若没有 .NET Framework 4.8，需要先安装系统框架。
- 没有商业代码签名证书；SmartScreen 可能提示未知发布者。
- 没有 WebView2、没有 .NET 运行时下载。
- 接收提醒依赖托盘进程；完全退出托盘后不会弹提醒。
