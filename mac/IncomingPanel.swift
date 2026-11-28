import AppKit
import Foundation

private final class IncomingPanelWindow: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

final class IncomingPanelController: NSObject {
    private let panel: IncomingPanelWindow
    private let transferID: String
    private let baseURL: URL
    private let downloadsURL: URL
    private let onFinished: () -> Void

    private let titleLabel = NSTextField(labelWithString: "")
    private let subtitleLabel = NSTextField(labelWithString: "")
    private let messageLabel = NSTextField(labelWithString: "")
    private let progress = NSProgressIndicator()
    private let statusLabel = NSTextField(labelWithString: "")
    private let acceptButton = NSButton()
    private let declineButton = NSButton()
    private let stopButton = NSButton()

    private var pollTimer: Timer?
    private var pollInFlight = false
    private var finished = false
    private var accepted = false
    private var closeAfterFailure: DispatchWorkItem?

    init(transfer: [String: Any], baseURL: URL, downloadsURL: URL, onFinished: @escaping () -> Void) {
        self.transferID = (transfer["id"] as? String) ?? ""
        self.baseURL = baseURL
        self.downloadsURL = downloadsURL
        self.onFinished = onFinished
        self.panel = IncomingPanelWindow(
            contentRect: NSRect(x: 0, y: 0, width: 360, height: 150),
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        super.init()

        let peer = (transfer["peer_name"] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let peerName = (peer?.isEmpty == false) ? peer! : "附近的设备"
        let count = transfer["file_count"] as? Int
            ?? (transfer["files"] as? [[String: Any]])?.count
            ?? 0
        let total = transfer["total_size"] as? Int64
            ?? Int64(transfer["total_size"] as? Int ?? 0)
        let message = (transfer["message"] as? String)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""

        titleLabel.stringValue = "\(peerName) 想发送文件"
        subtitleLabel.stringValue = "\(count) 个文件 · \(formatBytes(total))"
        messageLabel.stringValue = message
        messageLabel.isHidden = message.isEmpty

        buildContent()
        positionPanel()
        panel.alphaValue = 0
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isReleasedWhenClosed = false
        panel.hidesOnDeactivate = false
    }

    deinit {
        pollTimer?.invalidate()
        closeAfterFailure?.cancel()
    }

    private func buildContent() {
        guard let content = panel.contentView else { return }
        content.wantsLayer = true
        content.layer?.backgroundColor = NSColor.windowBackgroundColor.withAlphaComponent(0.98).cgColor
        content.layer?.cornerRadius = 15
        content.layer?.borderWidth = 1
        content.layer?.borderColor = NSColor.separatorColor.withAlphaComponent(0.45).cgColor
        content.layer?.masksToBounds = true

        titleLabel.font = .systemFont(ofSize: 15, weight: .semibold)
        titleLabel.textColor = .labelColor
        titleLabel.frame = NSRect(x: 18, y: 112, width: 324, height: 20)
        titleLabel.autoresizingMask = [.minYMargin, .width]
        content.addSubview(titleLabel)

        subtitleLabel.font = .systemFont(ofSize: 12)
        subtitleLabel.textColor = .secondaryLabelColor
        subtitleLabel.frame = NSRect(x: 18, y: 92, width: 324, height: 17)
        subtitleLabel.autoresizingMask = [.minYMargin, .width]
        content.addSubview(subtitleLabel)

        messageLabel.font = .systemFont(ofSize: 11)
        messageLabel.textColor = .tertiaryLabelColor
        messageLabel.lineBreakMode = .byTruncatingTail
        messageLabel.frame = NSRect(x: 18, y: 74, width: 324, height: 16)
        messageLabel.autoresizingMask = [.minYMargin, .width]
        content.addSubview(messageLabel)

        progress.style = .bar
        progress.isIndeterminate = false
        progress.minValue = 0
        progress.maxValue = 100
        progress.doubleValue = 0
        progress.frame = NSRect(x: 18, y: 57, width: 324, height: 6)
        progress.autoresizingMask = [.minYMargin, .width]
        progress.isHidden = true
        content.addSubview(progress)

        statusLabel.font = .systemFont(ofSize: 11)
        statusLabel.textColor = .secondaryLabelColor
        statusLabel.frame = NSRect(x: 18, y: 35, width: 324, height: 16)
        statusLabel.autoresizingMask = [.minYMargin, .width]
        statusLabel.isHidden = true
        content.addSubview(statusLabel)

        declineButton.title = "拒绝"
        declineButton.bezelStyle = .rounded
        declineButton.target = self
        declineButton.action = #selector(declineTapped)
        declineButton.keyEquivalent = "\u{1b}"
        declineButton.frame = NSRect(x: 178, y: 12, width: 68, height: 28)
        declineButton.autoresizingMask = [.minXMargin, .maxYMargin]
        content.addSubview(declineButton)

        acceptButton.title = "接收"
        acceptButton.bezelStyle = .rounded
        acceptButton.target = self
        acceptButton.action = #selector(acceptTapped)
        acceptButton.keyEquivalent = "\r"
        acceptButton.frame = NSRect(x: 258, y: 12, width: 84, height: 28)
        acceptButton.autoresizingMask = [.minXMargin, .maxYMargin]
        content.addSubview(acceptButton)

        stopButton.title = "停止"
        stopButton.bezelStyle = .rounded
        stopButton.target = self
        stopButton.action = #selector(stopTapped)
        stopButton.frame = NSRect(x: 258, y: 12, width: 84, height: 28)
        stopButton.autoresizingMask = [.minXMargin, .maxYMargin]
        stopButton.isHidden = true
        content.addSubview(stopButton)
    }

    private func positionPanel() {
        let screen = NSScreen.main ?? NSScreen.screens.first
        guard let visible = screen?.visibleFrame else { return }
        panel.setFrameOrigin(
            NSPoint(
                x: visible.maxX - panel.frame.width - 18,
                y: visible.minY + 18
            )
        )
    }

    func show() {
        positionPanel()
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        panel.makeFirstResponder(acceptButton)
        NSSound(named: NSSound.Name("Glass"))?.play()
        NSAnimationContext.runAnimationGroup { context in
            context.duration = 0.16
            panel.animator().alphaValue = 1
        }
        startPolling()
    }

    @objc private func acceptTapped() {
        guard !accepted, !finished else { return }
        accepted = true
        acceptButton.isEnabled = false
        declineButton.isEnabled = false
        statusLabel.stringValue = "正在准备接收…"
        statusLabel.isHidden = false
        post("accept") { [weak self] ok, message in
            guard let self else { return }
            DispatchQueue.main.async {
                if ok {
                    self.acceptButton.isHidden = true
                    self.declineButton.isHidden = true
                    self.stopButton.isHidden = false
                    self.stopButton.isEnabled = true
                    self.progress.isHidden = false
                    self.statusLabel.stringValue = "正在接收…"
                } else {
                    self.statusLabel.stringValue = message.isEmpty ? "无法开始接收" : message
                    self.scheduleFailureClose()
                }
            }
        }
    }

    @objc private func stopTapped() {
        guard accepted, !finished else { return }
        stopButton.isEnabled = false
        statusLabel.stringValue = "正在停止…"
        post("cancel") { [weak self] ok, message in
            DispatchQueue.main.async {
                guard let self else { return }
                if ok {
                    self.finish()
                } else {
                    self.stopButton.isEnabled = true
                    self.statusLabel.stringValue = message.isEmpty ? "停止失败" : message
                }
            }
        }
    }

    @objc private func declineTapped() {
        guard !finished else { return }
        declineButton.isEnabled = false
        acceptButton.isEnabled = false
        post("decline") { [weak self] _, _ in
            DispatchQueue.main.async { self?.finish() }
        }
    }

    private func post(_ action: String, completion: @escaping (Bool, String) -> Void) {
        guard let url = URL(
            string: "api/incoming/\(transferID)/\(action)",
            relativeTo: baseURL
        ) else {
            completion(false, "请求地址无效")
            return
        }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 8
        request.setValue("1", forHTTPHeaderField: "X-AirShare-Request")
        URLSession.shared.dataTask(with: request) { data, response, error in
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            if (200...299).contains(code) {
                completion(true, "")
                return
            }
            var detail = error?.localizedDescription ?? "服务返回 \(code)"
            if let data,
               let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let message = object["error"] as? String, !message.isEmpty {
                detail = message
            }
            completion(false, detail)
        }.resume()
    }

    private func startPolling() {
        guard pollTimer == nil else { return }
        let timer = Timer(timeInterval: 0.55, repeats: true) { [weak self] _ in
            self?.poll()
        }
        RunLoop.main.add(timer, forMode: .common)
        pollTimer = timer
        poll()
    }

    private func poll() {
        guard !finished, !pollInFlight else { return }
        guard let url = URL(string: "api/state", relativeTo: baseURL) else { return }
        pollInFlight = true
        var request = URLRequest(url: url)
        request.timeoutInterval = 1.5
        request.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: request) { [weak self] data, response, _ in
            guard let self else { return }
            var item: [String: Any]?
            if (response as? HTTPURLResponse)?.statusCode == 200, let data,
               let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let incoming = object["incoming"] as? [[String: Any]] {
                item = incoming.first { ($0["id"] as? String) == self.transferID }
            }
            DispatchQueue.main.async {
                self.pollInFlight = false
                guard !self.finished else { return }
                guard let item else {
                    self.finish()
                    return
                }
                let status = (item["status"] as? String) ?? "pending"
                if status == "completed" {
                    self.progress.doubleValue = 100
                    self.finish()
                    DispatchQueue.main.async {
                        NSWorkspace.shared.open(self.downloadsURL)
                    }
                    return
                }
                if ["declined", "expired", "failed", "canceled"].contains(status) {
                    self.finish()
                    return
                }
                if status == "accepted" || status == "receiving" {
                    self.accepted = true
                    self.acceptButton.isHidden = true
                    self.declineButton.isHidden = true
                    self.stopButton.isHidden = false
                    self.progress.isHidden = false
                    self.statusLabel.isHidden = false
                    let percent = item["progress"] as? Int ?? 0
                    self.progress.doubleValue = Double(max(0, min(100, percent)))
                    self.statusLabel.stringValue = percent > 0
                        ? "正在接收 \(percent)%"
                        : "等待对方开始发送…"
                }
            }
        }.resume()
    }

    private func scheduleFailureClose() {
        closeAfterFailure?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.finish() }
        closeAfterFailure = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.6, execute: work)
    }

    private func finish() {
        guard !finished else { return }
        finished = true
        closeAfterFailure?.cancel()
        pollTimer?.invalidate()
        pollTimer = nil
        panel.orderOut(nil)
        onFinished()
    }

    private func formatBytes(_ bytes: Int64) -> String {
        if bytes <= 0 { return "0 B" }
        let units = ["B", "KB", "MB", "GB", "TB"]
        var value = Double(bytes)
        var unit = 0
        while value >= 1024 && unit < units.count - 1 {
            value /= 1024
            unit += 1
        }
        if unit == 0 { return "\(Int(value)) B" }
        return String(format: "%.1f %@", value, units[unit])
    }
}
