# AirShare for TV（Android TV）

状态：**MVP 源码和 APK 已生成，待真实电视验证**。

TV 不做通用电脑/手机节点，而是由电脑操控的轻量电视代理。适用平台为 **Android TV / Android 电视盒子**；不包含 Apple TV/tvOS（tvOS 不能安装 APK，也不能让普通 App 截屏/录屏）。

## 已实现

Android TV App（`tv/android-tv/`）：

- 开机/启动后前台服务常驻；
- 用与桌面端相同的 UDP 报文宣告自己（`platform=tv`）；
- 内置 HTTP 控制服务，端口 `47825`；
- 电脑端页面：截屏、录屏、安装 APK；
- 电视端最小 UI：设备名、控制地址、服务状态；
- 通过 `MediaProjection` 截屏/录屏；
- 通过系统安装器安装 APK；
- 电脑端 AirShare 菜单发现 TV 后会显示“打开电视控制”。

## 使用

1. 把 `AirShareTV-0.1.0.apk` 安装到 Android TV；
2. 打开一次「纸飞机 TV」，启动后台服务；
3. 电脑端打开纸飞机，菜单“附近设备”里会出现这台电视；
4. 点击“打开电视控制”，浏览器打开 `http://<电视IP>:47825/`；
5. 第一次截屏/录屏时，在电视上用遥控器允许 `MediaProjection` 屏幕捕获；
6. 第一次安装 APK 时，需要先在电视上允许“纸飞机 TV”安装未知应用；
7. 之后可以在电脑控制页面截屏、开始/停止录屏、上传 APK。

电视重启后服务会自动启动，但 `MediaProjection` 授权会失效，需要重新在电视上确认一次。

## 重要限制

- 电视端的 HDMI 输入画面（如机顶盒、游戏机）不是 Android 屏幕内容，`MediaProjection` 无法截取；
- 目前录屏不录音频；
- 安装 APK、截屏/录屏都需要电视系统权限确认。普通 TV App 不能静默绕过；
- 当前使用开发签名 keystore，只用于测试；正式发布前应换正式密钥并备份；
- 当前控制页面没有额外访问令牌，默认信任同一局域网。后续可加配对 token；
- TV 端使用 `MediaProjection`，重启电视或系统收回授权后重新确认即可，不需要 ADB；
- 电脑和电视需要在同一局域网；公司访客网络如果隔离设备，需要放行局域网/关闭 AP 隔离。

## 构建

需要 JDK 17 和 Android SDK 35 build-tools/platform：

```bash
AIRSHARE_ANDROID_TOOLS=/path/to/android-tools ./tv/android-tv/build.sh
# 输出：tv/android-tv/dist/AirShareTV-0.1.0.apk
```

`AIRSHARE_ANDROID_TOOLS` 目录需要包含：

```text
amazon-corretto-17.jdk/Contents/Home
sdk/platforms/android-35/android.jar
sdk/build-tools/35.0.0/
```

首次构建会在 `tv/android-tv/release/` 生成开发签名 keystore（已被 `.gitignore` 忽略）。发布版本必须使用稳定密钥，避免以后无法升级。

## 控制 API

TV 端 `47825` 端口提供：

```text
GET  /                    电脑端控制页面
GET  /api/status          设备、屏幕捕获、录屏、安装状态
POST /api/capture/request 触发电视 MediaProjection 授权
GET  /api/screenshot      截取当前 Android TV 画面
POST /api/record/start    开始录屏
POST /api/record/stop     停止并保存
GET  /api/record/latest   下载最近录屏 MP4
POST /api/install         上传 APK 并启动系统安装
GET  /api/install/status  安装状态
```
