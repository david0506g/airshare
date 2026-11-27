# AirShare for TV（计划中）

状态：**需求就绪，尚未实现**。

TV 是家庭场景的“大屏接收端”：从手机/电脑把照片、视频、安装包等投送到电视；用遥控器完成接收确认和浏览。目标拆成两个子项目，后续分别在 `tv/android-tv/` 与 `tv/tvos/` 落地：

- **Android TV**：Kotlin + Leanback/Compose for TV，前台服务 + 通知；
- **Apple tvOS**：SwiftUI/tvOS，受 Apple TV 本地网络和后台限制。

详见 [REQUIREMENTS.md](REQUIREMENTS.md)。
