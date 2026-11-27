# macOS 端需求与技术约束

状态：已实现，版本 0.2.0。本文既是当前实现记录，也是后续改动的验收基线。

## 1. 目标

在 Mac 上提供一个**不需要终端、不需要安装 Python**的正式桌面程序：

- 双击 DMG 安装到 Applications；
- 有原生窗口和菜单栏图标；
- 关闭窗口/退出 App 后，接收请求仍能被发现并提醒；
- 接收文件保存在用户可访问的目录；
- 局域网内与其他 Mac、Windows、手机互通。

## 2. 系统与构建范围

| 项 | 要求 |
| --- | --- |
| 最低系统 | macOS 12 |
| 架构 | Apple Silicon arm64（当前产物）；Intel 需单独构建 x86_64 |
| 构建工具 | Xcode command line tools：`swiftc`、`iconutil`、`hdiutil`、`codesign` |
| 后端构建 | Python 3.9+ + PyInstaller |
| 签名 | 有 Developer ID 时自动签名；无证书时可 ad-hoc，但无法消除 Gatekeeper 公证提示 |
| 公证 | 尚未完成；需要 Apple notarytool 凭据 |

## 3. 功能需求

### 安装与启动

- 用户把 `AirShare.app` 拖入 `/Applications` 即可；不能要求用户安装 Python、Homebrew 或命令行工具。
- 首次启动自动准备并加载用户级 launchd 服务，不要求 root，不写入系统级 LaunchDaemon。
- 再次启动 App 不能产生重复的后台实例或重复端口占用。

### 主界面

- 原生 `NSWindow` + `WKWebView`；支持关闭、最小化、缩放、窗口状态恢复。
- 传输是轻量工具，不是全屏工作台：默认发送窗口 **640 × 400**（无标题栏），最小 600 × 420；新用户首次打开不得再恢复旧的大窗口尺寸（使用新的 autosave key）。
- macOS 原生窗口只显示发送区，不显示附近设备列表和最近传输列表；设备选择完全由菜单栏负责。发送区在 600–640 px 宽度下仍要可操作。
- 已通过菜单选中设备后，拖入文件即自动发起发送，不需要再次点击“发送”。
- 菜单栏常驻纸飞机状态项：直接列出**附近设备**，点击设备打开主窗口并自动选中，进入发送流程。
- 菜单栏只提供：状态、**隐身**、附近设备、手机扫码、设置、退出。日志、接收文件夹、重新安装/卸载服务在设置弹窗中。
- 不提供“打开 AirShare”入口；没有附近设备时不得打开发送窗口。
- 发送窗口无原生标题栏和红绿灯，只保留页面右上角关闭按钮；内容只显示“发送文件 给 设备名”、拖拽区和传输进度。无顶栏、设备列表、留言、发送按钮、最近传输。每个轮询周期不得重放进度卡出现动画。
- 发送窗口打开后目标设备离线时直接关闭窗口。
- 接收请求**不在菜单里确认**；收到后必须直接弹屏/激活窗口并显示确认框。
- 不提供“在浏览器中打开”入口；浏览器只用于手机访问，不作为 Mac 桌面 UI 的回退。

### 接收文件夹配置

- 默认 `~/Downloads/AirShare`；必须能在不打开 Web 设置页的情况下修改。
- 设置窗口中的「接收文件夹 → 更改…」使用原生 `NSOpenPanel` 选择目录；校验目录存在且可写。发送窗口保持 640×400；设置/手机扫码使用独立的全窗口页面，隐藏原生标题栏和红绿灯，只保留页面右上角关闭按钮；不得以蒙层叠在发送窗口上，关闭后窗口收起。从设备菜单打开发送窗口时必须清除残留设置/扫码页面。
- 设置弹窗包含后台日志、重新安装服务和卸载服务入口。
- 设置弹窗提供「隐身模式」开关；菜单栏也提供同一开关。
- 选择后写入 `UserDefaults` key `AirShare.DownloadsDirectory`；重新生成 launchd plist 的 `--downloads` 参数并重启服务。
- 已有文件不得自动移动；提示用户“旧文件留在旧位置”。
- 重命名/重启 App 后配置必须保留。
- 服务进程命令行和 Web UI 的 `download_dir_name` 必须反映新目录。

### 接收与提醒

- 新的接收请求必须由用户明确确认，不能静默落盘。
- 接收不能打开主窗口；应显示一个右下角原生浮层：
  1. 发送方、文件数/大小；
  2. 默认选中的“接收”按钮和“拒绝”按钮；
  3. 接收后显示进度条；
  4. 完成/拒绝/过期/失败后自动关闭。
- App 已退出时，launchd 后端通过 `open -b com.airshare.app` 拉起 App；App 仍不显示主窗口，只显示接收面板。
- 多个请求排队显示，不叠出多个窗口；每个 transfer id 只提醒一次。
- 不使用系统通知作为主路径，避免额外通知/权限和主窗口弹跳。

### 后台服务

- launchd label：`com.airshare.backend`。
- `RunAtLoad=true`、`KeepAlive=true`、`ThrottleInterval=5`。
- 服务以当前用户身份运行，以便访问 `~/Downloads/AirShare`。
- 服务用 `--notify-desktop` 激活 App；不得在普通 CLI/测试中触发窗口。
- App 更新时比较 backend build token 与 plist；必要时 bootout、等待卸载、同步后端、bootstrap，并轮询就绪（不能因 launchctl 竞态失败）。
- 服务进程异常退出由 launchd 拉起。

### 数据与文件

| 数据 | 路径 |
| --- | --- |
| 配置/历史/设备身份 | `~/Library/Application Support/AirShare/` |
| 后端副本 | `~/Library/Application Support/AirShare/backend/` |
| 接收文件 | 默认 `~/Downloads/AirShare/`；可在设置弹窗中更改 |
| 日志 | `~/Library/Logs/AirShare/` |

- 不再创建带日期的传输子目录；文件直接写入接收文件夹（发送文件夹时保留内部相对目录）。
- 重名自动加 ` (1)` 后缀，不覆盖已有文件；不弹出阻塞式覆盖询问。
- 路径清洗、ZIP 下载、远程访问码等由 shared 后端保证。

## 4. 技术实现

- `AirShareApp.swift`：AppKit/WKWebView/菜单栏/服务管理/通知轮询。
- `ServiceManager`：plist 生成、build token、launchctl bootout/bootstrap 重试、文件同步。
- `UNUserNotificationCenter` + `NSUserNotification` 兼容路径（当前用前者）；通知点击激活主窗口。
- 服务参数：`--no-browser --notify-desktop --home ... --downloads ...`。
- 接收提醒轮询 `GET /api/state`：2 秒间隔，先本机回环，不需要访问码。
- App 设置 `LSMinimumSystemVersion=12.0`；构建时显式 `-target arm64-apple-macos12.0`。

## 5. 非功能要求

- 无遥测、无外部 CDN、无云端中转。
- 传输为可信局域网明文 HTTP；不得宣称加密。
- 安装后无需管理员权限。
- 首次本地网络/防火墙提示必须能被用户理解。
- 服务更新要保留配置、历史和接收文件。
- 构建产物必须可重复：后端、签名、DMG 都由脚本生成。

## 6. 验收清单

- [ ] 干净 Mac 上拖入 Applications，首次打开成功，无需 Python。
- [ ] `launchctl print gui/$(id -u)/com.airshare.backend` 显示 running。
- [ ] 默认发送窗口为 640×400，关闭按钮与拖拽区不重叠，旧的大窗口尺寸不会首次恢复。
- [ ] 菜单栏直接列出附近设备；点击设备后窗口打开、该设备被选中，放入文件即可发送。
- [ ] 接收请求直接弹屏/激活窗口；菜单中没有接收/拒绝项。
- [ ] 隐身时停止广播、发送 bye，附近设备在 12 秒内移除本机；仍可发现/发送；收到的请求返回 403。
- [ ] 从设置的「更改…」选择新的接收文件夹后，plist/服务/Web UI 都更新；旧文件不移动；重启 App 后仍保留。
- [ ] 关闭窗口后从另一台设备发送，窗口自动回到前台并显示接收确认。
- [ ] 完全退出 App 后从另一台设备发送，App 被重新拉起并显示确认。
- [ ] 拒绝 macOS 通知权限后，窗口仍能回前台。
- [ ] 断开网络后服务不崩溃；恢复网络后重新发现。
- [ ] 更新 App 后 build token 同步、服务重启成功、历史保留。
- [ ] 卸载服务后 plist/后台副本移除，接收文件保留。
- [ ] `codesign --verify --deep --strict` 通过；如对外分发，notarize 后 `spctl` 通过。

## 7. 已知限制 / 后续

- 当前仅 arm64；Intel 构建需要在 x86_64 环境重新跑 PyInstaller 与签名。
- 未 notarize，Gatekeeper 可能拦截。
- 接收提醒依赖 App 位于 Applications 且包标识仍为 `com.airshare.app`。
- 传输层加密、长期设备身份、断点续传不在本阶段。
