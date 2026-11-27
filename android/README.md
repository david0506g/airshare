# AirShare for Android（计划中）

状态：**需求就绪，尚未实现**。当前 Android 只能通过浏览器作为桌面服务的客户端；本目录的目标是让 Android 成为**独立节点**，支持手机到手机、手机到电脑的直连传输。

计划路线：Kotlin + Jetpack Compose，前台服务负责接收，SAF 选择保存目录，NSD/UDP 发现，与 `shared/` 后端使用同一套协议。

详见 [REQUIREMENTS.md](REQUIREMENTS.md)。
