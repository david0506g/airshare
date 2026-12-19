import AppKit
import WebKit
import Foundation
import Darwin

// MARK: - Constants

private let backendLabel = "com.airshare.backend"
private let appName = "纸飞机"

// MARK: - Small process helper

private struct CommandResult {
    let status: Int32
    let output: String
    let launchError: String?
}

private func runCommand(_ executable: String, _ arguments: [String]) -> CommandResult {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: executable)
    process.arguments = arguments
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = pipe
    do {
        try process.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        let output = String(data: data, encoding: .utf8) ?? ""
        return CommandResult(status: process.terminationStatus, output: output, launchError: nil)
    } catch {
        return CommandResult(status: -1, output: "", launchError: error.localizedDescription)
    }
}

// MARK: - ServiceManager

enum ServiceInstallError: LocalizedError {
    case missingBackend
    case missingBuildToken
    case launchctl(String)
    case fileSystem(String)

    var errorDescription: String? {
        switch self {
        case .missingBackend:
            return "应用内缺少 纸飞机 后台程序。请重新安装 纸飞机。"
        case .missingBuildToken:
            return "应用内缺少后台版本标记。请重新安装 纸飞机。"
        case .launchctl(let message):
            return "无法启动后台服务：\(message)"
        case .fileSystem(let message):
            return "无法准备后台服务文件：\(message)"
        }
    }
}

final class ServiceManager {
    let fileManager = FileManager.default
    let home: URL
    let supportDir: URL
    let backendDir: URL
    let logsDir: URL
    let launchAgentPath: URL
    let runtimePath: URL
    let backendTokenPath: URL
    let uid: uid_t

    private let label = backendLabel
    private let launchctlPath = "/bin/launchctl"

    init() {
        uid = getuid()
        home = FileManager.default.homeDirectoryForCurrentUser
        supportDir = home.appendingPathComponent("Library/Application Support/AirShare", isDirectory: true)
        backendDir = supportDir.appendingPathComponent("backend", isDirectory: true)
        logsDir = home.appendingPathComponent("Library/Logs/AirShare", isDirectory: true)
        launchAgentPath = home
            .appendingPathComponent("Library/LaunchAgents", isDirectory: true)
            .appendingPathComponent("\(backendLabel).plist", isDirectory: false)
        runtimePath = supportDir.appendingPathComponent("runtime.json", isDirectory: false)
        backendTokenPath = supportDir.appendingPathComponent("backend-build.txt", isDirectory: false)
    }

    static let downloadsDefaultsKey = "AirShare.DownloadsDirectory"

    var downloadsDir: URL {
        if let saved = UserDefaults.standard.string(forKey: Self.downloadsDefaultsKey)?
            .trimmingCharacters(in: .whitespacesAndNewlines), !saved.isEmpty {
            return URL(fileURLWithPath: saved, isDirectory: true).standardizedFileURL
        }
        return home.appendingPathComponent("Downloads/AirShare", isDirectory: true)
    }

    var installedBackend: URL { backendDir.appendingPathComponent("AirShareBackend", isDirectory: false) }

    var launchDomain: String { "gui/\(uid)" }
    var serviceTarget: String { "\(launchDomain)/\(label)" }

    private func bundleBackendDirectory() throws -> URL {
        guard let resources = Bundle.main.resourceURL else {
            throw ServiceInstallError.missingBackend
        }
        let source = resources.appendingPathComponent("backend", isDirectory: true)
        guard fileManager.fileExists(atPath: source.appendingPathComponent("AirShareBackend").path) else {
            throw ServiceInstallError.missingBackend
        }
        return source
    }

    private func bundleBuildToken() throws -> String {
        guard let resources = Bundle.main.resourceURL else {
            throw ServiceInstallError.missingBuildToken
        }
        let path = resources.appendingPathComponent("backend-build.txt", isDirectory: false)
        guard let text = try? String(contentsOf: path, encoding: .utf8) else {
            throw ServiceInstallError.missingBuildToken
        }
        let token = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if token.isEmpty { throw ServiceInstallError.missingBuildToken }
        return token
    }

    private func prepareDirectories() throws {
        for directory in [supportDir, logsDir, downloadsDir, launchAgentPath.deletingLastPathComponent()] {
            do {
                try fileManager.createDirectory(at: directory, withIntermediateDirectories: true, attributes: nil)
            } catch {
                throw ServiceInstallError.fileSystem(error.localizedDescription)
            }
        }
    }

    private func launchAgentData() throws -> Data {
        let plist: [String: Any] = [
            "Label": label,
            "ProgramArguments": [
                installedBackend.path,
                "--no-browser",
                "--notify-desktop",
                "--home", supportDir.path,
                "--downloads", downloadsDir.path,
            ],
            "EnvironmentVariables": [
                "AIRSHARE_SERVICE": "1",
                "PYTHONUNBUFFERED": "1",
            ],
            "WorkingDirectory": backendDir.path,
            "RunAtLoad": true,
            "KeepAlive": true,
            "AssociatedBundleIdentifiers": ["com.airshare.app"],
            "LimitLoadToSessionType": "Aqua",
            "ProcessType": "Interactive",
            "ThrottleInterval": 5,
            "StandardOutPath": logsDir.appendingPathComponent("backend.log").path,
            "StandardErrorPath": logsDir.appendingPathComponent("backend-error.log").path,
        ]
        return try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
    }

    private func isLoaded() -> Bool {
        runCommand(launchctlPath, ["print", serviceTarget]).status == 0
    }

    @discardableResult
    private func bootout() -> Bool {
        let result = runCommand(launchctlPath, ["bootout", serviceTarget])
        return result.status == 0
    }

    @discardableResult
    private func waitUntilUnloaded(timeout: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if !isLoaded() { return true }
            Thread.sleep(forTimeInterval: 0.12)
        }
        return !isLoaded()
    }

    private func bootstrapWithRetry() throws {
        var lastOutput = ""
        for _ in 0..<24 {
            if isLoaded() { return }
            let result = runCommand(launchctlPath, ["bootstrap", launchDomain, launchAgentPath.path])
            if result.status == 0 {
                // launchd can briefly report the job before it finishes registration.
                if waitUntilLoaded(timeout: 2.0) { return }
                lastOutput = "launchd 注册超时"
            } else {
                lastOutput = result.launchError ?? result.output.trimmingCharacters(in: .whitespacesAndNewlines)
                if isLoaded() { return }
            }
            Thread.sleep(forTimeInterval: 0.3)
        }
        if isLoaded() { return }
        throw ServiceInstallError.launchctl(lastOutput.isEmpty ? "launchctl bootstrap failed" : lastOutput)
    }

    @discardableResult
    private func waitUntilLoaded(timeout: TimeInterval) -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if isLoaded() { return true }
            Thread.sleep(forTimeInterval: 0.1)
        }
        return isLoaded()
    }

    /// Synchronize the helper application and make sure its launchd job is loaded.
    @discardableResult
    func installAndStart() throws -> URL {
        let token = try bundleBuildToken()
        _ = try bundleBackendDirectory()
        try prepareDirectories()

        let installedToken = (try? String(contentsOf: backendTokenPath, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let backendMissing = !fileManager.isExecutableFile(atPath: installedBackend.path)
        let needsBackendSync = backendMissing || installedToken != token

        let desiredPlist = try launchAgentData()
        let existingPlist = try? Data(contentsOf: launchAgentPath)
        let needsPlist = existingPlist != desiredPlist

        let wasLoaded = isLoaded()
        let needsRefresh = needsBackendSync || needsPlist
        if needsRefresh && wasLoaded {
            _ = bootout()
            if !waitUntilUnloaded(timeout: 4.0) {
                // launchd occasionally needs a second request while a previous
                // job is still winding down; never leave the old process alive.
                _ = bootout()
                if !waitUntilUnloaded(timeout: 3.0) {
                    throw ServiceInstallError.launchctl("旧的 AirShare 后台服务无法停止，请重启电脑后再试。")
                }
            }
        }

        if needsBackendSync {
            if fileManager.fileExists(atPath: backendDir.path) {
                do {
                    try fileManager.removeItem(at: backendDir)
                } catch {
                    throw ServiceInstallError.fileSystem(error.localizedDescription)
                }
            }
            do {
                try fileManager.copyItem(at: try bundleBackendDirectory(), to: backendDir)
                try token.write(to: backendTokenPath, atomically: true, encoding: .utf8)
            } catch let error as ServiceInstallError {
                throw error
            } catch {
                throw ServiceInstallError.fileSystem(error.localizedDescription)
            }
        }

        if needsPlist {
            do {
                try desiredPlist.write(to: launchAgentPath, options: .atomic)
            } catch {
                throw ServiceInstallError.fileSystem(error.localizedDescription)
            }
        }

        if needsRefresh || !wasLoaded {
            try bootstrapWithRetry()
        }

        if !isLoaded() {
            throw ServiceInstallError.launchctl("后台服务未能载入 launchd")
        }
        return currentBaseURL()
    }

    func restartService() throws {
        _ = try installAndStart()
        let result = runCommand(launchctlPath, ["kickstart", "-k", serviceTarget])
        if result.status != 0 && !isLoaded() {
            try bootstrapWithRetry()
        }
    }

    func uninstallService() {
        if isLoaded() { _ = bootout() }
        try? fileManager.removeItem(at: launchAgentPath)
        try? fileManager.removeItem(at: runtimePath)
        try? fileManager.removeItem(at: backendTokenPath)
        try? fileManager.removeItem(at: backendDir)
    }

    func currentBaseURL() -> URL {
        if let data = try? Data(contentsOf: runtimePath),
           let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let rawPort = object["port"] as? NSNumber {
            let port = rawPort.intValue
            if port > 0, let url = URL(string: "http://127.0.0.1:\(port)/") {
                return url
            }
        }
        return URL(string: "http://127.0.0.1:47824/")!
    }

    var isServiceLoaded: Bool { isLoaded() }
}

// MARK: - AppDelegate

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate, NSMenuDelegate, WKScriptMessageHandler {
    private let manager = ServiceManager()
    private var window: NSWindow!
    private var webView: WKWebView!
    private var statusItem: NSStatusItem!
    private var statusLabel: NSMenuItem!
    private var serviceStatusLabel: NSMenuItem!
    private var pollGeneration = 0
    private var loadedURLString: String?
    private var installInProgress = true
    private var incomingTimer: Timer?
    private var incomingPollInFlight = false
    private var alertedIncoming = Set<String>()
    private var onlinePeers: [[String: Any]] = []
    private var deviceHidden = false
    private var activeSendPeerId: String?
    private var pendingOpenInvite = false
    private var pendingPrepareSendWindow = false
    private var utilityWindowChrome = false
    private var donateWindow: NSWindow?
    private var incomingQueue: [[String: Any]] = []
    private var incomingPanel: IncomingPanelController?
    private var pendingPeerSelection: String?
    private var pendingOpenSettings = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMainMenu()
        buildStatusItem()
        buildWindow()
        startIncomingWatch()
        loadLoadingPage(message: "正在准备 AirShare 后台服务…")

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            let result: Result<URL, Error> = Result { try self.manager.installAndStart() }
            DispatchQueue.main.async {
                self.installInProgress = false
                switch result {
                case .success:
                    self.startPollingForBackend()
                case .failure(let error):
                    self.showInstallFailure(error)
                }
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        // Menu-bar first: opening/reopening the accessory app must not create a
        // main window. Device selection/settings explicitly show it.
        return true
    }

    // MARK: Window

    private func buildWindow() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        // The native window is the working surface, not a marketing page.
        // Inject the shell class before the document starts so there is no flash.
        let controller = WKUserContentController()
        let shellScript = """
        (function () {
          function applyNativeShell() {
            try {
              if (document.documentElement) {
                document.documentElement.classList.add('native-shell', 'mac-shell', 'native-receive');
              }
            } catch (_) {}
          }
          applyNativeShell();
          document.addEventListener('DOMContentLoaded', applyNativeShell);
        })();
        """
        controller.addUserScript(WKUserScript(
            source: shellScript,
            injectionTime: .atDocumentStart,
            forMainFrameOnly: true
        ))
        controller.add(self, name: "nativeShell")
        configuration.userContentController = controller
        let initialFrame = NSRect(x: 0, y: 0, width: 640, height: 540)
        window = NSWindow(
            contentRect: initialFrame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = appName
        window.minSize = NSSize(width: 600, height: 420)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.setFrameAutosaveName("AirShareMainWindowSendOnlyV1")
        window.center()

        webView = WKWebView(frame: window.contentView?.bounds ?? initialFrame, configuration: configuration)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        window.contentView = webView
    }

    @objc private func showMainWindow(_ sender: Any?) {
        if window == nil { buildWindow() }
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(sender)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func loadLoadingPage(message: String) {
        let html = """
        <!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
        <style>
          html,body { margin:0; height:100%; background:#f4f0e6; color:#152a24;
            font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif; }
          body { display:grid; place-items:center; }
          .box { text-align:center; max-width:400px; padding:30px; }
          .spinner { width:32px;height:32px;border:3px solid rgba(21,42,36,.15);
            border-top-color:#e56540;border-radius:50%;margin:0 auto 20px;
            animation:spin 1s linear infinite; }
          h1 { font-family:"Iowan Old Style","Songti SC",serif; font-weight:500;
            font-size:32px; letter-spacing:-.03em; margin:0 0 8px; }
          p { color:#687970; font-size:13px; line-height:1.7; margin:0; }
          @keyframes spin { to { transform:rotate(360deg); } }
        </style></head><body><div class="box"><div class="spinner"></div>
        <h1>纸飞机</h1><p>\(message)</p></div></body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }

    private func loadErrorPage(_ message: String) {
        let escaped = message
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
        let html = """
        <!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
        <style>
          html,body { margin:0; height:100%; background:#f4f0e6; color:#152a24;
            font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif; }
          body { display:grid; place-items:center; }
          .box { max-width:460px; padding:34px; text-align:center; }
          h1 { font-family:"Iowan Old Style","Songti SC",serif; font-weight:500;
            font-size:30px; letter-spacing:-.03em; margin:0 0 12px; }
          p { color:#687970; font-size:13px; line-height:1.75; margin:0; }
          code { display:block; margin-top:16px; padding:10px 12px; background:#ece6da;
            border-radius:8px; color:#566960; font-size:11px; word-break:break-all; }
        </style></head><body><div class="box"><h1>后台服务没有启动</h1>
        <p>\(escaped)</p>
        <p style="margin-top:16px">请点应用菜单中的“重新启动后台服务”，或查看日志。</p>
        <code>\(manager.logsDir.path)</code>
        </div></body></html>
        """
        webView.loadHTMLString(html, baseURL: nil)
    }


    // MARK: Incoming request alerts

    private func startIncomingWatch() {
        guard incomingTimer == nil else { return }
        let timer = Timer(timeInterval: 2.0, repeats: true) { [weak self] _ in
            self?.checkIncoming()
        }
        RunLoop.main.add(timer, forMode: .common)
        incomingTimer = timer
        checkIncoming()
    }

    private func checkIncoming() {
        guard !incomingPollInFlight else { return }
        let base = manager.currentBaseURL()
        guard let probe = URL(string: "api/state", relativeTo: base) else { return }
        incomingPollInFlight = true
        var request = URLRequest(url: probe)
        request.timeoutInterval = 1.5
        request.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: request) { [weak self] data, response, _ in
            guard let self else { return }
            var fresh: [[String: Any]] = []
            var pendingIDs = Set<String>()
            var peers: [[String: Any]] = []
            var hiddenFlag = false
            var gotState = false
            if (response as? HTTPURLResponse)?.statusCode == 200, let data,
               let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                gotState = true
                if let list = object["peers"] as? [[String: Any]] {
                    peers = list.filter { ($0["online"] as? Bool) == true }
                }
                if let device = object["device"] as? [String: Any],
                   let hidden = device["hidden"] as? Bool {
                    hiddenFlag = hidden
                }
                if let incoming = object["incoming"] as? [[String: Any]] {
                    for item in incoming {
                        guard (item["status"] as? String) == "pending",
                              let id = item["id"] as? String, !id.isEmpty else { continue }
                        pendingIDs.insert(id)
                        if !self.alertedIncoming.contains(id) {
                            fresh.append(item)
                        }
                    }
                }
            }
            DispatchQueue.main.async {
                self.incomingPollInFlight = false
                if gotState {
                    self.onlinePeers = peers
                    if let active = self.activeSendPeerId,
                       !peers.contains(where: { ($0["id"] as? String) == active }) {
                        self.activeSendPeerId = nil
                        if self.window?.isVisible == true {
                            self.window?.orderOut(nil)
                        }
                    }
                    if self.deviceHidden != hiddenFlag {
                        self.deviceHidden = hiddenFlag
                        self.rebuildStatusMenu()
                        self.updateServiceLabels(running: self.manager.isServiceLoaded)
                    }
                }
                guard !fresh.isEmpty else { return }
                self.alertedIncoming.formUnion(pendingIDs)
                for item in fresh { self.enqueueIncoming(item) }
            }
        }.resume()
    }

    private func enqueueIncoming(_ transfer: [String: Any]) {
        incomingQueue.append(transfer)
        showNextIncomingIfNeeded()
    }

    private func showNextIncomingIfNeeded() {
        guard incomingPanel == nil, !incomingQueue.isEmpty else { return }
        let transfer = incomingQueue.removeFirst()
        let controller = IncomingPanelController(
            transfer: transfer,
            baseURL: manager.currentBaseURL(),
            downloadsURL: manager.downloadsDir
        ) { [weak self] in
            self?.incomingPanel = nil
            self?.showNextIncomingIfNeeded()
        }
        incomingPanel = controller
        controller.show()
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

    // MARK: Service readiness

    private func startPollingForBackend(attempt: Int = 0) {
        pollGeneration += 1
        let generation = pollGeneration
        pollForBackend(generation: generation, attempt: attempt)
    }

    private func pollForBackend(generation: Int, attempt: Int) {
        guard generation == pollGeneration else { return }
        let base = manager.currentBaseURL()
        guard let probe = URL(string: "api/public/info", relativeTo: base) else {
            retryPoll(generation: generation, attempt: attempt)
            return
        }
        var request = URLRequest(url: probe)
        request.timeoutInterval = 1.0
        request.cachePolicy = .reloadIgnoringLocalCacheData
        let task = URLSession.shared.dataTask(with: request) { [weak self] data, response, _ in
            guard let self else { return }
            let ok = (response as? HTTPURLResponse)?.statusCode == 200 && data != nil
            DispatchQueue.main.async {
                guard generation == self.pollGeneration else { return }
                if ok {
                    self.openBackendUI(base: base)
                } else {
                    self.retryPoll(generation: generation, attempt: attempt)
                }
            }
        }
        task.resume()
    }

    private func retryPoll(generation: Int, attempt: Int) {
        guard generation == pollGeneration else { return }
        if attempt >= 120 {
            loadErrorPage("后台进程没有在 30 秒内响应。")
            updateServiceLabels(running: false)
            showAlert(
                title: "纸飞机 后台服务未响应",
                message: "后台服务已经安装，但暂时没有响应。可以查看日志，或在菜单中重新启动服务。",
                buttons: ["好", "打开日志"],
                actions: [nil, { [weak self] in self?.openLogs(nil) }]
            )
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { [weak self] in
            self?.pollForBackend(generation: generation, attempt: attempt + 1)
        }
    }

    private func nativeAppURL(from base: URL) -> URL {
        var components = URLComponents(url: base, resolvingAgainstBaseURL: false)
        components?.queryItems = [URLQueryItem(name: "app", value: "1")]
        return components?.url ?? base
    }

    private func applyNativeShell() {
        webView.evaluateJavaScript(
            "document.documentElement.classList.add('native-shell', 'mac-shell', 'native-receive');",
            completionHandler: nil
        )
    }

    private func openBackendUI(base: URL) {
        let appURL = nativeAppURL(from: base)
        let target = appURL.absoluteString
        if loadedURLString != target {
            loadedURLString = target
            webView.load(URLRequest(url: appURL))
        } else {
            applyNativeShell()
        }
        window.title = appName
        updateServiceLabels(running: true)
        startIncomingWatch()
        applyPendingUIRequests()
    }

    private func restartWebViewAfterServiceRestart() {
        loadedURLString = nil
        loadLoadingPage(message: "正在重新启动后台服务…")
        startPollingForBackend()
    }

    private func updateServiceLabels(running: Bool) {
        statusLabel?.title = running ? "后台服务运行中" : "后台服务未就绪"
        if deviceHidden {
            serviceStatusLabel?.title = running ? "状态：运行中 · 隐身" : "状态：未响应 · 隐身"
        } else {
            serviceStatusLabel?.title = running ? "状态：运行中" : "状态：未响应"
        }
        statusItem?.button?.toolTip = deviceHidden
            ? "纸飞机 · 隐身中，别人看不到你"
            : (running ? "纸飞机 · 后台服务运行中" : "纸飞机 · 服务未就绪")
    }

    // MARK: Install errors

    private func showInstallFailure(_ error: Error) {
        loadErrorPage(error.localizedDescription)
        updateServiceLabels(running: false)
        showAlert(
            title: "无法安装 纸飞机 后台服务",
            message: error.localizedDescription,
            buttons: ["好", "打开日志"],
            actions: [nil, { [weak self] in self?.openLogs(nil) }]
        )
    }

    private func showAlert(title: String, message: String, buttons: [String], actions: [(() -> Void)?]) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = message
        alert.alertStyle = .warning
        for title in buttons { alert.addButton(withTitle: title) }
        let response = alert.runModal()
        let index = max(0, min(buttons.count - 1, Int(response.rawValue) - 1000))
        if index < actions.count, let action = actions[index] {
            action()
        }
    }

    // MARK: Menu bar

    private func buildStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        if let button = statusItem.button {
            if let image = NSImage(systemSymbolName: "paperplane.fill", accessibilityDescription: "纸飞机") {
                image.isTemplate = true
                button.image = image
            } else {
                button.title = "A"
            }
            button.toolTip = "纸飞机 · 后台服务运行中"
        }
        let menu = NSMenu()
        menu.delegate = self
        statusItem.menu = menu
        rebuildStatusMenu()
    }

    private func rebuildStatusMenu() {
        guard let menu = statusItem.menu else { return }
        menu.removeAllItems()

        serviceStatusLabel = NSMenuItem(title: "状态：检查中…", action: nil, keyEquivalent: "")
        serviceStatusLabel.isEnabled = false
        menu.addItem(serviceStatusLabel)

        let hiddenItem = NSMenuItem(title: "隐身", action: nil, keyEquivalent: "")
        let hiddenRow = NSView(frame: NSRect(x: 0, y: 0, width: 250, height: 32))
        let hiddenLabel = NSTextField(labelWithString: "隐身")
        hiddenLabel.font = .systemFont(ofSize: 13)
        hiddenLabel.textColor = .labelColor
        hiddenLabel.frame = NSRect(x: 12, y: 8, width: 150, height: 18)
        hiddenRow.addSubview(hiddenLabel)
        let hiddenSwitch = StealthSwitchView(frame: NSRect(x: 194, y: 3, width: 44, height: 26))
        hiddenSwitch.isOn = deviceHidden
        hiddenSwitch.target = self
        hiddenSwitch.action = #selector(toggleHiddenSwitch(_:))
        hiddenRow.addSubview(hiddenSwitch)
        hiddenItem.view = hiddenRow
        hiddenItem.isEnabled = true
        menu.addItem(hiddenItem)
        menu.addItem(.separator())

        let devicesHeader = NSMenuItem(title: "附近设备", action: nil, keyEquivalent: "")
        devicesHeader.isEnabled = false
        menu.addItem(devicesHeader)
        if onlinePeers.isEmpty {
            let empty = NSMenuItem(title: "未发现附近的 纸飞机 设备", action: nil, keyEquivalent: "")
            empty.isEnabled = false
            menu.addItem(empty)
        } else {
            for peer in onlinePeers {
                guard let id = peer["id"] as? String, !id.isEmpty else { continue }
                let name = (peer["name"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
                let title = (name?.isEmpty == false) ? name! : "附近的设备"
                let platform = peer["platform"] as? String ?? ""
                if platform.lowercased() == "tv" {
                    let control = NSMenuItem(
                        title: "打开电视控制：\(title)",
                        action: #selector(openTvControlFromMenu(_:)),
                        keyEquivalent: ""
                    )
                    control.target = self
                    control.representedObject = peer
                    control.toolTip = "Android TV 控制：截屏、录屏、安装 APK"
                    menu.addItem(control)
                    continue
                }
                let item = NSMenuItem(
                    title: "发送给 \(title)",
                    action: #selector(choosePeerFromMenu(_:)),
                    keyEquivalent: ""
                )
                item.target = self
                item.representedObject = id
                if !platform.isEmpty {
                    item.toolTip = platform
                }
                menu.addItem(item)
            }
        }
        menu.addItem(.separator())

        let openFolderItem = NSMenuItem(
            title: "打开接收文件夹",
            action: #selector(openDownloads(_:)),
            keyEquivalent: ""
        )
        openFolderItem.target = self
        menu.addItem(openFolderItem)

        let inviteItem = NSMenuItem(title: "手机互传…", action: #selector(openInviteFromMenu(_:)), keyEquivalent: "")
        inviteItem.target = self
        menu.addItem(inviteItem)

        let settingsItem = NSMenuItem(
            title: "设置…",
            action: #selector(openSettings(_:)),
            keyEquivalent: ","
        )
        settingsItem.target = self
        menu.addItem(settingsItem)
        menu.addItem(.separator())

        let quitItem = NSMenuItem(title: "退出 纸飞机", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quitItem.target = NSApp
        menu.addItem(quitItem)

        statusLabel = serviceStatusLabel
    }

    @objc private func toggleHiddenSwitch(_ sender: StealthSwitchView) {
        setHidden(sender.isOn, sender: sender)
    }

    private func setHidden(_ desired: Bool, sender: StealthSwitchView? = nil) {
        guard let url = URL(string: "api/visibility", relativeTo: manager.currentBaseURL()) else { return }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 6
        request.setValue("1", forHTTPHeaderField: "X-AirShare-Request")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["hidden": desired])
        URLSession.shared.dataTask(with: request) { [weak self] data, response, _ in
            guard let self else { return }
            let code = (response as? HTTPURLResponse)?.statusCode ?? 0
            var resultHidden = desired
            if (200...299).contains(code), let data,
               let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let value = object["hidden"] as? Bool {
                resultHidden = value
            }
            DispatchQueue.main.async {
                guard (200...299).contains(code) else {
                    sender?.isOn = self.deviceHidden
                    self.showAlert(
                        title: "无法切换隐身模式",
                        message: "后台服务暂时没有响应。请稍后重试，或重新启动服务。",
                        buttons: ["好"],
                        actions: [nil]
                    )
                    return
                }
                self.deviceHidden = resultHidden
                self.rebuildStatusMenu()
                self.updateServiceLabels(running: self.manager.isServiceLoaded)
            }
        }.resume()
    }

    func menuWillOpen(_ menu: NSMenu) {
        rebuildStatusMenu()
        updateServiceLabels(running: manager.isServiceLoaded)
    }

    // MARK: Main menu

    private func buildMainMenu() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu(title: appName)
        appMenuItem.submenu = appMenu

        let about = NSMenuItem(title: "关于 AirShare", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        about.target = NSApp
        appMenu.addItem(about)
        let appSettings = NSMenuItem(title: "设置…", action: #selector(openSettings(_:)), keyEquivalent: ",")
        appSettings.target = self
        appMenu.addItem(appSettings)
        appMenu.addItem(.separator())

        let hide = NSMenuItem(title: "隐藏 AirShare", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        hide.target = NSApp
        appMenu.addItem(hide)
        let hideOthers = NSMenuItem(title: "隐藏其他", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        hideOthers.target = NSApp
        appMenu.addItem(hideOthers)
        let showAll = NSMenuItem(title: "显示全部", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        showAll.target = NSApp
        appMenu.addItem(showAll)
        appMenu.addItem(.separator())

        let quit = NSMenuItem(title: "退出 纸飞机", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        quit.target = NSApp
        appMenu.addItem(quit)

        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "编辑")
        editMenuItem.submenu = editMenu
        let undo = NSMenuItem(title: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(undo)
        let redo = NSMenuItem(title: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(redo)
        editMenu.addItem(.separator())
        editMenu.addItem(NSMenuItem(title: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x"))
        editMenu.addItem(NSMenuItem(title: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c"))
        editMenu.addItem(NSMenuItem(title: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v"))
        editMenu.addItem(NSMenuItem(title: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a"))

        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "显示")
        viewMenuItem.submenu = viewMenu
        let reload = NSMenuItem(title: "重新载入页面", action: #selector(reloadPage(_:)), keyEquivalent: "r")
        reload.target = self
        viewMenu.addItem(reload)

        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "窗口")
        windowMenuItem.submenu = windowMenu
        let minimize = NSMenuItem(title: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        minimize.target = nil
        windowMenu.addItem(minimize)
        let close = NSMenuItem(title: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        close.target = nil
        windowMenu.addItem(close)
        NSApp.windowsMenu = windowMenu

        NSApp.mainMenu = mainMenu
    }



    // MARK: WKUIDelegate

    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = !parameters.allowsDirectories
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canCreateDirectories = false
        if parameters.allowsDirectories {
            panel.prompt = "选择文件夹"
            panel.message = "选择要发送的文件夹"
        } else {
            panel.prompt = "选择"
            panel.message = "选择要发送的文件"
        }
        panel.begin { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    // MARK: Native shell actions

    private func enterUtilityWindowChrome(movableByBackground: Bool = true) {
        guard let window else { return }
        if utilityWindowChrome { return }
        utilityWindowChrome = true
        window.styleMask.insert(.fullSizeContentView)
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.standardWindowButton(.closeButton)?.isHidden = true
        window.standardWindowButton(.miniaturizeButton)?.isHidden = true
        window.standardWindowButton(.zoomButton)?.isHidden = true
        // Background window dragging can swallow an external Finder drag
        // before WKWebView receives usable File objects. The send sheet is
        // therefore chromeless but not movable by dragging arbitrary content.
        window.isMovableByWindowBackground = movableByBackground
    }

    private func leaveUtilityWindowChrome() {
        guard let window else { return }
        if !utilityWindowChrome { return }
        utilityWindowChrome = false
        window.styleMask.remove(.fullSizeContentView)
        window.titlebarAppearsTransparent = false
        window.titleVisibility = .visible
        window.standardWindowButton(.closeButton)?.isHidden = false
        window.standardWindowButton(.miniaturizeButton)?.isHidden = false
        window.standardWindowButton(.zoomButton)?.isHidden = false
        window.isMovableByWindowBackground = false
    }

    private func showUtilityWindow(title: String, size: NSSize) {
        activeSendPeerId = nil
        guard let window else { return }
        window.title = title
        window.setContentSize(size)
        window.center()
        showMainWindow(nil)
    }

    @objc private func openTvControlFromMenu(_ sender: NSMenuItem) {
        guard let peer = sender.representedObject as? [String: Any],
              let address = peer["address"] as? String, !address.isEmpty else { return }
        let port = (peer["port"] as? Int) ?? 47825
        guard let url = URL(string: "http://\(address):\(port)/") else { return }
        NSWorkspace.shared.open(url)
    }

    @objc private func choosePeerFromMenu(_ sender: NSMenuItem) {
        guard let peerId = sender.representedObject as? String, !peerId.isEmpty else { return }
        activeSendPeerId = peerId
        pendingOpenSettings = false
        pendingOpenInvite = false
        pendingPrepareSendWindow = true
        leaveUtilityWindowChrome()
        window?.title = appName
        window?.setContentSize(NSSize(width: 640, height: 400))
        window?.center()
        showMainWindow(nil)
        pendingPeerSelection = peerId
        applyPendingUIRequests()
    }

    @objc private func openSettings(_ sender: Any?) {
        showUtilityWindow(title: "设置", size: NSSize(width: 680, height: 760))
        pendingOpenSettings = true
        applyPendingUIRequests()
    }

    @objc private func openInviteFromMenu(_ sender: Any?) {
        showUtilityWindow(title: "手机互传", size: NSSize(width: 760, height: 720))
        pendingOpenInvite = true
        applyPendingUIRequests()
    }

    private func applyPendingUIRequests() {
        guard loadedURLString != nil else { return }
        if pendingPrepareSendWindow {
            pendingPrepareSendWindow = false
            webView.evaluateJavaScript(
                "window.__airsharePrepareSendWindow && window.__airsharePrepareSendWindow();",
                completionHandler: nil
            )
        }
        if activeSendPeerId != nil {
            enterUtilityWindowChrome(movableByBackground: false)
            window?.makeFirstResponder(webView)
        }
        if let peerId = pendingPeerSelection {
            pendingPeerSelection = nil
            let escaped = peerId
                .replacingOccurrences(of: "\\", with: "\\\\")
                .replacingOccurrences(of: "'", with: "\\'")
            webView.evaluateJavaScript(
                "window.__airshareSelectPeer && window.__airshareSelectPeer('\(escaped)');",
                completionHandler: nil
            )
        }
        if pendingOpenSettings {
            pendingOpenSettings = false
            webView.evaluateJavaScript(
                "window.__airshareOpenUtility && window.__airshareOpenUtility('settings');",
                completionHandler: nil
            )
        }
        if pendingOpenInvite {
            pendingOpenInvite = false
            webView.evaluateJavaScript(
                "window.__airshareOpenUtility && window.__airshareOpenUtility('invite');",
                completionHandler: nil
            )
        }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "nativeShell",
              let body = message.body as? [String: Any],
              let action = body["action"] as? String else { return }
        switch action {
        case "chooseDownloadsFolder":
            changeDownloadsFolder(nil)
        case "utilityOpened":
            enterUtilityWindowChrome(movableByBackground: true)
        case "dropDebug":
            let summary = (body["summary"] as? String) ?? ""
            try? FileManager.default.createDirectory(at: manager.logsDir, withIntermediateDirectories: true)
            let log = manager.logsDir.appendingPathComponent("drop.log")
            if let handle = try? FileHandle(forWritingTo: log) {
                handle.seekToEndOfFile()
                handle.write(Data(("[\(Date())] " + summary + "\n").utf8))
                handle.closeFile()
            } else {
                try? ("[\(Date())] " + summary + "\n").write(to: log, atomically: true, encoding: .utf8)
            }
        case "openDonate":
            openDonate(nil)
        case "openLogs":
            openLogs(nil)
        case "reinstallService":
            reinstallServiceFromSettings()
        case "uninstallService":
            uninstallService(nil)
        case "closeWindow":
            leaveUtilityWindowChrome()
            window?.orderOut(nil)
        case "modalClosed":
            documentUtilityModeEnded()
            if activeSendPeerId == nil, window?.isVisible == true {
                window?.orderOut(nil)
            }
        default:
            break
        }
    }

    @objc private func changeDownloadsFolder(_ sender: Any?) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        panel.directoryURL = manager.downloadsDir
        panel.prompt = "选择"
        panel.message = "选择 AirShare 接收文件的保存文件夹"
        guard panel.runModal() == .OK, let picked = panel.url else { return }

        let target = picked.standardizedFileURL
        if target.path == manager.downloadsDir.standardizedFileURL.path {
            showAlert(
                title: "接收文件夹没有改变",
                message: target.path,
                buttons: ["好"],
                actions: [nil]
            )
            return
        }

        do {
            try FileManager.default.createDirectory(at: target, withIntermediateDirectories: true)
            var isDirectory: ObjCBool = false
            guard FileManager.default.fileExists(atPath: target.path, isDirectory: &isDirectory),
                  isDirectory.boolValue else {
                throw NSError(domain: "AirShare", code: 1, userInfo: [
                    NSLocalizedDescriptionKey: "所选位置不是文件夹。"
                ])
            }
            guard FileManager.default.isWritableFile(atPath: target.path) else {
                throw NSError(domain: "AirShare", code: 2, userInfo: [
                    NSLocalizedDescriptionKey: "这个文件夹当前不可写，请选择其他位置。"
                ])
            }
            UserDefaults.standard.set(target.path, forKey: ServiceManager.downloadsDefaultsKey)
        } catch {
            showAlert(
                title: "无法使用这个文件夹",
                message: error.localizedDescription,
                buttons: ["好"],
                actions: [nil]
            )
            return
        }

        showMainWindow(nil)
        loadedURLString = nil
        loadLoadingPage(message: "正在应用新的接收文件夹…")
        updateServiceLabels(running: false)
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            let result: Result<URL, Error> = Result { try self.manager.installAndStart() }
            DispatchQueue.main.async {
                switch result {
                case .success:
                    self.startPollingForBackend()
                    self.showAlert(
                        title: "接收文件夹已更新",
                        message: """
                        新收到的文件将保存到：
                        \(target.path)

                        已经收到的文件不会被移动。后台服务已经重启以应用这个设置。
                        """,
                        buttons: ["好", "打开文件夹"],
                        actions: [nil, { self.openDownloads(nil) }]
                    )
                case .failure(let error):
                    self.showInstallFailure(error)
                }
            }
        }
    }

    // MARK: Menu actions

    @objc private func reloadPage(_ sender: Any?) {
        if loadedURLString == nil {
            restartWebViewAfterServiceRestart()
        } else {
            webView.reload()
        }
    }

    @objc private func openDownloads(_ sender: Any?) {
        do {
            try FileManager.default.createDirectory(at: manager.downloadsDir, withIntermediateDirectories: true)
        } catch {
            // The folder can still be opened if it already exists.
        }
        NSWorkspace.shared.open(manager.downloadsDir)
    }

    @objc private func openDonate(_ sender: Any?) {
        if let existing = donateWindow {
            existing.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }

        let panel = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 420, height: 590),
            styleMask: [.titled, .closable],
            backing: .buffered,
            defer: false
        )
        panel.title = "支持纸飞机"
        panel.isReleasedWhenClosed = false
        panel.center()

        let content = NSView(frame: NSRect(x: 0, y: 0, width: 420, height: 590))
        let title = NSTextField(labelWithString: "如果纸飞机帮到了你")
        title.frame = NSRect(x: 30, y: 548, width: 360, height: 24)
        title.font = NSFont.systemFont(ofSize: 17, weight: .semibold)
        title.alignment = .center
        title.textColor = NSColor(calibratedRed: 0.08, green: 0.16, blue: 0.14, alpha: 1)
        content.addSubview(title)

        let subtitle = NSTextField(labelWithString: "可以请作者喝杯咖啡，感谢支持")
        subtitle.frame = NSRect(x: 30, y: 520, width: 360, height: 20)
        subtitle.font = NSFont.systemFont(ofSize: 12)
        subtitle.alignment = .center
        subtitle.textColor = .secondaryLabelColor
        content.addSubview(subtitle)

        let imageView = NSImageView(frame: NSRect(x: 40, y: 168, width: 340, height: 340))
        imageView.imageScaling = .scaleProportionallyUpOrDown
        imageView.wantsLayer = true
        imageView.layer?.cornerRadius = 16
        imageView.layer?.masksToBounds = true
        if let resource = Bundle.main.resourceURL?.appendingPathComponent("donate.jpg") {
            imageView.image = NSImage(contentsOf: resource)
        }
        content.addSubview(imageView)

        let note = NSTextField(labelWithString: "赞赏完全自愿，不影响任何功能。")
        note.frame = NSRect(x: 30, y: 122, width: 360, height: 18)
        note.font = NSFont.systemFont(ofSize: 11)
        note.alignment = .center
        note.textColor = .tertiaryLabelColor
        content.addSubview(note)

        let close = NSButton(title: "关闭", target: self, action: #selector(closeDonate(_:)))
        close.frame = NSRect(x: 160, y: 52, width: 100, height: 30)
        close.bezelStyle = .rounded
        content.addSubview(close)

        panel.contentView = content
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        donateWindow = panel
    }

    @objc private func closeDonate(_ sender: Any?) {
        donateWindow?.close()
        donateWindow = nil
    }

    @objc private func openLogs(_ sender: Any?) {
        NSWorkspace.shared.open(manager.logsDir)
    }

    @objc private func restartService(_ sender: Any?) {
        loadedURLString = nil
        loadLoadingPage(message: "正在重新启动后台服务…")
        updateServiceLabels(running: false)
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            let result: Result<Void, Error> = Result { try self.manager.restartService() }
            DispatchQueue.main.async {
                switch result {
                case .success:
                    self.startPollingForBackend()
                case .failure(let error):
                    self.showInstallFailure(error)
                }
            }
        }
    }

    private func reinstallServiceFromSettings() {
        loadedURLString = nil
        loadLoadingPage(message: "正在重新安装后台服务…")
        updateServiceLabels(running: false)
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            let result: Result<Void, Error> = Result {
                self.manager.uninstallService()
                _ = try self.manager.installAndStart()
            }
            DispatchQueue.main.async {
                switch result {
                case .success:
                    self.startPollingForBackend()
                case .failure(let error):
                    self.showInstallFailure(error)
                }
            }
        }
    }

    @objc private func uninstallService(_ sender: Any?) {
        let alert = NSAlert()
        alert.messageText = "卸载 AirShare 后台服务？"
        alert.informativeText = """
        后台服务将停止，并从登录启动项中移除。接收到的文件、历史记录和下载文件夹会保留。

        已安装的 纸飞机.app 不会自动删除，可以把它移到废纸篓。
        """
        alert.alertStyle = .warning
        alert.addButton(withTitle: "卸载后台服务")
        alert.addButton(withTitle: "取消")
        if alert.runModal() == .alertFirstButtonReturn {
            manager.uninstallService()
            NSApp.terminate(nil)
        }
    }

    // MARK: WKWebView navigation

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }
        if url.scheme == "about" || url.scheme == "data" || url.scheme == "blob" {
            decisionHandler(.allow)
            return
        }
        if url.host == "127.0.0.1" || url.host == "localhost" {
            decisionHandler(.allow)
            return
        }
        if navigationAction.navigationType == .linkActivated {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        applyNativeShell()
        guard loadedURLString != nil else { return }
        applyPendingUIRequests()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let nsError = error as NSError
        if !installInProgress && nsError.code != NSURLErrorCancelled {
            updateServiceLabels(running: false)
        }
    }

    private func documentUtilityModeEnded() {
        leaveUtilityWindowChrome()
        window?.title = appName
    }

    func windowWillClose(_ notification: Notification) {
        leaveUtilityWindowChrome()
        activeSendPeerId = nil
        // The menu bar item and the background service stay available.
    }
}

// MARK: - Entry point

@main
struct AirShareMain {
    static func main() {
        let args = CommandLine.arguments
        let manager = ServiceManager()

        if args.contains("--install-only") {
            do {
                let url = try manager.installAndStart()
                print("AirShare backend installed and started at \(url.absoluteString)")
                exit(0)
            } catch {
                let message = "AirShare install failed: \(error.localizedDescription)\n"
                FileHandle.standardError.write(Data(message.utf8))
                exit(1)
            }
        }

        if args.contains("--uninstall") {
            manager.uninstallService()
            print("AirShare backend service uninstalled")
            exit(0)
        }

        if args.contains("--status") {
            print("installed=\(FileManager.default.fileExists(atPath: manager.launchAgentPath.path))")
            print("loaded=\(manager.isServiceLoaded)")
            print("url=\(manager.currentBaseURL().absoluteString)")
            exit(0)
        }

        let application = NSApplication.shared
        let delegate = AppDelegate()
        application.delegate = delegate
        application.setActivationPolicy(.accessory)
        application.run()
    }
}
