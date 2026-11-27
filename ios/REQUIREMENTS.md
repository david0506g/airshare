# iOS 端需求与技术约束

状态：planned。没有 iOS 源码。

## 1. 目标

原生 iPhone/iPad App：

- 与 macOS/Windows/Android 互传；
- 分享面板导入文件、Files 选择导出；
- 接收前人工确认；
- 在 iOS 允许的生命周期内接收/发送；
- 与现有协议兼容，不依赖桌面中转。

## 2. 系统范围

| 项 | 要求 |
| --- | --- |
| 最低系统 | iOS 16（待确认） |
| UI | SwiftUI |
| 网络 | Network.framework（NWBrowser/NWListener）+ Bonjour；必要时 UDP |
| 本地网络 | `NSLocalNetworkUsageDescription` + Bonjour service 声明，首次使用需用户授权 |
| 存储 | Files/UIDocumentPicker；App 容器 + 用户选择目录 |
| 后台 | 不承诺常驻；使用短时后台任务/URLSession 后台传输，接收监听主要在前台 |

## 3. 功能需求

### 发现

- Bonjour/NSD 发布与浏览 AirShare 服务；
- 与桌面端/Android 的发现报文兼容；手动 IP:port 入口；
- 首次触发本地网络权限提示，拒绝时给出可操作说明。
- 前台进入后台后，监听按系统策略停止/恢复；UI 必须明确状态。

### 发送

- 从 Files/相册/其他 App 分享到 AirShare；
- 选择附近设备、留言、发送；
- 接收方确认后上传；支持进度/取消/失败；
- 大文件使用后台 URLSession 时，完成任务后回调；不能保证 App 被杀后仍继续 UI 状态。

### 接收

- 收到 offer 必须确认；
- 保存到 App 文档目录或用户选择的目录；
- 不覆盖已有文件；
- 通知（本地）提醒；通知点击打开确认界面；
- **App 被挂起/杀死时不能持续监听**，其他设备此时不应假设 iOS 在线；这是产品约束，不是 bug。

### 分享扩展

- Share Extension 把文件交给主 App（App Group 容器）；
- 需要处理扩展内存限制、清理临时文件、失败提示。

## 4. 技术方案

- SwiftUI + async/await；Network.framework + Bonjour；
- 协议层 Swift 实现，和 shared 的 `/api/peer/*`、发现报文兼容；
- 传输：URLSession（前台/后台）流式上传；接收端写入临时文件后移动到 Documents；
- 存储：App 容器 + `UIDocumentPickerViewController`；如使用安全作用域 URL，需持久化 bookmark；
- 通知：UNUserNotificationCenter 本地通知；权限被拒绝时 UI 内提示；
- 分享：Share Extension + App Group；
- 不嵌入 Python；不复用桌面 UI，避免在 iOS 上运行本地 HTTP 服务作为常驻后台。

## 5. 非功能与安全

- 无云、无遥测；可信局域网明文 HTTP；后续评估 TLS。
- 远程确认码、一次性 token、路径清洗与桌面端一致。
- 不在日志中记录 token/文件内容。
- 后台能力受 iOS 限制；文档不能承诺“随时后台接收”。
- 本地网络权限被拒绝时，明确告知无法发现设备。

## 6. 验收清单

- [ ] iPhone 与 macOS/Windows 前台互传。
- [ ] 分享面板导入文件；Files 导出。
- [ ] 接收前确认；拒绝/过期/取消状态正确。
- [ ] 进入后台时 UI 明确显示“可能无法接收”，回到前台恢复发现。
- [ ] 本地网络权限拒绝/允许两条路径。
- [ ] 大文件传输内存不爆；失败可重试。
- [ ] 通知点击打开正确的确认界面。
- [ ] Share Extension 不阻塞、不泄漏临时文件。

## 7. 待决策

1. 是否将 iOS 定位为“前台互传工具”，还是投入更多后台/Handoff 方案。
2. 是否使用 Network.framework 的多播能力与 Bonjour 混合。
3. 是否需要 App Group + 文件协调，支持 Files 集成。
4. 与 Android 的协议字段扩展如何版本化。
5. 是否加入端到端加密与设备配对。
