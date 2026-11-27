# Linux 端需求与技术约束

状态：planned。没有源文件，以下为进入实现前的需求基线。

## 1. 目标

为普通 Linux 桌面用户提供正式安装包，而不是源码脚本：

- 图形安装/包管理器安装；
- 从应用菜单启动，有原生窗口和托盘；
- 关闭窗口后继续接收；
- 登录自启、崩溃自动重启；
- 与 macOS/Windows/手机互通；
- 不要求用户手工创建 systemd unit、改防火墙或装 Python。

## 2. 支持范围

| 项 | 初始目标 |
| --- | --- |
| 发行版 | Ubuntu 24.04 LTS、Debian 12、Fedora 40+ |
| 架构 | x86_64、arm64 |
| 桌面 | GNOME 46+/KDE Plasma 6（X11 与 Wayland） |
| 显示 | Wayland 优先，X11 兼容 |
| 服务 | `systemd --user`（不是 root system unit） |
| 打包 | `.deb`、`.rpm`；AppImage 作为便携补充；Flatpak 待评估 |

## 3. 功能需求

### 安装与启动

- 从 deb/rpm 安装后出现在应用菜单，不需要终端。
- 首次启动准备用户级服务并启动。
- 托盘常驻；关闭窗口只隐藏。
- 登录后托盘和服务自动启动。
- 卸载通过包管理器或应用内“卸载服务”，删除 unit/autostart，保留用户文件。

### UI

- 原生窗口（GTK4 + WebKitGTK 或经验证的等价方案）嵌入 shared Web UI。
- 不从外部浏览器打开主界面；手机访问才用浏览器。
- 接收文件夹、日志、服务重启在托盘/应用菜单可达。
- 支持 HiDPI、Wayland 缩放、深色/浅色系统主题下的可读性。

### 后台与提醒

- 用户级 systemd unit，例如 `~/.config/systemd/user/airshare.service`：
  - `ExecStart` 指向安装的后端；
  - `Restart=on-failure`，`RestartSec=2`；
  - `WantedBy=graphical-session.target`；
  - 登录自启。
- 后端与 `shared/` 共用协议/API；默认端口 47824、发现 47823。
- 新接收请求时：
  - libnotify 系统通知（授权/可用时）；
  - 托盘气泡/声音；
  - 把窗口带到前台并显示确认框；
  - 只提醒一次，不自动接收。
- 如果 UI 未运行，是否由 systemd 服务拉起 UI 需要单独设计；不能假设 D-Bus/图形会话始终可用。

### 文件

| 数据 | 路径 |
| --- | --- |
| 配置 | `${XDG_CONFIG_HOME:-~/.config}/AirShare/` |
| 数据/历史 | `${XDG_DATA_HOME:-~/.local/share}/AirShare/` |
| 接收 | `~/Downloads/AirShare/` |
| 日志 | `${XDG_STATE_HOME:-~/.local/state}/AirShare/` |

- 接收确认、路径清洗、不覆盖已有文件由 shared 后端负责。
- 文件管理器打开使用 xdg-open；Flatpak 下必须走 portal。

## 4. 技术方案

推荐：

- 后端：PyInstaller 单体或系统 Python wheel？正式包应内置 Python，避免用户装依赖。
- 外壳：GTK4 + WebKitGTK，Python 或 C 绑定均可；负责窗口、托盘、通知、服务管理。
- 服务：systemd user service 启动内置后端；UI 与服务解耦。
- 通知：libnotify + `notify-send` 兼容路径，避免依赖某个桌面环境私有 API。
- 托盘：StatusNotifierItem/AppIndicator；GNOME 需要扩展时提供降级（窗口常驻/通知）。
- 防火墙：ufw/firewalld 文档 + 安装提示；不能静默改 root 防火墙除非用户授权。

打包：

- `.deb`/`.rpm` 声明 WebKitGTK/GTK/AppIndicator/libnotify 依赖；安装后自动启用用户服务。
- AppImage 需自带 WebKitGTK/字体等，体积较大，作为补充。
- Flatpak 需要 network、home 文件访问和 portal；背景服务与自启在沙箱中受限，需单独验证后再承诺。

## 5. 非功能与安全

- 无云、无遥测；可信局域网明文 HTTP；不得宣传加密。
- 远程手机仍需 6 位访问码；本机回环直接信任。
- 不以 root 运行 UI/服务；不使用 setuid。
- 用户级服务仅在图形会话登录后运行，不能声称“开机前”接收。
- 日志轮转、崩溃恢复、升级保留数据。
- 不能在未告知用户的情况下修改防火墙。

## 6. 验收清单

- [ ] Ubuntu 24.04 GNOME Wayland：安装、启动、托盘、登录自启。
- [ ] Fedora KDE Wayland：同上。
- [ ] 关闭窗口后从 Mac/Windows 发送，系统通知和确认窗口出现。
- [ ] 未打开 UI 时，通知/托盘提醒不丢；不自动接收。
- [ ] systemd user service `Restart=on-failure` 能拉起崩溃的后端。
- [ ] 卸载删除 unit/autostart，保留接收文件。
- [ ] X11 兼容；HiDPI 正常。
- [ ] 防火墙被阻断时 UI 给出可操作提示。
- [ ] .deb/.rpm 安装到干净桌面，无需手动装 Python。

## 7. 待决策

1. GTK4 + WebKitGTK 的具体绑定与最低 WebKitGTK 版本。
2. deb/rpm 是否同时支持，首版是否只做一个。
3. Flatpak 的后台服务/自启是否可行，是否需要 portal 专用方案。
4. GNOME 无托盘扩展时的降级 UX。
5. 是否发布 arm64 包及构建流水线。
