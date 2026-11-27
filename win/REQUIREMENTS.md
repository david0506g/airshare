# Windows 端需求与技术约束

状态：已实现，交叉构建完成；需在真实 Windows 10/11 上完成验收。

## 1. 目标

给普通 Windows 用户一个正式的 `.exe` 安装器：

- 双击安装，不需要命令行、批处理、Python、Chrome/Edge 窗口或 Electron；
- 后台服务开机自启，关闭界面后仍能接收；
- 托盘常驻，有请求时主动提醒并打开确认界面；
- 接收/发送与 Mac、手机互通。

## 2. 系统范围

| 项 | 要求 |
| --- | --- |
| 系统 | Windows 10/11 x64 |
| 安装权限 | 管理员（注册 SCM 服务、防火墙、Program Files） |
| 目标依赖 | 无 Python、无 .NET、无命令行；WebView2 由安装器补齐 |
| 构建机 | macOS/Linux 交叉构建：.NET 10 SDK、MinGW-w64、NSIS |
| 安装位置 | `C:\Program Files\AirShare` |
| 代码签名 | 暂未配置 Windows 证书；SmartScreen 风险需在发布前解决 |

## 3. 功能需求

### 安装 / 升级 / 卸载

- 安装器必须是标准 NSIS `.exe`，不是压缩包 + `.cmd`。
- 必须请求管理员权限；安装服务失败时中止并提示。
- 升级时停止旧托盘/服务，替换 `tray/`、`service/`、`runtime/`，保留数据/接收文件。
- 必须识别并清理旧批处理版：`schtasks /End /Delete /TN AirShare`，删除旧 `%LOCALAPPDATA%\AirShare\app`，避免两个后端抢 47824。
- 卸载必须停止并删除服务、防火墙规则、托盘启动项、快捷方式、程序目录；默认保留 ProgramData 和 Public 接收目录。
- 安装/卸载入口出现在“设置 → 应用”。

### 后台服务

- 使用真正的 Windows SCM 服务，名称 `AirShare`，运行账户 `LocalSystem`，启动类型自动。
- 服务异常退出时由 SCM recovery 重启：5s/15s/60s。
- 服务启动/守护 `pythonw.exe -m airshare --no-browser --service-mode --home ... --downloads ... --parent-pid <service pid>`。
- Python 子进程异常退出后由服务包装器重启，带退避。
- 服务运行在 Session 0，不得依赖用户桌面；接收目录固定 Public。
- 添加防火墙入站规则，允许 `runtime\pythonw.exe` 的所有协议。

### 托盘与 UI

- `AirShareTray.exe` 为 .NET 10 WinForms 原生程序（framework-dependent），使用 `NotifyIcon`；主窗口嵌入 WebView2。
- 主窗口默认 ClientSize 640×540，`win-shell` 隐藏顶栏、附近设备列表、留言、发送按钮和最近传输，只保留“发送文件 给 设备名 → 拖拽区 → 进度”；进度卡不得每次轮询重放出现动画。
- 目标设备离线时关闭发送窗口；没有设备不打开窗口。
- 安装器不内置 .NET 运行时，而是检查 `Microsoft.WindowsDesktop.App` 10.x，缺失时下载官方 Desktop Runtime 并静默安装。
- 关闭主窗口只隐藏到托盘；托盘双击/菜单可重新打开。
- 托盘菜单：状态、隐身、附近设备（动态列出在线设备，点击“发送给…”直接打开窗口并选中）、设置、手机扫码、退出。
- 设置弹窗：设备名、隐身、随系统启动、接收文件夹、后台日志、手机加入。
- 没有“打开 AirShare”“打开接收文件夹/日志”“重新连接界面”等菜单项；启动只进托盘。
- WebView2 只加载 `127.0.0.1` 本地 UI，不打开外部浏览器。
- “退出托盘”停止本机提醒，但不停止服务；文档必须明确。

### 接收对话框

- 托盘程序独立于 WebView 轮询 `GET /api/state`（约 1.8 秒）。
- 对新的 `incoming` 且 `status=pending` 的请求，在右下角显示原生小对话框（不是主窗口）：
  - 发送方、文件数/大小、留言；
  - “接收”为默认按钮（AcceptButton，Enter），另有“拒绝”；
  - 接收后隐藏按钮，显示进度条；
  - 完成/拒绝/过期/失败后自动关闭；
  - 多个请求排队，不叠出多个窗口；同一 transfer id 只提醒一次。
- WebView 的接收确认弹窗在 Windows 原生外壳中必须关闭（`native-receive` 类），避免重复。
- 关闭主窗口不影响接收；托盘未运行时不弹对话框。
- 隐身模式停止发现广播并发送 bye；仍可主动发送，收到的请求被服务拒绝。
- 接收对话框不得自动接收文件；必须用户明确点“接收”。

## 4. 数据与权限

| 数据 | 路径 |
| --- | --- |
| 程序 | `C:\Program Files\AirShare\` |
| 服务包装器 | `...\service\AirShareService.exe` |
| 托盘 | `...\tray\AirShareTray.exe` |
| Python | `...\runtime\pythonw.exe` |
| 配置/历史/日志 | `C:\ProgramData\AirShare\` |
| 接收文件 | `C:\Users\Public\AirShare\` |

- 安装器为 ProgramData/Public 的 `AirShare` 目录授予 Users Modify（icacls SID `S-1-5-32-545`）。
- 服务以 LocalSystem 写目录；托盘以当前用户读取/打开目录。
- 不覆盖已有文件；路径清洗由 shared 后端负责。

## 5. 技术实现

### 服务（原生 C）

- `StartServiceCtrlDispatcherW` + `RegisterServiceCtrlHandlerExW`。
- `CreateProcessW` 启动 Python；`CREATE_NO_WINDOW`；父进程退出由 Python 的 `--parent-pid` 监听兜底。
- `AirShareService.exe --install` 通过 SCM API 创建服务、描述、recovery、启动；`--uninstall` 停止/删除。
- 日志写 `C:\ProgramData\AirShare\service.log`；Python 写 `airshare.log`。
- 静态 MinGW runtime，无目标机编译器依赖。

### 托盘（.NET 10 WinForms，框架依赖）

- `WebView2` NuGet；自包含 win-x64 发布。
- `NotifyIcon`、`ContextMenuStrip`、`ShowInTaskbar`、`FormClosing` 隐藏。
- `EnsureInitialAutoStart`：若没有设置文件且 Run 键不存在，写入当前用户 Run。
- 接收提醒轮询使用独立 `System.Windows.Forms.Timer` + `HashSet<string>` 去重。
- WebView2 数据目录：`%LOCALAPPDATA%\AirShare\WebView2`。
- 失败时给出日志/安装器提示，不崩溃。

### 安装器（NSIS）

- `RequestExecutionLevel admin`，Unicode，MUI 中文界面。
- `AirShareService.exe --install` 注册服务；`--uninstall` 移除。
- 清理旧计划任务和旧应用目录。
- 防火墙 `netsh advfirewall`；Data ACL `icacls`。
- WebView2 runtime 检测 + 官方 bootstrapper。
- 写入卸载注册表项、快捷方式、Run 键。

## 6. 非功能与安全

- 仅可信局域网；无 TLS，不得宣传加密。
- 本机 127.0.0.1 UI 直接信任；远程手机仍需要 6 位访问码。
- 不自动接收；一次性 token；路径穿越防护。
- 服务账户 LocalSystem 是权衡：换取真正开机后台服务，代价是文件在 Public。
- 安装包未签名；发布前应配置 Authenticode/EV 证书，避免 SmartScreen。
- .NET 10 Desktop Runtime 不随安装包分发；首次安装缺失时需要联网下载，离线环境需预装。
- WebView2 是系统组件，不是外部浏览器；完全离线场景需要预装运行时。

## 7. 验收清单

- [ ] 干净 Windows 10 和 11 各安装一次；服务出现在 `services.msc` 且自动启动。
- [ ] 无 Python/.NET 预装的机器安装后可运行。
- [ ] 关闭窗口后，从 Mac 发送：托盘响铃、弹提醒、窗口回前台并显示确认框。
- [ ] 托盘启动隐藏（登录自启）时同样提醒。
- [ ] 接收确认前不落最终文件；接收后能从托盘打开 Public 目录。
- [ ] 卸载后服务、防火墙规则、Run 键、程序目录移除；Public/ProgramData 保留。
- [ ] 旧批处理版升级：旧计划任务结束/删除，端口不冲突。
- [ ] 服务进程被 kill 后由 SCM 恢复；Python 子进程被 kill 后由服务重启。
- [ ] `Get-Service AirShare`、`sc qc AirShare`、日志正常。
- [ ] 发布前完成 Windows 代码签名和真实 Windows 验收。

## 8. 已知风险 / 后续

- 未在真实 Windows 上执行本轮提醒逻辑验收。
- WebView2 bootstrapper 需要网络；离线安装包需内置 Fixed Version Runtime。
- .NET 10 Desktop Runtime 同样需要网络下载；离线环境需预先安装。
- 标准用户由 IT 代装时的 Run 键归属需要专门处理（all-users Startup shortcut 或 per-user registration）。
- 旧版历史不迁移，只保留旧接收文件。
