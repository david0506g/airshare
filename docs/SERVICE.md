# 后台服务与系统集成

AirShare 现在是“一次安装，后台常驻”的程序。应用本身负责界面与服务管理，传输服务独立运行，因此关闭窗口、退出菜单栏甚至不打开界面，都不影响别人给你传文件。

这里说明它实际安装了什么、为什么这样设计、怎么验证和恢复。

## macOS

### 安装内容

| 内容 | 路径 |
| --- | --- |
| 原生 App（含内置 Python 运行时与后端） | `/Applications/AirShare.app` |
| 用户级 launchd 服务 | `~/Library/LaunchAgents/com.airshare.backend.plist` |
| 后台程序副本（从 App 自动同步） | `~/Library/Application Support/AirShare/backend/AirShareBackend` |
| 配置/历史/设备身份 | `~/Library/Application Support/AirShare/` |
| 接收的文件 | 默认 `~/Downloads/AirShare/`；可在设置弹窗中更改 |
| 后台日志 | `~/Library/Logs/AirShare/` |

`AirShare.app` 首次打开时会把自带的后台程序同步到 Application Support，然后注册并启动 `com.airshare.backend`。

- `RunAtLoad = true`：登录后自动启动。
- `KeepAlive = true`：进程退出或崩溃后由 launchd 自动拉起。
- `ThrottleInterval = 5`：避免崩溃循环刷屏。
- 服务以**当前用户**身份运行，因此能访问你的下载目录，不需要 root，也没有管理员密码弹窗。
- 服务收到新的接收请求时会用 `open -b com.airshare.app` 激活 AirShare；App 自带的轮询只在右下角显示原生接收面板并播放提示音。因此即使主窗口关闭或 App 已退出，请求仍会出现（App 必须在 Applications 中）。
- App 发送窗口默认 640×400，只显示“发送文件 给 设备名”、拖拽区和进度（不列在线设备/最近传输）；菜单栏直接列出附近设备，选择后打开窗口并自动选中该设备；拖入文件即自动发送。
- 新接收请求不打开主窗口、不使用菜单确认：右下角弹出原生接收面板，接收默认选中，可拒绝；接收后显示进度，完成后自动关闭。后端仍用 `open -b` 在 App 未运行时拉起 App，但只显示面板。
- 菜单栏只保留状态、隐身、附近设备、手机加入、设置、退出；日志和后台服务操作在设置弹窗。
- 发送窗口只有“发送文件”、拖拽区、传输进度；没有留言/发送按钮/最近传输。
- 设置窗口中的「接收文件夹 → 更改…」会更新 `AirShare.DownloadsDirectory`、launchd plist 的 `--downloads` 并重启服务；已有文件不移动。

这是用户级 launchd 服务，不是开机前运行的 root LaunchDaemon。这样设计是为了让文件进入当前用户的文件夹；它也意味着需要用户登录后才会启动。

### 验证

```bash
launchctl print gui/$(id -u)/com.airshare.backend | head -20
curl http://127.0.0.1:47824/api/public/info
```

打开 App 菜单 **服务 → 重新启动后台服务** 可手动重启。菜单栏的纸飞机图标也能重新打开主窗口。

### App 更新

新版本 App 替换到 `/Applications` 后，第一次打开时：

1. App 检查内置的后台 build token；
2. 停止旧服务；
3. 更新 Application Support 中的后台副本；
4. 重新注册并启动；
5. 打开界面。

配置、历史和文件不受影响。

### 卸载

在 App 内选择 **服务 → 卸载后台服务…**，确认后会停止服务并移除 launchd plist 和后台程序副本；配置/历史默认保留，可在 Finder 中手动删除。App 本身需要拖到废纸篓。

如果 App 已损坏无法打开，可以在终端执行：

```bash
launchctl bootout gui/$(id -u)/com.airshare.backend 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/com.airshare.backend.plist"
rm -rf "$HOME/Library/Application Support/AirShare/backend"
```

接收到的文件不会被上面的命令删除。

### 签名说明

当前构建使用 Developer ID Application 证书签名，主程序和内部 Python 运行时都带同一签名；但还没有 notarize。当前 Mac 上从本机构建/复制不会有 Gatekeeper 隔离属性；如果通过互联网发给其他 Mac，可能需要在 Finder 中右键 → 打开，或在“系统设置 → 隐私与安全性”中允许。消除这一步需要 Apple 公证凭据（notarytool 的 Apple ID / App Store Connect API key）。

## Windows

### 安装内容

Windows 安装包自带 Python 3.13 嵌入运行时，**不内置 .NET 运行时**；安装器会检查 .NET 10 Desktop Runtime，缺失时从 Microsoft 官方地址下载并静默安装。目标电脑不需要手工装 Python/.NET/命令行。

| 内容 | 路径 |
| --- | --- |
| 程序目录 | `C:\Program Files\AirShare\` |
| 原生服务包装器 | `C:\Program Files\AirShare\service\AirShareService.exe` |
| 托盘程序/WinForms + WebView2 | `C:\Program Files\AirShare\tray\AirShareTray.exe` |
| 自带 Python 运行时 | `C:\Program Files\AirShare\runtime\pythonw.exe` |
| 配置/历史/日志 | `C:\ProgramData\AirShare\` |
| 接收的文件 | `C:\Users\Public\AirShare\` |
| Windows 服务 | 服务管理器中的 `AirShare` |
| 托盘启动项 | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\AirShareTray` |
| 桌面/开始菜单 | `AirShare`、卸载入口 |
| 设置 > 应用 | `AirShare` 卸载条目 |

安装需要管理员权限，因为要注册真正的 Windows 服务、添加入站防火墙规则并写入 Program Files。

### 后台运行方式

安装器运行：

```text
AirShareService.exe --install
```

`AirShareService.exe` 是一个原生 C Win32 服务包装器，通过 SCM API 注册：

```text
服务名：AirShare
启动类型：自动
账户：LocalSystem
恢复：失败后 5 秒 / 15 秒 / 60 秒重启
```

服务启动后运行内嵌 Python：

```text
pythonw.exe -m airshare --no-browser --service-mode \
  --home C:\ProgramData\AirShare \
  --downloads C:\Users\Public\AirShare \
  --parent-pid <service pid>
```

- `--service-mode` 让本机 UI 隐藏“打开接收文件夹”等会落到 Session 0 的按钮；
- 托盘程序独立轮询待确认请求并负责本机提醒；
- 服务包装器守护 Python 子进程，异常退出后重启；
- SCM 服务本身异常退出时由 Windows 恢复策略重启；
- 服务开机即启动，不要求用户先登录；
- 服务运行在 Session 0，因此不能直接操作当前用户的桌面或私人下载目录；
- 接收文件因此放在所有用户可访问的 `C:\Users\Public\AirShare`，可从托盘的设置弹窗打开。

### 托盘界面

托盘程序 `AirShareTray.exe` 是 .NET 10 WinForms 原生程序（framework-dependent）：

- 使用 `NotifyIcon` 常驻任务栏；
- 使用 Microsoft Edge WebView2 控件承载同一套 AirShare UI；
- 关闭主窗口只是隐藏到托盘，后台服务继续；
- 托盘菜单：状态、隐身、附近设备（动态列出“发送给…”）、设置、手机加入、退出；
- 托盘轮询到新的待确认请求时，只弹出右下角原生接收对话框并播放提示音，不打开主窗口；
- 退出托盘只退出界面，不停止 Windows 服务；
- 安装器写入当前用户 Run 键，登录时自动启动托盘；可在设置弹窗的“随系统启动”里关闭。

WebView2 是 Windows 的应用界面组件，不是打开外部 Edge/Chrome 浏览器。Windows 11 和大多数 Windows 10 已自带；安装器在缺失时会运行 Microsoft 的 WebView2 引导安装程序。若公司完全离线且没有 WebView2，需要预先分发 WebView2 Runtime。

### 接收对话框

托盘程序每 1.8 秒从本机服务读取一次待确认请求：

- 有新请求时，在屏幕右下角弹出原生小对话框，不打开主窗口；
- “接收”为默认选中按钮（Enter），另有“拒绝”；
- 接收后隐藏按钮并显示进度条，完成/拒绝/失败/过期后自动关闭；
- 多个请求排队，不叠出多个窗口；WebView 的接收确认弹窗被抑制；
- 关闭主窗口只是隐藏，对话框仍然有效；
- 从托盘菜单“退出托盘”会停止本机对话框（服务仍继续接收）；下一次登录或从开始菜单打开托盘后恢复。

### 查看与重启

```powershell
Get-Service AirShare
sc.exe qc AirShare
sc.exe queryex AirShare
Get-Content C:\ProgramData\AirShare\service.log -Tail 50
Get-Content C:\ProgramData\AirShare\airshare.log -Tail 50
```

- 重启服务（管理员 PowerShell）：`Restart-Service AirShare`
- 停止服务：`Stop-Service AirShare`
- 查看接收目录：设置弹窗“打开接收文件夹”

### 更新

重新运行新版安装器即可。安装器会先停止并删除旧服务和旧托盘进程，替换 `tray/`、`service/`、`runtime/`，然后注册并启动新服务。`C:\ProgramData\AirShare` 和 `C:\Users\Public\AirShare` 不会删除。

### 卸载

设置 → 应用 → 已安装的应用 → **AirShare** → 卸载，或开始菜单卸载入口。

卸载会：

1. 关闭托盘；
2. 调用 `AirShareService.exe --uninstall` 停止并删除 SCM 服务；
3. 删除防火墙规则和当前用户托盘启动项；
4. 删除 `C:\Program Files\AirShare`；
5. 保留 `C:\ProgramData\AirShare` 和 `C:\Users\Public\AirShare`，避免误删历史与文件。

### 防火墙

安装器会添加名为 `AirShare` 的入站规则，程序为：

```text
C:\Program Files\AirShare\runtime\pythonw.exe
```

如果公司组策略删除了规则，局域网发现和接收会失败；需要重新允许该程序（专用/域网络）。

## 为什么 UI 是 Web 技术

界面是一套本地 Web UI，但两个桌面端都是原生外壳：

- macOS：Swift/AppKit 窗口 + `WKWebView`，Dock 图标、原生菜单栏、菜单栏状态项、服务控制；
- Windows：.NET WinForms 原生托盘程序 + `WebView2` 控件，任务栏托盘、原生窗口、服务控制；
- 真正的文件传输、发现、接收确认和磁盘写入都在后台服务中完成。

这样同一套界面可以同时服务桌面和手机，同时保留原生外壳、后台服务、开机启动和崩溃恢复。手机通过浏览器加入，不需要安装 App。Windows 不会打开外部 Edge/Chrome 窗口，也不使用 Electron。
