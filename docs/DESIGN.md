# AirShare 设计说明

本文记录 v0.2.0 的实现取舍。产品目标是：在混合 macOS / Windows / 手机的可信局域网里，用尽可能低的安装成本完成“发现 → 确认 → 传输”。

## 1. 总体拓扑

```
┌──────────────────────── 电脑 A ────────────────────────┐
│  桌面外壳 UI  ← HTTP →  Python 服务 (HTTP + 传输状态机) │
│                              ↑                          │
│                       UDP 发现 (广播 + 组播)            │
└──────────────────────────────┬──────────────────────────┘
                               │ 局域网 / Wi-Fi 热点 / 蓝牙 PAN
┌──────────────────────────────┴──────────────────────────┐
│  电脑 B：同样的 Python 服务 + 桌面外壳 UI               │
└─────────────────────────────────────────────────────────┘

手机：浏览器打开电脑的 Web UI，作为宿主的远程客户端使用
```

### 桌面外壳与后台服务

v0.2 把“界面”和“后台传输服务”拆开：

- macOS：`AirShare.app` 是原生 AppKit/Swift 外壳，内嵌 `WKWebView` 显示同一套 UI；它把 PyInstaller 冻结的后台程序同步到 `~/Library/Application Support/AirShare/backend`，并注册用户级 launchd 服务 `com.airshare.backend`。launchd 负责登录启动与崩溃拉起。
- Windows：`AirShareTray.exe` 是 .NET 10 WinForms 原生托盘程序（framework-dependent），用 `WebView2` 控件显示同一套 UI；`AirShareService.exe` 是原生 C Win32 服务包装器，通过 SCM 注册为 `AirShare` 服务（LocalSystem、开机启动、失败恢复），并启动/守护内嵌 Python 后端。服务在 Session 0 中不能直接访问用户桌面，所以接收目录固定在 `C:\Users\Public\AirShare`，由托盘菜单打开；启动参数 `--service-mode` 会隐藏界面里会落到 Session 0 的本机文件管理器按钮。
- macOS 的后台服务以当前用户运行，可以直接访问 `~/Downloads/AirShare`；Windows 为了成为真正的 SCM 服务选择了 LocalSystem 和公用接收目录。两者都通过托盘/菜单栏提供用户可用的打开目录入口。

这样关闭窗口、退出 App 后，发现、接收确认和文件接收仍然运行。界面只是后台服务的一个客户端。详细安装路径见 [SERVICE.md](SERVICE.md)。

Windows 服务以 LocalSystem 运行时，后端把 `/api/state.device.managed_service` 设为 `true`；前端据此隐藏“打开接收文件夹”和文件管理器按钮，所有本机文件操作改由托盘程序完成，避免在 Session 0 中调用 `os.startfile`。

桌面发送窗口是极简模式：无顶栏、设备列表、留言和发送按钮，只有发送区与进度；目标离线时关闭。

接收请求提醒不依赖页面是否可见：macOS 的 launchd 服务用 `--notify-desktop` 在收到新 offer 时激活 App，App 轮询 `/api/state` 后只显示右下角原生接收面板；Windows 托盘进程每 1.8 秒轮询待确认请求并显示原生对话框。主窗口和 WebView 确认框都不会因为接收而弹出。

选择“每个桌面端一个本地 Web 服务”的原因：

- 桌面端外壳复用同一套响应式页面：macOS 用 WKWebView，Windows 用 WinForms + WebView2；手机也直接打开同一页面。
- Windows 不使用 Electron 或外部浏览器窗口；WebView2 是系统界面组件，随安装器补齐。
- 服务本身可以做流式落盘、移动文件、下载和局域网发现，浏览器只负责 UI。
- 没有构建步骤，离线可用，Python 标准库即可启动。

手机不是独立节点，它通过所在宿主电脑的页面完成发送与接收。当前不做手机独立节点、不做手机到手机直连，避免把未完成的半吊子协议伪装成功能。

## 2. 设备发现

- 传输：UDP。
- 端口：`47823`。
- 组播地址：`239.255.77.77`。
- 同时发送子网定向广播与 `255.255.255.255`，兼容过滤组播的 Wi-Fi/热点。
- 每 3 秒广播一次；12 秒未更新视为离线；退出时发送 `bye`。
- 报文为 UTF-8 JSON，协议版本 `1`：

```json
{
  "v": 1,
  "type": "announce",
  "id": "设备 UUID",
  "name": "客厅的 MacBook Air",
  "platform": "macOS",
  "version": "0.2.0",
  "http": 47824,
  "ts": 1795790000
}
```

- 接收方只接受长度合理的分组，校验版本、端口、设备 ID；忽略自身广播。
- 每个网卡地址都会尝试发送，因此 Wi-Fi + 蓝牙 PAN 等多网卡环境可同时被发现。
- 跨网段/发现被阻断时，手动添加 `host:port`：客户端调用对端的 `/api/public/info`，获得稳定设备 ID 后写入内存及本地 `settings.json`。

局限性：这不是 mDNS。优势是零依赖、易调试；代价是部分企业网络会阻断 UDP，此时必须手动添加。后续可以增加 mDNS/DNS-SD 兼容层，但不应替换手动入口。

## 3. 接收确认与状态机

### 发送方

```
starting → offering → waiting → accepted → uploading → completed
                         │           │          │
                         ├→ declined ├→ failed ─┘（可重试剩余文件）
                         └→ expired  └→ canceled
```

1. UI 选中目标与文件，`POST /api/outbox` 创建本地传输记录（文件内容尚未上传）。
2. 后台线程向目标 `POST /api/peer/offers` 发送文件清单、留言和发送方名称。
3. 目标返回一次性 `offer_id + token`，本机进入 `waiting`，每 1.2 秒轮询一次状态。
4. 对方明确接受后，本机变为 `accepted`；页面随即逐个文件 PUT 给本机服务，本机流式转发到对端。
5. 最后一个文件完成后，通知对端并归档历史。

### 接收方

```
pending → accepted → receiving → completed
   │          │
   ├→ declined└→ failed / expired / canceled
```

1. 收到 offer 后只保存元数据，不创建最终文件；在 UI 弹出请求。
2. 用户点“接收文件”时：
   - 检查 5 分钟确认窗口是否过期；
   - 检查目标磁盘剩余空间；
   - 直接把文件写入下载目录，不再创建带日期的传输文件夹；同名文件自动加 (1)，永远不覆盖已有文件；
   - 为每个文件计算清洗后的目标路径。
3. 发送方开始逐个文件 PUT；接收端写入同目录的隐藏 `.airshare-part` 临时文件，完成后原子重命名。
4. 全部完成后自动归档；发送方会收到完成确认。

### 文件传输路径

```
发送端浏览器 --XHR PUT--> 发送端 Python --HTTP PUT--> 接收端 Python --> 磁盘
```

- 流式转发，不在发送端落一份完整副本。
- 两端都有大小校验；接收端要求 `Content-Length` 与清单一致。
- 每个文件传完再传下一个，进度由服务端字节计数驱动；页面轮询状态，因此浏览器上传进度不等于真实网络进度。
- 大文件写入使用 256 KiB 分块，约每 120 ms 更新一次进度。
- 使用 HTTP/1.1、`ThreadingHTTPServer`；每个传输占一个服务线程。局域网场景下足够，尚未实现连接池/多路复用。

## 4. HTTP 接口

### 本机/远程浏览器 UI

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/api/session` | 检查本机/远程会话 |
| POST | `/api/session/unlock` | 校验访问码、发 Cookie |
| GET | `/api/state` | 设备、附近设备、进出传输、历史 |
| POST | `/api/outbox` | 创建发送请求 |
| PUT | `/api/outbox/{id}/files/{index}` | 浏览器上传文件并转发 |
| POST | `/api/outbox/{id}/retry` | 重试未完成文件 |
| POST | `/api/outbox/{id}/cancel` | 撤回发送 |
| POST | `/api/incoming/{id}/accept` | 确认接收 |
| POST | `/api/incoming/{id}/decline` | 拒绝接收 |
| GET | `/api/incoming/{id}/files/{index}/download` | 下载单个接收文件 |
| GET | `/api/incoming/{id}/download.zip` | 下载多文件 ZIP |
| POST | `/api/transfers/{id}/reveal` | 打开本机接收文件夹 |
| POST | `/api/peers/add` | 手动添加设备 |
| POST | `/api/visibility` | 切换隐身模式 |

除 `/api/session*`、`/api/public/info`、静态资源和 `/api/peer/*` 外，远程请求均需会话 Cookie。所有修改类 UI 请求还必须带 `X-AirShare-Request: 1`，并且同源 `Origin` 校验可阻止跨站请求伪造。

### 设备间接口

| 方法 | 路径 | 鉴权 |
| --- | --- | --- |
| POST | `/api/peer/offers` | 无（接收方必须人工确认） |
| GET | `/api/peer/offers/{id}` | Bearer 一次性 token |
| PUT | `/api/peer/offers/{id}/files/{index}` | Bearer 一次性 token |
| POST | `/api/peer/offers/{id}/complete` | Bearer 一次性 token |
| POST | `/api/peer/offers/{id}/cancel` | Bearer 一次性 token |
| GET | `/api/public/info` | 无（仅名称、平台、版本、设备 ID、端口） |

接收方 API 的写操作都要求 token、索引合法、状态正确、长度匹配。token 只存于发起方和接收方内存；不写日志、不出现在 URL 中。

## 5. 文件系统安全

- 隐身时 Discovery 停止广播并发送 bye，但继续监听；`receive_offer` 直接拒绝。
- 使用本机接收目录作为根；最终路径必须位于该根之下。
- `..` 段、空段、绝对路径前缀都被丢弃。
- Windows 保留名（`CON`、`NUL`、`COM1` 等）、非法字符、尾部点/空格、超长文件名会被清洗。
- 最多 16 层目录，总相对路径长度控制在 170 字符内，减少 Windows 长路径问题。
- 同名文件在清单内部做后缀消歧；写入接收目录时再与磁盘和进行中的传输比较，重名自动加 (1)，不套日期子目录。
- 接收完成后拒绝覆盖已完成的同一文件；并发上传只允许一个索引。
- `GET` 下载会在服务端重新校验解析后的真实路径仍位于接收根目录。
- 文件写入先使用隐藏临时文件，再 `os.replace` 原子完成；中断时会尽力清理。

## 6. 安全模型与边界

信任假设：局域网（家庭/个人热点/可信办公网络）中的人基本可信，但仍需阻止误投、静默接收和顺手访问。

已实现：

- 启动时随机 6 位访问码；仅在本机启动期间有效；远程解锁失败计数，5 次后封禁 60 秒。
- 远程浏览器会话 Cookie；本机 `127.0.0.1` 直接信任。
- 接收前确认；发送方不能自行写入最终位置。
- 一次性 token；内容长度/序号/状态校验。
- Host 头校验，降低 DNS rebinding。
- CSP、`X-Frame-Options: DENY`、`nosniff`、`Referrer-Policy: no-referrer`。
- 无远端资源、无遥测。

未实现（有意延期）：

- **传输加密**。当前 UI 和文件流均为 HTTP 明文；同网段嗅探者可见内容。不要用于不受信 Wi-Fi。
- 设备身份长期密钥/证书固定。
- 恶意接收方在确认后污染已收文件（已通过拒绝覆盖和独立目录降低）。
- 访问码对暴力破解的全局速率限制（目前按 IP）。
- 防御同机恶意进程（本机回环默认信任）。

## 7. 手机模式

手机页面和桌面页面是同一个前端，能力差异由 `/api/state` 中的 `local` 字段决定：

- 远程会话不显示访问码和“手机加入”入口。
- 手机可以选择接收文件；接收后文件落在宿主电脑。历史项出现“下载”按钮，单文件直接下载、多文件打包 ZIP，让手机真正拿到文件。
- 手机可以选择附近设备并发送文件：文件经宿主中转发送到目标电脑。收件方看到的发送方是宿主电脑。

这是一个明确的 v0.2 边界。进一步支持“手机作为独立可见 peer”需要：

1. 浏览器向宿主注册一个 guest 身份；
2. 宿主在发现报文里代播 guest；
3. 引入 guest offer 中继和临时暂存；
4. 处理 guest 离线、确认、清理与权限。
这些是完整的产品能力，不应在协议未稳定时仓促加入。

## 8. 为什么没有直接做蓝牙文件传输

蓝牙“发现附近设备”和“传文件”是两个不同的能力：

- BLE 适合小数据、低功耗；传大文件需要自定义 GATT 分片与流控，速度低。
- Android 有 OBEX OPP，但 iPhone 不开放通用文件接收。
- macOS/Windows 的蓝牙文件服务、PAN、BLE 栈差异很大，无法用 Python 标准库统一。
- 浏览器（尤其 iOS Safari）没有蓝牙文件接收 API，零安装手机端无法实现。
- 复用系统 **蓝牙 PAN** 可以把蓝牙链路转换成 IP，AirShare 不需要处理底层蓝牙协议；代价是必须先由操作系统建立 PAN 网络。
- 如果要求“打开软件就能选蓝牙设备直传”，产品必须变成多端原生应用，明显超出“每台电脑跑一个程序 + 手机浏览器”的约束。

详见 [BLUETOOTH.md](BLUETOOTH.md)。

## 9. 性能

- 局域网千兆/5 GHz Wi-Fi 下通常可达几十 MB/s；瓶颈往往是 Python 进程之间的一次中继和浏览器 XHR。
- Bluetooth PAN 通常约 1～3 Mbps，传大文件不合适。
- 传输不压缩、不加密、不计算额外哈希，因此 CPU 开销主要在磁盘 I/O。
- ZIP 下载使用 `ZIP_STORED`（不压缩），避免重复 CPU 开销；上限 4 GiB，构建阶段会临时占用与原文件近似大小的磁盘空间。

## 10. 测试策略

- **单元测试**：文件名清洗、路径穿越、访问码限流、会话撤销、发现报文解析、设备 TTL、手动设备。
- **集成测试**：启动两个真实 `AirShareCore`，通过真实 HTTP 完成：
  - offer 创建与确认；
  - 接收前拒绝上传；
  - 普通文件上传、原子落盘、历史归档；
  - 拒绝接收回传；
  - 路径穿越阻止；
  - ZIP 下载；
  - 未授权 Host、CSRF 标记、跨设备上传 token；
  - 局域网远程访问码与 Cookie；
  - 程序重启后历史持久化。
- **界面验证**：在 Chrome（桌面 + 移动模拟）中人工/Playwright 跑完整链路，验证二维码可被 Vision 解码、手机端登录与下载。

测试不依赖互联网，不依赖第三方包。
