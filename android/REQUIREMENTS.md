# Android 端需求与技术约束

状态：planned。没有 Android 源码。

## 1. 目标

Android 原生 App 作为独立 AirShare 节点：

- 与 macOS、Windows、另一台 Android 互相发现；
- 发送/接收文件，接收前必须人工确认；
- 不需要在手机上安装 Python，也不依赖桌面端中转；
- 支持分享面板、二维码、通知快捷确认；
- 在系统允许的范围内后台接收。

## 2. 系统范围

| 项 | 要求 |
| --- | --- |
| 最低 SDK | Android 8.0 / API 26（待确认） |
| 目标 SDK | 当前 Android 最新稳定版（API 35+） |
| 语言/UI | Kotlin + Jetpack Compose |
| 架构 | 单 Activity + 前台 Service + Repository |
| 权限 | 网络、Wi-Fi 状态、通知、前台服务、附近设备（按系统版本） |
| 存储 | Storage Access Framework（用户选择目录），不请求 MANAGE_EXTERNAL_STORAGE |

## 3. 功能需求

### 成为独立节点

- 启动后通过 NSD/Bonjour 或 UDP 组播/广播广播自己的 device id、名称、平台、端口、版本；
- 处理协议版本、设备 TTL、手动添加 IP:port；
- 必须能与桌面端现有 `/api/peer/*` 协议互通，或提出协议升级方案并保留向后兼容；
- 手机到手机直连是本阶段的核心验收项，不再依赖桌面宿主中转。

### 发送

- 分享面板（ACTION_SEND/ACTION_SEND_MULTIPLE）可把文件分享到 AirShare；
- App 内文件选择支持 SAF 多选和整目录（DOCUMENT/TREE）；
- 选择附近设备、留言、发送；接收方确认后才上传；
- 显示进度、取消、失败重试；发送期间前台服务/通知保障；
- 支持图片、视频、文档、压缩包等常规类型。

### 接收

- 收到 offer 只保存元数据，不落最终文件；必须用户确认；
- 通知提供“接收/拒绝”，App 内也有确认弹窗；
- 保存到用户选择的 SAF 目录；不覆盖已有文件，新建传输文件夹；
- 接收期间前台服务 + 常驻通知显示进度；
- 接收完成通知可打开文件/所在目录（受 SAF/provider 能力限制）。

### 发现与网络

- 同一 Wi-Fi/热点；支持 MulticastLock；处理 AP 隔离、访客网络、移动网络无局域网的情况；
- 前台服务运行期间保持监听；系统杀进程后由前台服务恢复（受 OEM 电池策略影响）；
- 不把移动数据当成局域网发现通道；
- 手动添加地址作为 UDP 被阻断时的兜底。

### 二维码与配对

- 扫描桌面端/另一台手机生成的加入二维码；
- 显示自己的邀请二维码/6 位访问码；
- 远程访问仍需要访问码；本机操作不需要。

## 4. 技术方案

- `NsdManager` 做服务发现，必要时补充 UDP 组播；`WifiManager.MulticastLock`。
- 协议实现：Kotlin；不要嵌入 CPython。所有报文/HTTP 状态码/路径与 shared 保持一致，新增字段必须可选。
- 前台服务类型：`dataSync`（Android 14+ 声明权限与类型）；通知渠道高优先级。
- 存储：`ACTION_OPEN_DOCUMENT_TREE` 持久化 URI 权限；写入使用 ContentResolver；文件名清洗复用 shared 规则。
- 通知：接受/拒绝的 action PendingIntent；`POST_NOTIFICATIONS` 运行时权限（Android 13+）。
- 分享：`intent-filter` ACTION_SEND / ACTION_SEND_MULTIPLE。
- QR：CameraX + ML Kit 或 ZXing（选型前评估包体/隐私）。
- 传输安全：首版仍为可信局域网明文 HTTP；后续再评估 TLS/配对密钥。

## 5. 非功能与安全

- 不请求 MANAGE_EXTERNAL_STORAGE；仅 SAF。
- 不自动接收；确认前不创建最终文件。
- 后台接收必须符合 Android 前台服务政策；不能伪装成常驻守护进程绕过限制。
- 电池优化白名单只能引导用户设置，不能强制。
- 不在日志中记录 token、文件内容或完整路径。
- 无遥测、无云中转；默认仅 IPv4，后续可加 IPv6。

## 6. 验收清单

- [ ] Android 13+ 与 Android 8 各一台，能互相发现并传输。
- [ ] 手机与 macOS/Windows 桌面互传。
- [ ] 关闭 App 界面后，前台服务仍能接收并提醒；用户确认前不落盘。
- [ ] 通知里可以直接接收/拒绝。
- [ ] 分享面板发送；SAF 目录保存；不覆盖已有文件。
- [ ] 同一 Wi-Fi、手机热点、访客网络隔离场景有清晰提示。
- [ ] 屏幕旋转/进程重建后传输状态不丢。
- [ ] 无 MANAGE_EXTERNAL_STORAGE；权限拒绝时 App 仍能发送。
- [ ] 传输取消/失败有通知与错误信息。

## 7. 待决策

1. 最低 SDK 26 是否足够；前台服务类型在低版本上的兼容。
2. NSD 与 UDP 组播的主备策略，以及企业 Wi-Fi 客户端隔离提示。
3. QR 库选型与包体大小。
4. 是否把协议实现抽成 Kotlin 多平台库，供 Android TV 复用。
5. 传输加密/配对身份的版本计划。
