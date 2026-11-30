# AirShare for macOS

状态：**已实现**（v0.2.0，显示名“纸飞机”）。原生 Swift/AppKit 窗口 + 菜单栏，内嵌系统 `WKWebView`；后台是用户级 launchd 服务。

- 目标系统：macOS 12+，Apple Silicon（当前构建为 arm64）
- 发送窗口默认 **640 × 400**（无原生标题栏），只显示“发送文件 给 设备名”、拖拽区和传输进度；菜单栏直接列出附近设备
- 内置 Python 运行时：目标 Mac 不需要安装 Python
- 安装：DMG → `/Applications/纸飞机.app`
- 后台服务：`~/Library/LaunchAgents/com.airshare.backend.plist`
- 接收目录：默认 `~/Downloads/AirShare/`，可在设置弹窗中更改并持久化
- 数据：`~/Library/Application Support/AirShare/`
- 日志：`~/Library/Logs/AirShare/`

## 行为

1. 第一次打开 App 会把自带的 `AirShareBackend` 同步到 Application Support，并注册 launchd 服务。
2. 服务登录自启、崩溃自动拉起（`KeepAlive`）。
3. 关闭窗口后 App 仍在菜单栏；菜单栏会直接列出附近设备，选择设备后打开小窗口并自动选中。发送窗口**不显示设备列表**，只显示发送区。
4. 已经选好设备时，把文件拖进窗口就**自动发送**，不需要再点“发送”。
5. 收到新请求时不打开主窗口：右下角弹出一个原生小面板，默认选中“接收”，可拒绝；接收后显示进度，完成后自动关闭。即使 App 已退出，后台服务也会拉起 App，但仍只显示这个接收面板。
6. 菜单栏只保留：状态、**隐身**、附近设备、**手机扫码…**、**设置…**、退出。发送窗口没有“打开 AirShare”入口。
7. 设置和手机扫码打开时，窗口会切换成无标题栏的全窗口页面（没有左上红绿灯，只有页面右上角关闭按钮），不再把弹窗蒙在发送窗口上；关闭后窗口自动收起。设置页集中管理：设备名、隐身、接收文件夹、后台日志、重新安装/卸载后台服务。
8. 发送窗口无原生标题栏，只保留页面右上角关闭按钮；内容只剩“发送文件 给 设备名 → 拖拽区 → 传输进度”。没有顶栏、设备列表、留言、发送按钮和最近传输。拖入/选择文件即发送。
9. 打开窗口后如果目标设备离线，窗口会直接关闭。
7. 设置里的“接收文件夹 → 更改…”不会移动已有文件；后台 plist 与运行中的服务会更新到新路径。
10. 新接收请求不使用菜单确认，也不打开主窗口；由右下角原生面板完成接收/拒绝、进度和自动关闭。

## 构建与公证

正式公开发布使用：

```bash
NOTARY_PROFILE=streammaster-notary PYTHON=... ./mac/scripts/build-app.sh --rebuild-backend
```

这会签名 App、公证并 staple App，然后生成 DMG，再对 DMG 做第二次公证和 staple。

```bash
/usr/bin/python3 -m venv .venv-build
.venv-build/bin/pip install pyinstaller
PYTHON="$PWD/.venv-build/bin/python3" ./mac/scripts/build-app.sh --rebuild-backend
```

产物：

```text
dist/纸飞机.app
dist/纸飞机-0.2.0.dmg
```

构建机需要 Xcode command line tools。后端用 Python 3.9 + PyInstaller 冻结，以保持 macOS 12 兼容。构建脚本会优先使用 `Developer ID Application` 证书签名；没有证书时退化为 ad-hoc。

> 当前构建**没有 notarize**。从网络下载到其他 Mac 后，可能需要在 Finder 中右键“打开”，或在“系统设置 → 隐私与安全性”中允许。

## 源码

- `AirShareApp.swift`：AppDelegate、窗口、菜单栏、服务安装/更新/卸载、接收轮询；
- `IncomingPanel.swift`：原生右下角接收面板（接收/拒绝、进度、自动关闭）；
- `Info.plist`：Bundle ID `com.airshare.app`、最低系统、ATS、本地网络描述；
- `backend_entry.py`：PyInstaller 入口；
- `AppIcon-1024.png`：App 图标源图；
- `scripts/build-app.sh`：构建 App/DMG、签名和生成图标。

需求与验收标准：[REQUIREMENTS.md](REQUIREMENTS.md)。服务细节：[../docs/SERVICE.md](../docs/SERVICE.md)。
