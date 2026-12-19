# AirShare for Linux（计划中）

状态：**下一阶段桌面目标**。本目录目前包含需求和技术方案；实现将与 macOS/Windows 共用 `shared/` 后端。

目标不是“让用户开终端跑 Python”，而是提供与 macOS/Windows 对等的桌面安装包：原生窗口、托盘常驻、登录自启、系统通知、后台接收。

首选技术路线：

- 复用 `shared/` 的 Python 后端与 Web UI；
- GTK4 + WebKitGTK 原生窗口承载 UI；
- 状态栏使用 StatusNotifierItem/AppIndicator；
- 用户级 `systemd --user` 服务负责自启/崩溃重启；
- 通知走 libnotify/XDG Desktop Notifications；
- 打包优先 `.deb`/`.rpm`，再评估 AppImage/Flatpak。

详见 [REQUIREMENTS.md](REQUIREMENTS.md)。
