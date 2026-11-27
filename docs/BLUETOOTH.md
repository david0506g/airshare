# 蓝牙传输说明

AirShare 本身通过 **IP 网络**传输文件。它不直接调用蓝牙，也不会扫描 BLE 外设或实现 OBEX。

这看起来像绕路，但对“电脑 + 手机、跨 macOS / Windows、尽量零安装”这个目标来说，是更可靠的路线。

## 为什么不是 BLE / OBEX

| 方案 | 问题 |
| --- | --- |
| BLE GATT 自定义传文件 | 需要自己实现分片、重组、流控、校验；吞吐通常远低于 Wi-Fi；每端都要写蓝牙原生代码。 |
| Bluetooth OBEX（OPP/FTP） | Android/Windows 支持度不一；iPhone 不提供通用文件接收；macOS 现代版本也不再鼓励该路径。 |
| 浏览器 Bluetooth API | Web Bluetooth 主要面向 BLE 设备连接，不能作为文件接收端；iOS Safari 不支持。 |
| 直接让手机做蓝牙文件服务器 | iOS 后台/SDK 均不允许；Android 也需要原生 App 和权限。 |

所以“蓝牙范围内”真正可跨平台落地的方式，是先让操作系统把蓝牙配对变成一张 **虚拟 IP 网络**，AirShare 在这张网络上自动发现并传文件。这就是 Bluetooth PAN（Personal Area Network）/ 蓝牙网络共享。

AirShare 会同时监听所有网卡，因此 Wi-Fi、热点和蓝牙 PAN 谁先可用，就用谁。

## 方案一：手机热点（推荐、最快）

这是最省事的“没有共同 Wi-Fi”方案：

1. iPhone/Android 打开个人热点（建议先用 Wi-Fi 热点，而不是蓝牙共享）。
2. 两台电脑连接该热点。
3. 打开 AirShare，设备会自动出现。
4. 用完后关闭热点。

速度通常远高于蓝牙 PAN；如果使用蜂窝网络，注意流量。这也是手机与电脑互传时最推荐的临时网络。

## 方案二：Wi-Fi / 有线局域网

两台电脑（或电脑与手机）连接同一个路由器/交换机即可。若设备看不到彼此：

- 关闭路由器上的“AP 隔离 / 客户端隔离”；
- 允许 AirShare 的 Python 进程通过防火墙；
- 手动添加对方地址（`IP:47824`）。

## 方案三：蓝牙 PAN（系统蓝牙网络）

> 不同 macOS / Windows 版本、蓝牙芯片与驱动对 PAN 的支持不同。下面是通用思路，不保证每对设备都能建立。

### 1. 先完成蓝牙配对

在 macOS 与 Windows 上互相配对。配对只解决“两个蓝牙设备认识彼此”，还不等于有 IP 网络。

- macOS：系统设置 → 蓝牙。
- Windows：设置 → 蓝牙和设备 → 添加设备；或运行 `control bthprops.cpl` 打开经典蓝牙面板。

### 2. 在一端共享网络到 Bluetooth PAN

以 **macOS 作为共享端** 为例（菜单名称随系统版本略有不同）：

1. 打开“系统设置 → 通用 → 共享 → 互联网共享”。
2. 在“共享以下来源的连接”中选择一个有网的接口（Wi-Fi/以太网）。
3. 在“到以下设备使用的连接”中启用 **Bluetooth PAN**。
4. 打开互联网共享，选择共享到蓝牙 PAN。
5. 在 Windows 端加入这个个人区域网络：
   - 打开经典蓝牙设备面板（`control bthprops.cpl`）；
   - 找到已配对的 Mac；
   - 使用“加入个人区域网络 / Join a Personal Area Network”；
   - 或在蓝牙设备上右键选择“连接使用 → 接入点”。

如果 Windows 端显示 PAN 已连接，`ipconfig` 会出现一块新的网络适配器；此时两台机器应该处于同一蓝牙网段。

### 3. 在 AirShare 里等待或手动添加

- 正常情况下几秒内自动出现在“附近设备”。
- 如果网络过滤了广播/组播，点“手动添加设备”，填写对方在 PAN 网卡上的 IP 与 AirShare HTTP 端口，例如 `10.0.0.2:47824`。
- 查看 IP：macOS `ifconfig`，Windows `ipconfig`。AirShare 窗口中的“手机加入”弹窗也会列出它认为可用的局域网地址。

### 4. 防火墙

- macOS 首次运行允许传入连接。
- Windows 防火墙勾选“专用网络”，不要勾选“公用网络”。
- 如果公司安全软件拦截 Python 的入站监听，需要单独放行。

## Android / iPhone 的蓝牙网络

- **Android**：设置中通常有“蓝牙网络共享 / Bluetooth tethering”。开启后，电脑可通过蓝牙配对加入该 PAN。不同厂商入口不同。
- **iPhone**：蓝牙个人热点主要面向同一 Apple ID 的 Instant Hotspot（Mac/iPad）。Windows 一般不能直接通过蓝牙加入 iPhone 热点，建议改用 **iPhone Wi-Fi 热点** 或 USB 共享。
- 无论哪种，手机与电脑要真正拿到互相可达的 IP，AirShare 才能工作；仅有蓝牙配对是不够的。

## 速率与使用建议

- Bluetooth PAN 往往只有约 1～3 Mbps，传照片尚可，传视频/安装包会很慢。
- 蓝牙链路可能因省电、休眠、距离而断开；长传输时让设备保持唤醒。
- 蓝牙 PAN 的链路层本身有加密，但 AirShare 的 HTTP 流量本身没有端到端加密；不要把“蓝牙加密”当成端到端安全保证。
- 小文件、没有共同 Wi-Fi 时用蓝牙 PAN；大文件优先用手机 Wi-Fi 热点。

## 未来怎样支持真正的“选蓝牙设备直传”

如果产品必须做到“打开 AirShare → 选择蓝牙设备 → 直接传”，需要：

1. 分别开发 macOS、Windows、Android 原生端；
2. 基于 CoreBluetooth / WinRT / Android Bluetooth 实现 BLE GATT 传输或基于 OBEX 的兼容层；
3. 在 iOS 上放弃通用文件接收，或只支持 AirDrop/文件 App 导入；
4. 设计分片、流控、断点续传和配对授权。

这已经不再是“每台电脑跑一个脚本 + 手机扫码”的形态，因此 AirShare v0.2 选择复用系统 PAN，把复杂度留给操作系统。
