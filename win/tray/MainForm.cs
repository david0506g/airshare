using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Media;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace AirShareTray
{
    internal sealed class MainForm : Form
    {
        private sealed record PeerMenuEntry(string Id, string Name, string Platform);

        private const string AppTitle = "AirShare";
        private readonly bool _startHidden;
        private readonly WebView2 _webView;
        private readonly NotifyIcon _notifyIcon;
        private readonly ContextMenuStrip _trayMenu;
        private readonly ToolStripMenuItem _statusMenuItem;
        private readonly ToolStripMenuItem _hiddenMenuItem;
        private readonly ToolStripMenuItem _devicesHeader;
        private readonly List<ToolStripMenuItem> _deviceMenuItems = new();
        private readonly System.Windows.Forms.Timer _healthTimer;
        private readonly System.Windows.Forms.Timer _incomingTimer;
        private readonly HashSet<string> _alertedIncoming = new(StringComparer.Ordinal);
        private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(1.2) };
        private readonly string _dataDir;
        private readonly string _downloadsDir;
        private readonly string _settingsPath;
        private readonly string _logPath;
        private readonly EventWaitHandle _activateEvent;
        private bool _quitting;
        private bool _webViewReady;
        private bool _initialConnectDone;
        private bool _serviceOnline;
        private bool _closeHintShown;
        private bool _incomingPollBusy;
        private bool _webViewInitializing;
        private bool _hidden;
        private IncomingDialog? _incomingDialog;
        private List<PeerMenuEntry> _onlinePeers = new();
        private string? _pendingPeerId;
        private string? _activeSendPeerId;
        private string _baseUrl = "http://127.0.0.1:47824/";
        private string _lastNavigatedUrl = "";

        public MainForm(string[] args)
        {
            _startHidden = true;

            var programData = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
            _dataDir = Path.Combine(programData, "AirShare");
            var publicDir = Environment.GetEnvironmentVariable("PUBLIC") ?? @"C:\Users\Public";
            _downloadsDir = Path.Combine(publicDir, "AirShare");
            _settingsPath = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "AirShare",
                "tray-settings.json");
            _logPath = Path.Combine(_dataDir, "airshare.log");

            Text = AppTitle;
            ClientSize = new Size(640, 540);
            MinimumSize = new Size(620, 500);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(244, 240, 230);
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath) ?? SystemIcons.Application;
            ShowInTaskbar = true;
            try { _activateEvent = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\AirShareTray.Activate"); }
            catch { _activateEvent = new EventWaitHandle(false, EventResetMode.AutoReset); }

            _webView = new WebView2 { Dock = DockStyle.Fill };
            Controls.Add(_webView);

            _notifyIcon = new NotifyIcon
            {
                Icon = Icon,
                Text = "AirShare 文件传输",
                Visible = true
            };
            _trayMenu = new ContextMenuStrip();
            _statusMenuItem = new ToolStripMenuItem("后台服务：正在连接…") { Enabled = false };
            _trayMenu.Items.Add(_statusMenuItem);
            _hiddenMenuItem = new ToolStripMenuItem("隐身");
            _hiddenMenuItem.Click += async (_, _) => await ToggleHiddenAsync();
            _trayMenu.Items.Add(_hiddenMenuItem);
            _trayMenu.Items.Add(new ToolStripSeparator());
            _devicesHeader = new ToolStripMenuItem("附近设备") { Enabled = false };
            _trayMenu.Items.Add(_devicesHeader);
            _trayMenu.Items.Add(new ToolStripSeparator());
            var settingsItem = new ToolStripMenuItem("设置…");
            settingsItem.Click += async (_, _) => await OpenWebModalFromTray("#settings-btn");
            _trayMenu.Items.Add(settingsItem);
            var inviteItem = new ToolStripMenuItem("手机扫码…");
            inviteItem.Click += async (_, _) => await OpenWebModalFromTray("#invite-btn");
            _trayMenu.Items.Add(inviteItem);
            _trayMenu.Items.Add(new ToolStripSeparator());
            _trayMenu.Items.Add(new ToolStripMenuItem("退出托盘（后台服务继续运行）", null, (_, _) => QuitTray()));
            RebuildDeviceMenu();
            _notifyIcon.ContextMenuStrip = _trayMenu;

            _healthTimer = new System.Windows.Forms.Timer { Interval = 5000 };
            _healthTimer.Tick += async (_, _) => await CheckHealthAsync();
            _healthTimer.Start();

            _incomingTimer = new System.Windows.Forms.Timer { Interval = 1800 };
            _incomingTimer.Tick += async (_, _) => await CheckIncomingAsync();
            _incomingTimer.Start();

            FormClosing += OnFormClosing;
            Resize += OnResize;
            Shown += async (_, _) =>
            {
                EnsureInitialAutoStart();
                if (_startHidden)
                {
                    BeginInvoke(new Action(() => HideToTray(showHint: false)));
                }
                await InitializeWebViewAsync();
            };

            ThreadPool.RegisterWaitForSingleObject(
                _activateEvent,
                (_, timedOut) =>
                {
                    if (!timedOut && !IsDisposed)
                    {
                        try { BeginInvoke(new Action(async () => await OpenWebModalFromTray("#settings-btn"))); } catch { }
                    }
                },
                null,
                Timeout.Infinite,
                false);
        }

        private void LogWebViewInfo(string message)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_logPath)!);
                File.AppendAllText(_logPath, $"[{DateTime.Now:O}] {message}\n");
            }
            catch { }
        }

        private void LogWebViewFailure(string context, Exception error)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_logPath)!);
                File.AppendAllText(_logPath, $"[{DateTime.Now:O}] WebView2 {context} failed: {error}\n");
            }
            catch { }
        }

        private async Task InitializeWebViewAsync()
        {
            if (_webViewReady || _webViewInitializing) return;
            _webViewInitializing = true;
            try
            {
                string? webViewVersion = null;
                try
                {
                    webViewVersion = CoreWebView2Environment.GetAvailableBrowserVersionString();
                }
                catch (Exception ex)
                {
                    LogWebViewFailure("GetAvailableBrowserVersionString", ex);
                }
                if (string.IsNullOrWhiteSpace(webViewVersion))
                {
                    ShowErrorPage(
                        "未找到 Microsoft Edge WebView2 Runtime。AirShare 的界面需要它。\n\n" +
                        "请安装 WebView2 Runtime 后重新打开 AirShare：\n" +
                        "https://go.microsoft.com/fwlink/p/?LinkId=2124703\n\n" +
                        "也可以重新运行 AirShare 安装程序自动安装。");
                    return;
                }
                LogWebViewInfo($"WebView2 Runtime {webViewVersion}");

                var webViewData = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "AirShare", "WebView2");
                Directory.CreateDirectory(webViewData);
                var environment = await CoreWebView2Environment.CreateAsync(null, webViewData);
                await _webView.EnsureCoreWebView2Async(environment);
                _webViewReady = true;
                _webView.CoreWebView2.WebMessageReceived += (_, e) => HandleWebMessage(e.WebMessageAsJson);
                _webView.CoreWebView2.Settings.IsStatusBarEnabled = false;
                _webView.CoreWebView2.Settings.AreDevToolsEnabled = false;
                _webView.CoreWebView2.Settings.AreDefaultContextMenusEnabled = true;
                _webView.CoreWebView2.NewWindowRequested += (_, e) =>
                {
                    e.Handled = true;
                    OpenExternal(e.Uri);
                };
                _webView.CoreWebView2.NavigationStarting += (_, e) =>
                {
                    if (!IsLocalUri(e.Uri))
                    {
                        e.Cancel = true;
                        OpenExternal(e.Uri);
                    }
                };
                _webView.CoreWebView2.ProcessFailed += (_, _) =>
                {
                    _webViewReady = false;
                    SetStatus("后台服务：界面已断开，正在恢复…", false);
                    BeginInvoke(new Action(async () => await InitializeWebViewAsync()));
                };
                await CheckHealthAsync(force: true);
                if (!_serviceOnline)
                {
                    ShowConnectingPage();
                    await ConnectUntilReadyAsync(40);
                }
            }
            catch (WebView2RuntimeNotFoundException ex)
            {
                LogWebViewFailure("EnsureCoreWebView2Async", ex);
                ShowErrorPage(
                    "未找到 Microsoft Edge WebView2 Runtime。请重新运行 AirShare 安装程序自动安装，或手动安装后重试：\n" +
                    "https://go.microsoft.com/fwlink/p/?LinkId=2124703");
            }
            catch (Exception ex)
            {
                LogWebViewFailure("InitializeWebViewAsync", ex);
                ShowErrorPage(
                    "界面引擎初始化失败：" + ex.Message + "\n\n" +
                    "详细错误已写入后台日志。若提示缺少 WebView2，请安装后重试：\n" +
                    "https://go.microsoft.com/fwlink/p/?LinkId=2124703");
            }
            finally
            {
                _webViewInitializing = false;
            }
        }

        private async Task ConnectUntilReadyAsync(int attempts)
        {
            for (int i = 0; i < attempts; i++)
            {
                if (await CheckHealthAsync(force: true))
                {
                    NavigateToApp();
                    return;
                }
                await Task.Delay(500);
            }
            ShowErrorPage("后台服务没有在 20 秒内响应。它可能仍在启动，或服务安装失败。请查看日志，或重新运行安装程序。");
        }

        private async Task<bool> CheckHealthAsync(bool force = false)
        {
            try
            {
                var ports = new System.Collections.Generic.List<int>();
                var runtimeFile = Path.Combine(_dataDir, "runtime.json");
                if (File.Exists(runtimeFile))
                {
                    try
                    {
                        using var document = JsonDocument.Parse(await File.ReadAllTextAsync(runtimeFile));
                        if (document.RootElement.TryGetProperty("port", out var portElement) && portElement.TryGetInt32(out var port) && port > 0)
                        {
                            ports.Add(port);
                        }
                    }
                    catch { }
                }
                if (!ports.Contains(47824)) ports.Add(47824);

                foreach (var port in ports)
                {
                    try
                    {
                        using var response = await _http.GetAsync($"http://127.0.0.1:{port}/api/public/info");
                        if (!response.IsSuccessStatusCode) continue;
                        var body = await response.Content.ReadAsStringAsync();
                        using var json = JsonDocument.Parse(body);
                        if (!json.RootElement.TryGetProperty("app", out var app) || app.GetString() != "AirShare") continue;
                        var newBase = $"http://127.0.0.1:{port}/";
                        var changed = newBase != _baseUrl;
                        _baseUrl = newBase;
                        _serviceOnline = true;
                        SetStatus("后台服务：运行中", true);
                        if (_webViewReady && (!_initialConnectDone || changed || force))
                        {
                            NavigateToApp();
                        }
                        return true;
                    }
                    catch { }
                }
            }
            catch { }

            _serviceOnline = false;
            SetStatus("后台服务：未连接", false);
            return false;
        }


        private async Task CheckIncomingAsync()
        {
            if (!_serviceOnline || _incomingPollBusy || _quitting || _incomingDialog != null) return;
            _incomingPollBusy = true;
            try
            {
                using var response = await _http.GetAsync(_baseUrl + "api/state");
                if (!response.IsSuccessStatusCode) return;
                using var document = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
                if (document.RootElement.TryGetProperty("device", out var device) &&
                    device.TryGetProperty("hidden", out var hiddenElement) &&
                    (hiddenElement.ValueKind == JsonValueKind.True || hiddenElement.ValueKind == JsonValueKind.False))
                {
                    var hidden = hiddenElement.GetBoolean();
                    if (IsHandleCreated && !IsDisposed)
                    {
                        BeginInvoke(new Action(() => UpdateHiddenState(hidden)));
                    }
                }
                var peers = new List<PeerMenuEntry>();
                if (document.RootElement.TryGetProperty("peers", out var peersElement) &&
                    peersElement.ValueKind == JsonValueKind.Array)
                {
                    foreach (var peer in peersElement.EnumerateArray())
                    {
                        if (!peer.TryGetProperty("online", out var online) || online.ValueKind != JsonValueKind.True)
                            continue;
                        if (!peer.TryGetProperty("id", out var idElement)) continue;
                        var id = idElement.GetString();
                        if (string.IsNullOrWhiteSpace(id)) continue;
                        var name = peer.TryGetProperty("name", out var nameElement)
                            ? (nameElement.GetString() ?? "附近的设备")
                            : "附近的设备";
                        var platform = peer.TryGetProperty("platform", out var platformElement)
                            ? (platformElement.GetString() ?? "")
                            : "";
                        peers.Add(new PeerMenuEntry(id, name, platform));
                    }
                }
                if (IsHandleCreated && !IsDisposed)
                {
                    BeginInvoke(new Action(() => UpdateOnlinePeers(peers)));
                }
                if (!document.RootElement.TryGetProperty("incoming", out var incoming) ||
                    incoming.ValueKind != JsonValueKind.Array)
                {
                    return;
                }

                JsonElement? next = null;
                string? nextId = null;
                foreach (var item in incoming.EnumerateArray())
                {
                    if (!item.TryGetProperty("status", out var status) || status.GetString() != "pending") continue;
                    if (!item.TryGetProperty("id", out var idElement)) continue;
                    var id = idElement.GetString();
                    if (string.IsNullOrWhiteSpace(id) || _alertedIncoming.Contains(id)) continue;
                    next = item.Clone();
                    nextId = id;
                    break;
                }
                if (nextId is not null && next is not null && !IsDisposed && IsHandleCreated)
                {
                    _alertedIncoming.Add(nextId);
                    BeginInvoke(new Action(() => ShowIncomingDialog(nextId, next.Value)));
                }
            }
            catch
            {
                // The health timer owns connection recovery.
            }
            finally
            {
                _incomingPollBusy = false;
            }
        }

        private void UpdateOnlinePeers(List<PeerMenuEntry> peers)
        {
            var activeGone = !string.IsNullOrEmpty(_activeSendPeerId) &&
                !peers.Any((peer) => string.Equals(peer.Id, _activeSendPeerId, StringComparison.Ordinal));
            if (!activeGone && peers.SequenceEqual(_onlinePeers)) return;
            _onlinePeers = peers;
            if (!_trayMenu.Visible) RebuildDeviceMenu();
            if (activeGone)
            {
                _activeSendPeerId = null;
                if (Visible) HideToTray(showHint: false);
            }
        }

        private void RebuildDeviceMenu()
        {
            if (_trayMenu.Visible) return;
            foreach (var item in _deviceMenuItems)
            {
                _trayMenu.Items.Remove(item);
                item.Dispose();
            }
            _deviceMenuItems.Clear();

            var headerIndex = _trayMenu.Items.IndexOf(_devicesHeader);
            if (headerIndex < 0) return;
            var insertAt = headerIndex + 1;
            if (_onlinePeers.Count == 0)
            {
                var empty = new ToolStripMenuItem("未发现附近的 AirShare 设备") { Enabled = false };
                _trayMenu.Items.Insert(insertAt, empty);
                _deviceMenuItems.Add(empty);
                return;
            }
            foreach (var peer in _onlinePeers)
            {
                var item = new ToolStripMenuItem($"发送给 {peer.Name}")
                {
                    Tag = peer.Id,
                    ToolTipText = peer.Platform
                };
                item.Click += (_, _) => OpenPeerFromTray(peer.Id);
                _trayMenu.Items.Insert(insertAt++, item);
                _deviceMenuItems.Add(item);
            }
        }

        private async void OpenPeerFromTray(string peerId)
        {
            _activeSendPeerId = peerId;
            _pendingPeerId = peerId;
            ShowAirShare();
            await ApplyPendingPeerSelectionAsync();
        }

        private async Task ApplyPendingPeerSelectionAsync()
        {
            for (var attempt = 0; attempt < 12 && !string.IsNullOrEmpty(_pendingPeerId); attempt++)
            {
                if (_webViewReady && _webView.CoreWebView2 is not null)
                {
                    try
                    {
                        await _webView.CoreWebView2.ExecuteScriptAsync(
                            "window.__airshareRefresh && window.__airshareRefresh()");
                        await Task.Delay(300);
                        if (string.IsNullOrEmpty(_pendingPeerId)) break;
                        var peerId = _pendingPeerId;
                        var result = await _webView.CoreWebView2.ExecuteScriptAsync(
                            "window.__airshareSelectPeer ? window.__airshareSelectPeer(" +
                            JsonSerializer.Serialize(peerId) + ") : false");
                        if (string.Equals(result, "true", StringComparison.OrdinalIgnoreCase))
                        {
                            _pendingPeerId = null;
                            break;
                        }
                    }
                    catch
                    {
                        // The WebView may still be navigating; retry.
                    }
                }
                await Task.Delay(350);
            }
        }

        private async Task OpenWebModalFromTray(string selector)
        {
            _activeSendPeerId = null;
            ShowAirShare();
            for (var i = 0; i < 12 && !_webViewReady; i++)
            {
                await Task.Delay(200);
            }
            if (!_webViewReady) return;
            try
            {
                await _webView.CoreWebView2.ExecuteScriptAsync(
                    $"document.querySelector({JsonSerializer.Serialize(selector)})?.click()");
            }
            catch
            {
                // The WebView may still be navigating; the next try is user-driven.
            }
        }

        private void HandleWebMessage(string raw)
        {
            try
            {
                using var document = JsonDocument.Parse(raw);
                var root = document.RootElement;
                if (!root.TryGetProperty("action", out var actionElement)) return;
                var action = actionElement.GetString() ?? "";
                switch (action)
                {
                    case "openDownloads":
                        OpenReceivedFolder();
                        break;
                    case "openLogs":
                        OpenLog();
                        break;
                    case "getAutoStart":
                        PostAutoStartState();
                        break;
                    case "setAutoStart":
                        if (root.TryGetProperty("enabled", out var enabledElement) &&
                            (enabledElement.ValueKind == JsonValueKind.True || enabledElement.ValueKind == JsonValueKind.False))
                        {
                            SetAutoStart(enabledElement.GetBoolean());
                            PostAutoStartState();
                        }
                        break;
                    case "modalClosed":
                    case "closeWindow":
                        if (Visible) HideToTray(showHint: false);
                        break;
                }
            }
            catch
            {
                // Ignore malformed native messages.
            }
        }

        private void PostAutoStartState()
        {
            if (!_webViewReady || _webView.CoreWebView2 is null) return;
            try
            {
                _webView.CoreWebView2.PostWebMessageAsJson(
                    JsonSerializer.Serialize(new { type = "autoStart", value = ReadAutoStart() }));
            }
            catch
            {
                // WebView may be navigating.
            }
        }

        private void UpdateHiddenState(bool hidden)
        {
            _hidden = hidden;
            _hiddenMenuItem.Checked = hidden;
            _notifyIcon.Text = hidden ? "AirShare · 隐身中" : "AirShare 文件传输";
        }

        private async Task ToggleHiddenAsync()
        {
            if (!_serviceOnline) return;
            var desired = !_hidden;
            try
            {
                using var request = new HttpRequestMessage(HttpMethod.Post, _baseUrl + "api/visibility");
                request.Headers.Add("X-AirShare-Request", "1");
                request.Content = new StringContent(
                    JsonSerializer.Serialize(new { hidden = desired }),
                    Encoding.UTF8,
                    "application/json");
                using var response = await _http.SendAsync(request);
                var body = await response.Content.ReadAsStringAsync();
                if (!response.IsSuccessStatusCode)
                {
                    MessageBox.Show(this, "无法切换隐身模式：后台服务没有接受请求。", "AirShare",
                        MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                using var document = JsonDocument.Parse(body);
                var hidden = document.RootElement.TryGetProperty("hidden", out var value) && value.GetBoolean();
                UpdateHiddenState(hidden);
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "无法切换隐身模式：" + ex.Message, "AirShare",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void ShowIncomingDialog(string transferId, JsonElement item)
        {
            if (_incomingDialog != null || _quitting) return;
            try
            {
                var peer = item.TryGetProperty("peer_name", out var peerElement)
                    ? (peerElement.GetString() ?? "附近的设备")
                    : "附近的设备";
                var count = item.TryGetProperty("file_count", out var countElement) &&
                            countElement.TryGetInt32(out var n)
                    ? n
                    : 0;
                var total = item.TryGetProperty("total_size", out var sizeElement) &&
                            sizeElement.TryGetInt64(out var size)
                    ? size
                    : 0;
                var message = item.TryGetProperty("message", out var messageElement)
                    ? (messageElement.GetString() ?? "").Trim()
                    : "";
                var dialog = new IncomingDialog(
                    transferId,
                    _baseUrl,
                    peer,
                    count,
                    total,
                    message,
                    () => _incomingDialog = null);
                _incomingDialog = dialog;
                dialog.Show();
            }
            catch
            {
                _incomingDialog = null;
            }
        }

        private static string FormatSize(long bytes)
        {
            if (bytes <= 0) return "0 B";
            string[] units = { "B", "KB", "MB", "GB", "TB" };
            double value = bytes;
            int unit = 0;
            while (value >= 1024 && unit < units.Length - 1)
            {
                value /= 1024;
                unit++;
            }
            return unit == 0 ? $"{value:0} {units[unit]}" : $"{value:0.#} {units[unit]}";
        }

        private static string Truncate(string value, int length)
        {
            return value.Length <= length ? value : value[..Math.Max(0, length - 1)] + "…";
        }

        private void NavigateToApp()
        {
            if (!_webViewReady) return;
            var url = _baseUrl + "?app=1";
            _initialConnectDone = true;
            if (_lastNavigatedUrl == url) return;
            _lastNavigatedUrl = url;
            _webView.CoreWebView2.Navigate(url);
        }

        private void Reconnect()
        {
            _lastNavigatedUrl = "";
            ShowConnectingPage();
            _ = Task.Run(async () =>
            {
                await ConnectUntilReadyAsync(40);
                if (_serviceOnline)
                {
                    try { BeginInvoke(new Action(NavigateToApp)); } catch { }
                }
            });
        }

        private void ShowConnectingPage()
        {
            if (!_webViewReady) return;
            _webView.CoreWebView2.NavigateToString("""
<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#f4f0e6;color:#152a24;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}
body{display:grid;place-items:center}.box{text-align:center;max-width:420px;padding:30px}
.spinner{width:32px;height:32px;border:3px solid rgba(21,42,36,.15);border-top-color:#e56540;border-radius:50%;margin:0 auto 20px;animation:spin 1s linear infinite}
h1{font-family:"Iowan Old Style","Songti SC",serif;font-weight:500;font-size:32px;letter-spacing:-.03em;margin:0 0 8px}
p{color:#687970;font-size:13px;line-height:1.7;margin:0}@keyframes spin{to{transform:rotate(360deg)}}
</style></head><body><div class="box"><div class="spinner"></div><h1>AirShare</h1><p>正在连接后台传输服务…</p></div></body></html>
""");
        }

        private void ShowErrorPage(string message)
        {
            if (!_webViewReady)
            {
                MessageBox.Show(this, message, "AirShare", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            var encoded = System.Net.WebUtility.HtmlEncode(message);
            var log = System.Net.WebUtility.HtmlEncode(Path.Combine(_dataDir, "airshare.log"));
            _webView.CoreWebView2.NavigateToString($$"""
<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#f4f0e6;color:#152a24;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}
body{display:grid;place-items:center}.box{text-align:center;max-width:480px;padding:32px}
h1{font-family:"Iowan Old Style","Songti SC",serif;font-weight:500;font-size:30px;letter-spacing:-.03em;margin:0 0 12px}
p{color:#687970;font-size:13px;line-height:1.75;margin:0 0 8px}code{display:block;margin-top:16px;padding:10px 12px;background:#ece6da;border-radius:8px;color:#566960;font-size:11px;word-break:break-all}
</style></head><body><div class="box"><h1>后台服务没有启动</h1><p>{{encoded}}</p><p>请查看日志，或重新运行 AirShare 安装程序。</p><code>{{log}}</code></div></body></html>
""");
        }

        private void SetStatus(string text, bool online)
        {
            if (InvokeRequired)
            {
                try { BeginInvoke(new Action(() => SetStatus(text, online))); } catch { }
                return;
            }
            _statusMenuItem.Text = text;
            _notifyIcon.Text = online ? "AirShare · 后台服务运行中" : "AirShare · 后台服务未连接";
        }

        private void ShowAirShare()
        {
            // Keep ShowInTaskbar stable: toggling it while a WebView2 child is
            // parented recreates the WinForms handle and can fail with
            // "Failed to set the Win32 parent window of the control."
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Show();
            Activate();
            BringToFront();
        }

        private void HideToTray(bool showHint = true)
        {
            Hide();
            _activeSendPeerId = null;
            if (showHint && !_closeHintShown)
            {
                _closeHintShown = true;
                _notifyIcon.BalloonTipTitle = "AirShare 仍在后台运行";
                _notifyIcon.BalloonTipText = "文件传输服务保持开启。可从任务栏托盘重新打开界面。";
                _notifyIcon.ShowBalloonTip(3500);
            }
        }

        private void OnFormClosing(object? sender, FormClosingEventArgs e)
        {
            if (_quitting) return;
            if (e.CloseReason == CloseReason.WindowsShutDown || e.CloseReason == CloseReason.TaskManagerClosing)
            {
                _quitting = true;
                return;
            }
            e.Cancel = true;
            HideToTray();
        }

        private void OnResize(object? sender, EventArgs e)
        {
            if (WindowState == FormWindowState.Minimized && !_quitting)
            {
                BeginInvoke(new Action(() => HideToTray()));
            }
        }

        private void OpenReceivedFolder()
        {
            try
            {
                Directory.CreateDirectory(_downloadsDir);
                Process.Start(new ProcessStartInfo("explorer.exe", $"\"{_downloadsDir}\"") { UseShellExecute = true });
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "无法打开接收文件夹：" + ex.Message, "AirShare", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void OpenLog()
        {
            try
            {
                var target = File.Exists(_logPath) ? _logPath : _dataDir;
                Process.Start(new ProcessStartInfo(target) { UseShellExecute = true });
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "无法打开日志：" + ex.Message, "AirShare", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void QuitTray()
        {
            _quitting = true;
            _healthTimer.Stop();
            _incomingTimer.Stop();
            _notifyIcon.Visible = false;
            _notifyIcon.Dispose();
            _activateEvent.Dispose();
            Close();
            Application.Exit();
        }

        private void EnsureInitialAutoStart()
        {
            try
            {
                if (!File.Exists(_settingsPath) && !ReadAutoStart())
                {
                    SetAutoStart(true);
                }
            }
            catch { }
        }

        private bool ReadAutoStart()
        {
            try
            {
                using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run");
                return key?.GetValue("AirShareTray") is string value && value.Contains("AirShareTray.exe", StringComparison.OrdinalIgnoreCase);
            }
            catch
            {
                return true;
            }
        }

        private void SetAutoStart(bool enabled)
        {
            try
            {
                using var key = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run");
                if (enabled)
                {
                    key.SetValue("AirShareTray", $"\"{Application.ExecutablePath}\" --tray");
                }
                else
                {
                    key.DeleteValue("AirShareTray", false);
                }
                Directory.CreateDirectory(Path.GetDirectoryName(_settingsPath)!);
                File.WriteAllText(_settingsPath, JsonSerializer.Serialize(new { autoStart = enabled }));
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "无法修改登录启动设置：" + ex.Message, "AirShare", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private static bool IsLocalUri(string raw)
        {
            if (!Uri.TryCreate(raw, UriKind.Absolute, out var uri)) return false;
            if (uri.Scheme == "about" || uri.Scheme == "data") return true;
            return uri.Host == "127.0.0.1" || uri.Host.Equals("localhost", StringComparison.OrdinalIgnoreCase);
        }

        private static void OpenExternal(string raw)
        {
            if (!Uri.TryCreate(raw, UriKind.Absolute, out var uri)) return;
            if (uri.Scheme != "http" && uri.Scheme != "https") return;
            try { Process.Start(new ProcessStartInfo(raw) { UseShellExecute = true }); } catch { }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                _notifyIcon.Visible = false;
                _notifyIcon.Dispose();
                _http.Dispose();
                _healthTimer.Dispose();
                _incomingTimer.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
