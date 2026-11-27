# AirShare for macOS

状态：**已实现**（v0.2.0）。原生 Swift/AppKit 窗口 + 菜单栏，内嵌 `WKWebView` 显示共用 UI；后台是用户级 launchd 服务。

- 目标系统：macOS 12+，Apple Silicon（当前构建为 arm64）
- 主窗口默认 **640 × 540**（标题栏另计），只显示发送区，不列附近设备；菜单栏直接列出附近设备
- 内置 Python 运行时：目标 Mac 不需要安装 Python
- 安装：DMG → `/Applications/AirShare.app`
- 后台服务：`~/Library/LaunchAgents/com.airshare.backend.plist`
- 接收目录：默认 `~/Downloads/AirShare/`，可在设置弹窗中更改并持久化
- 数据：`~/Library/Application Support/AirShare/`
- 日志：`~/Library/Logs/AirShare/`

## 行为

1. 第一次打开 App 会把自带的 `AirShareBackend` 同步到 Application Support，并注册 launchd 服务。
2. 服务登录自启、崩溃自动拉起（`KeepAlive`）。
3. 关闭窗口后 App 仍在菜单栏；菜单栏会直接列出附近设备，选择设备后打开小窗口并自动选中。发送窗口**不显示设备列表**，只显示发送区。
   收到新请求时：
   - 服务用 `--notify-desktop` 激活 App；
   - App 轮询 `/api/state`，弹出系统通知/提示音并把确认窗口带到前台；
   - 即使 App 已退出，也会被服务重新拉起（App 必须仍在 Applications 中）。
4. 菜单栏的 **设置…** 打开设置弹窗；接收文件夹、设备名、手机加入等都在这里配置。App 的“服务”菜单提供重新启动/卸载后台、打开接收目录、查看日志；没有浏览器入口。
5. 设置里的“接收文件夹 → 更改…”不会移动已有文件；后台 plist 与运行中的服务会更新到新路径。
6. 新接收请求不使用菜单确认；收到后会直接弹屏/激活窗口，由确认框处理。

## 构建

```bash
/usr/bin/python3 -m venv .venv-build
.venv-build/bin/pip install pyinstaller
PYTHON="$PWD/.venv-build/bin/python3" ./mac/scripts/build-app.sh --rebuild-backend
```

产物：

```text
dist/AirShare.app
dist/AirShare-0.2.0.dmg
```

构建机需要 Xcode command line tools。后端用 Python 3.9 + PyInstaller 冻结，以保持 macOS 12 兼容。构建脚本会优先使用 `Developer ID Application` 证书签名；没有证书时退化为 ad-hoc。

> 当前构建**没有 notarize**。从网络下载到其他 Mac 后，可能需要在 Finder 中右键“打开”，或在“系统设置 → 隐私与安全性”中允许。

## 源码

- `AirShareApp.swift`：AppDelegate、窗口、菜单栏、服务安装/更新/卸载、接收提醒轮询、UserNotifications；
- `Info.plist`：Bundle ID `com.airshare.app`、最低系统、ATS、本地网络描述；
- `backend_entry.py`：PyInstaller 入口；
- `AppIcon-1024.png`：App 图标源图；
- `scripts/build-app.sh`：构建 App/DMG、签名和生成图标。

需求与验收标准：[REQUIREMENTS.md](REQUIREMENTS.md)。服务细节：[../docs/SERVICE.md](../docs/SERVICE.md)。
