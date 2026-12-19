# AirShare for Linux

状态：**MVP 源码和 `.deb` 已生成，待 Ubuntu/Debian 图形桌面真机验证**。

首版目标：Ubuntu 24.04 / Debian 12，先提供 `.deb`（架构无关的 Python 源包）。

## 已实现

- GTK3 + WebKitGTK 4.1 原生窗口，内嵌与 macOS/Windows 共用的 AirShare Web UI；
- 复用 `shared/` Python 后端和协议，不单独实现传输；
- 从桌面菜单启动，窗口关闭后后台服务继续运行；
- 安装 `.deb` 后，首次打开应用会启用用户级 systemd 服务 `airshare.service`；
- 登录后后台服务随 `default.target` 自动启动；
- 完整的手机互传/二维码/手机列表由 Web UI 提供；
- 发现并打开 Android TV 控制页（与其他桌面平台共用浏览器控制页）。

## 使用

```bash
sudo apt install ./airshare_<version>_all.deb
airshare
```

依赖会由包管理器安装：

```text
python3, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1
```

首次启动会运行：

```bash
systemctl --user enable --now airshare.service
```

如果当前会话没有 systemd user bus，桌面壳会退化为启动一个后台子进程。

## 构建

在仓库根目录执行：

```bash
./linux/build-deb.sh
# 输出 linux/dist/airshare_<version>_all.deb
```

不需要 Linux 交叉编译，因为当前包安装的是 Python 源码，运行时使用发行版自带的 `python3`。`libwebkit2gtk` 由系统包管理器安装。

## 已知限制（MVP）

- 暂未实现托盘图标和系统通知；窗口关闭后后台服务仍在，重新从应用菜单打开窗口即可；
- 使用完整 Web UI，不提供 macOS/Windows 那种专用发送小窗；
- 只在 Ubuntu 24.04 容器中做过安装和后端导入冒烟测试；GTK/WebKitGTK 桌面、Wayland、托盘和 systemd 图形会话还没有真机验收；
- 暂不提供 `.rpm`、AppImage、Flatpak 和 arm64 独立构建产物；
- 依赖发行版 Python + WebKitGTK，不是完全自包含运行时。

更完整的长期需求见 [REQUIREMENTS.md](REQUIREMENTS.md)。
