# shared — 协议核心与 Web UI

这是所有平台共用的 Python 标准库后端：

- 设备身份与偏好；
- UDP 组播/广播发现；
- 接收请求状态机与一次性 token；
- HTTP API、流式文件转发、ZIP 下载；
- 响应式 Web UI（桌面原生外壳和手机浏览器共用）；
- 路径清洗、访问码、会话与 CSRF 防护。

## 开发

```bash
cd shared
python3 -m airshare
python3 -m unittest discover -s tests -v
```

## 平台关系

- `mac/` 用 PyInstaller 把 `shared/airshare` 冻结进 AirShare.app；
- `win/` 把 `shared/airshare` 复制到安装器的自带 Python 运行时；
- Linux/Android/iOS/TV 未来复用同一套协议；移动端原生实现需保持 `/api/peer/*` 与发现报文兼容。

协议与安全边界见 [`../docs/DESIGN.md`](../docs/DESIGN.md)。

`airshare/web/` 不依赖构建工具，所有页面资源本地提供，不加载外部 CDN。
