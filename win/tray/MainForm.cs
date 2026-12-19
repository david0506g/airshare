using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace AirShareTray
{
    internal sealed class MainForm : Form
    {
        private const string DisplayName = "纸飞机";
        private sealed class PeerEntry
        {
            public string Id = "";
            public string Name = "";
            public string Platform = "";
            public string Address = "";
            public int Port;
        }

        private sealed class LocalFile
        {
            public string Path = "";
            public string Name = "";
            public string RelativePath = "";
            public long Size;
        }

        private readonly CoreClient _client = new CoreClient();
        private readonly NotifyIcon _notifyIcon;
        private readonly ContextMenuStrip _trayMenu;
        private readonly ToolStripMenuItem _statusItem;
        private readonly ToolStripMenuItem _hiddenItem;
        private readonly ToolStripMenuItem _devicesHeader;
        private readonly ToolStripMenuItem _settingsItem;
        private readonly ToolStripMenuItem _inviteItem;
        private readonly List<ToolStripMenuItem> _deviceItems = new List<ToolStripMenuItem>();
        private readonly System.Windows.Forms.Timer _stateTimer;
        private readonly System.Windows.Forms.Timer _healthTimer;
        private readonly System.Windows.Forms.Timer _incomingTimer;
        private readonly HashSet<string> _alertedIncoming = new HashSet<string>(StringComparer.Ordinal);
        private readonly List<LocalFile> _outgoingFiles = new List<LocalFile>();
        private readonly Label _titleLabel;
        private readonly Label _targetLabel;
        private readonly Panel _dropPanel;
        private readonly Label _dropTitle;
        private readonly LinkLabel _pickFiles;
        private readonly LinkLabel _pickFolder;
        private readonly Label _statusLabel;
        private readonly Label _detailLabel;
        private readonly ProgressBar _progress;
        private readonly Label _hintLabel;
        private readonly string _dataDir;
        private string _downloadsDir;
        private readonly string _logPath;
        private readonly string _settingsPath;

        private List<PeerEntry> _peers = new List<PeerEntry>();
        private IncomingDialog _incomingDialog;
        private bool _hidden;
        private bool _serviceOnline;
        private bool _quitting;
        private bool _polling;
        private bool _sending;
        private bool _uploading;
        private bool _uploadStarted;
        private string _activePeerId;
        private string _activePeerName;
        private string _outgoingId;

        public MainForm(string[] args)
        {
            var programData = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
            _dataDir = Path.Combine(programData, "AirShare");
            var publicDir = Environment.GetEnvironmentVariable("PUBLIC") ?? @"C:\Users\Public";
            _downloadsDir = Path.Combine(publicDir, "AirShare");
            _settingsPath = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "AirShare", "tray-settings.json");
            _logPath = Path.Combine(_dataDir, "airshare.log");
            Directory.CreateDirectory(_dataDir);
            try
            {
                var receiveConfig = Path.Combine(_dataDir, "receive-dir.txt");
                if (File.Exists(receiveConfig))
                {
                    var configured = File.ReadAllText(receiveConfig).Trim();
                    if (Path.IsPathRooted(configured) && configured.Length > 0)
                    {
                        _downloadsDir = configured;
                    }
                }
            }
            catch { }

            Text = DisplayName;
            ClientSize = new Size(640, 400);
            MinimumSize = new Size(620, 380);
            MaximumSize = new Size(900, 560);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(244, 240, 230);
            Font = new Font("Microsoft YaHei UI", 9f);
            KeyPreview = true;
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath) ?? SystemIcons.Application;

            _titleLabel = new Label
            {
                Text = "发送文件",
                Font = new Font("Microsoft YaHei UI", 21f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = true,
                Location = new Point(24, 18)
            };
            _targetLabel = new Label
            {
                Text = "",
                Font = new Font("Microsoft YaHei UI", 11.5f),
                ForeColor = Color.FromArgb(105, 120, 112),
                AutoSize = true,
                Location = new Point(154, 31)
            };
            Controls.Add(_titleLabel);
            Controls.Add(_targetLabel);

            _dropPanel = new Panel
            {
                Location = new Point(24, 76),
                Size = new Size(592, 190),
                BackColor = Color.FromArgb(251, 248, 240),
                AllowDrop = true,
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
            };
            _dropPanel.Paint += PaintDropPanel;
            _dropPanel.Click += (_, _) => ChooseFiles();
            _dropPanel.DragEnter += DropDragEnter;
            _dropPanel.DragOver += DropDragEnter;
            _dropPanel.DragLeave += (_, _) => SetDropHighlight(false);
            _dropPanel.DragDrop += DropFiles;
            Controls.Add(_dropPanel);

            _dropTitle = new Label
            {
                Text = "把文件放在这里",
                Font = new Font("Microsoft YaHei UI", 18f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = false,
                TextAlign = ContentAlignment.MiddleCenter,
                Location = new Point(12, 46),
                Size = new Size(568, 36),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
            };
            _dropTitle.Click += (_, _) => ChooseFiles();
            AddDropSurface(_dropTitle);

            _pickFiles = new LinkLabel
            {
                Text = "选择文件",
                Font = new Font("Microsoft YaHei UI", 10f),
                LinkColor = Color.FromArgb(198, 82, 49),
                ActiveLinkColor = Color.FromArgb(165, 58, 32),
                AutoSize = true,
                Location = new Point(228, 96)
            };
            _pickFiles.LinkClicked += (_, _) => ChooseFiles();
            AddDropSurface(_pickFiles);

            var dot = new Label
            {
                Text = "·",
                Font = new Font("Microsoft YaHei UI", 10f),
                ForeColor = Color.FromArgb(150, 155, 146),
                AutoSize = true,
                Location = new Point(309, 95)
            };
            _dropPanel.Controls.Add(dot);

            _pickFolder = new LinkLabel
            {
                Text = "选择文件夹",
                Font = new Font("Microsoft YaHei UI", 10f),
                LinkColor = Color.FromArgb(198, 82, 49),
                ActiveLinkColor = Color.FromArgb(165, 58, 32),
                AutoSize = true,
                Location = new Point(327, 96)
            };
            _pickFolder.LinkClicked += (_, _) => ChooseFolder();
            AddDropSurface(_pickFolder);

            var note = new Label
            {
                Text = "支持多选与整个文件夹 · Ctrl+V 粘贴剪贴板 · 单次最多 500 个文件",
                Font = new Font("Microsoft YaHei UI", 8.5f),
                ForeColor = Color.FromArgb(133, 145, 136),
                AutoSize = false,
                TextAlign = ContentAlignment.MiddleCenter,
                Location = new Point(12, 126),
                Size = new Size(568, 22),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
            };
            note.Click += (_, _) => ChooseFiles();
            AddDropSurface(note);

            _statusLabel = new Label
            {
                Text = "",
                Font = new Font("Microsoft YaHei UI", 10.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = false,
                Location = new Point(24, 284),
                Size = new Size(592, 24),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
            };
            _detailLabel = new Label
            {
                Text = "",
                Font = new Font("Microsoft YaHei UI", 9f),
                ForeColor = Color.FromArgb(105, 120, 112),
                AutoSize = false,
                Location = new Point(24, 306),
                Size = new Size(592, 20),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
            };
            _progress = new ProgressBar
            {
                Minimum = 0,
                Maximum = 100,
                Value = 0,
                Location = new Point(24, 330),
                Size = new Size(592, 8),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right,
                Visible = false
            };
            _hintLabel = new Label
            {
                Text = IsProcessElevated()
                    ? "当前以管理员运行，Windows 会阻止拖拽；请退出后从开始菜单重新打开"
                    : "选好设备后，拖入文件或按 Ctrl+V 粘贴剪贴板",
                Font = new Font("Microsoft YaHei UI", 8.5f),
                ForeColor = Color.FromArgb(133, 145, 136),
                AutoSize = false,
                Location = new Point(24, 350),
                Size = new Size(592, 20),
                Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right
            };
            Controls.Add(_statusLabel);
            Controls.Add(_detailLabel);
            Controls.Add(_progress);
            Controls.Add(_hintLabel);

            _trayMenu = new ContextMenuStrip();
            _statusItem = new ToolStripMenuItem("后台服务：正在连接…") { Enabled = false };
            _trayMenu.Items.Add(_statusItem);
            _hiddenItem = new ToolStripMenuItem("隐身");
            _hiddenItem.Click += async (_, _) => await ToggleHiddenAsync();
            _trayMenu.Items.Add(_hiddenItem);
            _trayMenu.Items.Add(new ToolStripSeparator());
            _devicesHeader = new ToolStripMenuItem("附近设备") { Enabled = false };
            _trayMenu.Items.Add(_devicesHeader);
            _trayMenu.Items.Add(new ToolStripSeparator());
            var openDownloadsItem = new ToolStripMenuItem("打开接收文件夹", null, (_, _) => OpenDownloads());
            _trayMenu.Items.Add(openDownloadsItem);
            _settingsItem = new ToolStripMenuItem("设置…");
            _settingsItem.Click += (_, _) => OpenSettings();
            _trayMenu.Items.Add(_settingsItem);
            _inviteItem = new ToolStripMenuItem("手机互传…");
            _inviteItem.Click += (_, _) => OpenInvite();
            _trayMenu.Items.Add(_inviteItem);
            _trayMenu.Items.Add(new ToolStripSeparator());
            _trayMenu.Items.Add(new ToolStripMenuItem("退出托盘（后台服务继续运行）", null, (_, _) => QuitTray()));

            _notifyIcon = new NotifyIcon
            {
                Icon = Icon,
                Text = DisplayName,
                Visible = true,
                ContextMenuStrip = _trayMenu
            };

            _stateTimer = new System.Windows.Forms.Timer { Interval = 900 };
            _stateTimer.Tick += async (_, _) => await PollStateAsync();
            _healthTimer = new System.Windows.Forms.Timer { Interval = 5000 };
            _healthTimer.Tick += async (_, _) => await CheckHealthAsync();
            _incomingTimer = new System.Windows.Forms.Timer { Interval = 1800 };
            _incomingTimer.Tick += async (_, _) => await PollIncomingAsync();

            Shown += (_, _) =>
            {
                EnsureInitialAutoStart();
                BeginInvoke(new Action(() => HideToTray()));
                _stateTimer.Start();
                _healthTimer.Start();
                _incomingTimer.Start();
                _ = CheckHealthAsync();
            };
            FormClosing += OnFormClosing;
            Resize += (_, _) =>
            {
                if (WindowState == FormWindowState.Minimized && !_quitting) HideToTray();
            };
            RebuildDeviceMenu();
        }

        private static bool IsProcessElevated()
        {
            try
            {
                using var identity = WindowsIdentity.GetCurrent();
                return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
            }
            catch
            {
                return false;
            }
        }

        protected override bool ProcessCmdKey(ref Message msg, Keys keyData)
        {
            if (keyData == (Keys.Control | Keys.V) && Visible && !_quitting)
            {
                if (PasteClipboard()) return true;
            }
            return base.ProcessCmdKey(ref msg, keyData);
        }

        private bool PasteClipboard()
        {
            if (string.IsNullOrEmpty(_activePeerId) || _sending || _uploading)
            {
                ShowStatus("暂时不能粘贴", "等当前传输结束后再试。");
                return true;
            }
            IDataObject data;
            try
            {
                data = Clipboard.GetDataObject();
            }
            catch (Exception error)
            {
                ShowStatus("无法读取剪贴板", error.Message);
                return true;
            }
            if (data == null) return false;
            try
            {
                if (Clipboard.ContainsFileDropList())
                {
                    var files = new List<LocalFile>();
                    foreach (var path in Clipboard.GetFileDropList())
                    {
                        if (files.Count >= 500) break;
                        if (Directory.Exists(path)) AddDirectory(path, Path.GetFileName(path), files);
                        else if (File.Exists(path)) AddFile(path, Path.GetFileName(path), files);
                    }
                    if (files.Count > 0)
                    {
                        _ = SendFilesAsync(files);
                        return true;
                    }
                }

                if (Clipboard.ContainsImage())
                {
                    using var image = Clipboard.GetImage();
                    if (image != null)
                    {
                        var directory = Path.Combine(Path.GetTempPath(), "AirShare", "clipboard");
                        Directory.CreateDirectory(directory);
                        var name = "剪贴板-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".png";
                        var path = Path.Combine(directory, name);
                        image.Save(path, ImageFormat.Png);
                        var info = new FileInfo(path);
                        _ = SendFilesAsync(new List<LocalFile>
                        {
                            new LocalFile { Path = path, Name = name, RelativePath = name, Size = info.Length }
                        });
                        return true;
                    }
                }

                string format = "";
                var text = "";
                if (data.GetDataPresent(DataFormats.Rtf))
                {
                    format = "rtf";
                    text = data.GetData(DataFormats.Rtf) as string ?? "";
                }
                else if (data.GetDataPresent(DataFormats.Html))
                {
                    format = "html";
                    text = data.GetData(DataFormats.Html) as string ?? "";
                }
                else if (data.GetDataPresent(DataFormats.UnicodeText))
                {
                    format = "txt";
                    text = data.GetData(DataFormats.UnicodeText) as string ?? "";
                }
                else if (data.GetDataPresent(DataFormats.Text))
                {
                    format = "txt";
                    text = data.GetData(DataFormats.Text) as string ?? "";
                }
                if (!string.IsNullOrEmpty(text))
                {
                    var directory = Path.Combine(Path.GetTempPath(), "AirShare", "clipboard");
                    Directory.CreateDirectory(directory);
                    var name = "剪贴板-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + "." + format;
                    var path = Path.Combine(directory, name);
                    File.WriteAllText(path, text, new UTF8Encoding(false));
                    var info = new FileInfo(path);
                    _ = SendFilesAsync(new List<LocalFile>
                    {
                        new LocalFile { Path = path, Name = name, RelativePath = name, Size = info.Length }
                    });
                    return true;
                }
            }
            catch (Exception error)
            {
                ShowStatus("无法读取剪贴板", error.Message);
                return true;
            }
            ShowStatus("剪贴板里没有可发送的内容", "复制文件、图片、文本或富文本后再按 Ctrl+V。");
            return true;
        }

        private void AddDropSurface(Control control)
        {
            control.AllowDrop = true;
            control.DragEnter += DropDragEnter;
            control.DragOver += DropDragEnter;
            control.DragDrop += DropFiles;
            _dropPanel.Controls.Add(control);
        }

        private void PaintDropPanel(object sender, PaintEventArgs e)
        {
            using var pen = new Pen(Color.FromArgb(171, 184, 172), 1.2f)
            {
                DashStyle = DashStyle.Dash
            };
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            e.Graphics.DrawRectangle(pen, 1, 1, _dropPanel.Width - 2, _dropPanel.Height - 2);
        }

        private void SetDropHighlight(bool active)
        {
            var color = active ? Color.FromArgb(255, 246, 234) : Color.FromArgb(251, 248, 240);
            _dropPanel.BackColor = color;
            foreach (Control child in _dropPanel.Controls) child.BackColor = color;
            _dropPanel.Invalidate();
        }

        private void DropDragEnter(object sender, DragEventArgs e)
        {
            if (e.Data != null && e.Data.GetDataPresent(DataFormats.FileDrop))
            {
                e.Effect = DragDropEffects.Copy;
                SetDropHighlight(true);
            }
            else
            {
                e.Effect = DragDropEffects.None;
            }
        }

        private void DropFiles(object sender, DragEventArgs e)
        {
            SetDropHighlight(false);
            if (e.Data == null || !e.Data.GetDataPresent(DataFormats.FileDrop)) return;
            var paths = e.Data.GetData(DataFormats.FileDrop) as string[];
            if (paths == null || paths.Length == 0) return;
            var files = new List<LocalFile>();
            foreach (var path in paths)
            {
                if (files.Count >= 500) break;
                if (Directory.Exists(path)) AddDirectory(path, Path.GetFileName(path), files);
                else if (File.Exists(path)) AddFile(path, Path.GetFileName(path), files);
            }
            if (files.Count > 0) _ = SendFilesAsync(files);
        }

        private void AddDirectory(string path, string relative, List<LocalFile> output)
        {
            if (output.Count >= 500) return;
            var name = string.IsNullOrWhiteSpace(relative) ? Path.GetFileName(path) : relative;
            try
            {
                foreach (var file in Directory.GetFiles(path))
                {
                    if (output.Count >= 500) return;
                    AddFile(file, name + "/" + Path.GetFileName(file), output);
                }
                foreach (var directory in Directory.GetDirectories(path))
                {
                    if (output.Count >= 500) return;
                    AddDirectory(directory, name + "/" + Path.GetFileName(directory), output);
                }
            }
            catch
            {
                ShowStatus("读取文件夹失败", "有些文件无法访问。");
            }
        }

        private void AddFile(string path, string relative, List<LocalFile> output)
        {
            try
            {
                var info = new FileInfo(path);
                output.Add(new LocalFile
                {
                    Path = path,
                    Name = info.Name,
                    RelativePath = relative.Replace('\\', '/'),
                    Size = info.Length
                });
            }
            catch { }
        }

        private void ChooseFiles()
        {
            using var dialog = new OpenFileDialog { Multiselect = true, Title = "选择要发送的文件" };
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            var files = dialog.FileNames.Select(path => new FileInfo(path)).Where(info => info.Exists)
                .Select(info => new LocalFile { Path = info.FullName, Name = info.Name, RelativePath = info.Name, Size = info.Length })
                .ToList();
            if (files.Count > 0) _ = SendFilesAsync(files);
        }

        private void ChooseFolder()
        {
            using var dialog = new FolderBrowserDialog { Description = "选择要发送的文件夹" };
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            var files = new List<LocalFile>();
            AddDirectory(dialog.SelectedPath, Path.GetFileName(dialog.SelectedPath.TrimEnd(Path.DirectorySeparatorChar)), files);
            if (files.Count > 0) _ = SendFilesAsync(files);
        }

        private void ShowForPeer(PeerEntry peer)
        {
            _activePeerId = peer.Id;
            _activePeerName = peer.Name;
            _outgoingId = null;
            _outgoingFiles.Clear();
            _sending = false;
            _uploading = false;
            _uploadStarted = false;
            _targetLabel.Text = "给 " + peer.Name;
            _targetLabel.Visible = true;
            _progress.Visible = false;
            SetStatus("", "");
            _hintLabel.Text = "拖入文件，或选择文件后自动发送";
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Show();
            Activate();
            BringToFront();
            Invalidate(true);
        }

        private async Task SendFilesAsync(List<LocalFile> files)
        {
            if (string.IsNullOrEmpty(_activePeerId)) return;
            if (_sending || _uploading || !_serviceOnline)
            {
                ShowStatus("正在准备发送", "等上一项结束后再发送新的文件。");
                return;
            }
            _sending = true;
            _outgoingFiles.Clear();
            _outgoingFiles.AddRange(files);
            _outgoingId = null;
            _uploadStarted = false;
            _progress.Visible = true;
            _progress.Style = ProgressBarStyle.Marquee;
            _progress.MarqueeAnimationSpeed = 28;
            SetStatus("正在联系 " + _activePeerName + "…", formatCount(files));
            _hintLabel.Text = "等待对方在屏幕上确认接收";
            try
            {
                var manifest = files.Select(file => new Dictionary<string, object>
                {
                    ["name"] = file.Name,
                    ["relative_path"] = file.RelativePath,
                    ["size"] = file.Size
                }).ToList();
                var payload = new Dictionary<string, object>
                {
                    ["peer_id"] = _activePeerId,
                    ["files"] = manifest
                };
                var result = await _client.PostJsonAsync("api/outbox", payload);
                if (result.ValueKind == JsonValueKind.Object &&
                    result.TryGetProperty("id", out var idElement))
                {
                    _outgoingId = idElement.GetString();
                }
                _progress.Style = ProgressBarStyle.Marquee;
                SetStatus("等待 " + _activePeerName + " 接收…", formatCount(files));
            }
            catch (Exception error)
            {
                _sending = false;
                _progress.Visible = false;
                SetStatus("发送失败", error.Message);
                _hintLabel.Text = "可以稍后重试，或从菜单选择设备重新发送";
            }
        }

        private string formatCount(List<LocalFile> files)
        {
            long total = files.Sum(file => file.Size);
            return files.Count + " 个文件 · " + FormatBytes(total);
        }

        private async Task UploadFilesAsync()
        {
            if (_uploading || _uploadStarted || string.IsNullOrEmpty(_outgoingId) || _outgoingFiles.Count == 0)
                return;
            _uploadStarted = true;
            _uploading = true;
            _sending = true;
            _progress.Style = ProgressBarStyle.Continuous;
            _progress.MarqueeAnimationSpeed = 0;
            _progress.Value = 0;
            long total = _outgoingFiles.Sum(file => file.Size);
            long completedBefore = 0;
            try
            {
                for (var index = 0; index < _outgoingFiles.Count; index++)
                {
                    var file = _outgoingFiles[index];
                    var before = completedBefore;
                    var progress = new Progress<long>(sent =>
                    {
                        var completed = before + sent;
                        var percent = total <= 0 ? 0 : (int)Math.Min(100, completed * 100 / total);
                        _progress.Value = Math.Max(0, Math.Min(100, percent));
                        _detailLabel.Text = FormatBytes(completed) + " / " + FormatBytes(total);
                    });
                    await _client.UploadFileAsync(_outgoingId, index, file.Path, progress, CancellationToken.None);
                    completedBefore += file.Size;
                }
                SetStatus("正在送达…", "文件已上传，等待对方完成接收");
                _hintLabel.Text = "" + _activePeerName + " 接收完成后会显示已送达";
            }
            catch (Exception error)
            {
                _sending = false;
                SetStatus("发送中断", error.Message);
                _hintLabel.Text = "可以重新选择设备再发送";
            }
            finally
            {
                _uploading = false;
            }
        }

        private async Task PollStateAsync()
        {
            if (_polling || _quitting) return;
            _polling = true;
            try
            {
                if (!_serviceOnline) return;
                var state = await _client.GetStateAsync();
                var peers = new List<PeerEntry>();
                if (state.TryGetProperty("peers", out var peerArray) && peerArray.ValueKind == JsonValueKind.Array)
                {
                    foreach (var peer in peerArray.EnumerateArray())
                    {
                        if (!peer.TryGetProperty("online", out var online) || online.ValueKind != JsonValueKind.True) continue;
                        peers.Add(new PeerEntry
                        {
                            Id = peer.TryGetProperty("id", out var id) ? (id.GetString() ?? "") : "",
                            Name = peer.TryGetProperty("name", out var name) ? (name.GetString() ?? "附近的设备") : "附近的设备",
                            Platform = peer.TryGetProperty("platform", out var platform) ? (platform.GetString() ?? "") : "",
                            Address = peer.TryGetProperty("address", out var address) ? (address.GetString() ?? "") : "",
                            Port = peer.TryGetProperty("port", out var port) && port.TryGetInt32(out var number) ? number : 0
                        });
                    }
                }
                _peers = peers;
                if (state.TryGetProperty("device", out var device) &&
                    device.TryGetProperty("hidden", out var hiddenElement))
                {
                    _hidden = hiddenElement.ValueKind == JsonValueKind.True;
                    _hiddenItem.Checked = _hidden;
                    _notifyIcon.Text = _hidden ? DisplayName + " · 隐身中" : DisplayName;
                }
                if (!string.IsNullOrEmpty(_activePeerId) && _peers.All(peer => peer.Id != _activePeerId) && Visible)
                {
                    HideToTray();
                }
                if (!string.IsNullOrEmpty(_outgoingId) &&
                    state.TryGetProperty("outgoing", out var outgoing) && outgoing.ValueKind == JsonValueKind.Array)
                {
                    JsonElement? found = null;
                    foreach (var item in outgoing.EnumerateArray())
                    {
                        if (item.TryGetProperty("id", out var id) && id.GetString() == _outgoingId)
                        {
                            found = item.Clone();
                            break;
                        }
                    }
                    if (found.HasValue) UpdateTransfer(found.Value);
                }
                RebuildDeviceMenu();
            }
            catch
            {
                // Health timer owns connection recovery.
            }
            finally
            {
                _polling = false;
            }
        }

        private void UpdateTransfer(JsonElement item)
        {
            var status = item.TryGetProperty("status", out var statusElement) ? (statusElement.GetString() ?? "") : "";
            var progress = item.TryGetProperty("progress", out var progressElement) && progressElement.TryGetInt32(out var p) ? p : 0;
            if (status == "waiting" || status == "offering" || status == "starting")
            {
                _progress.Visible = true;
                _progress.Style = ProgressBarStyle.Marquee;
                SetStatus("等待 " + _activePeerName + " 接收…", "对方确认后自动开始传输");
                return;
            }
            if (status == "accepted")
            {
                _progress.Visible = true;
                _progress.Style = ProgressBarStyle.Marquee;
                SetStatus("正在准备发送…", "对方已经接收，正在传输文件");
                _ = UploadFilesAsync();
                return;
            }
            if (status == "uploading" || status == "receiving")
            {
                _progress.Visible = true;
                _progress.Style = ProgressBarStyle.Continuous;
                _progress.Value = Math.Max(0, Math.Min(100, progress));
                SetStatus("正在发送…", progress + "%");
                return;
            }
            if (status == "completed")
            {
                _sending = false;
                _uploading = false;
                _progress.Visible = true;
                _progress.Style = ProgressBarStyle.Continuous;
                _progress.Value = 100;
                SetStatus("已送达", "文件已发送到 " + _activePeerName);
                _hintLabel.Text = "可以继续拖入文件，发送给同一台设备";
                return;
            }
            if (status == "declined" || status == "expired" || status == "failed" || status == "canceled")
            {
                _sending = false;
                _uploading = false;
                _progress.Visible = false;
                var error = item.TryGetProperty("error", out var errorElement) ? (errorElement.GetString() ?? "") : "";
                SetStatus("没有送达", string.IsNullOrWhiteSpace(error) ? "对方没有接收这次传输。" : error);
                _hintLabel.Text = "可以重新拖入文件再次发送";
            }
        }

        private async Task PollIncomingAsync()
        {
            if (!_serviceOnline || _quitting || _incomingDialog != null) return;
            try
            {
                var state = await _client.GetStateAsync();
                if (!state.TryGetProperty("incoming", out var incoming) || incoming.ValueKind != JsonValueKind.Array) return;
                foreach (var item in incoming.EnumerateArray())
                {
                    if (!item.TryGetProperty("status", out var status) || status.GetString() != "pending") continue;
                    if (!item.TryGetProperty("id", out var idElement)) continue;
                    var id = idElement.GetString();
                    if (string.IsNullOrEmpty(id) || _alertedIncoming.Contains(id)) continue;
                    _alertedIncoming.Add(id);
                    ShowIncoming(id, item.Clone());
                    break;
                }
            }
            catch { }
        }

        private void ShowIncoming(string id, JsonElement item)
        {
            try
            {
                var peer = item.TryGetProperty("peer_name", out var peerElement) ? (peerElement.GetString() ?? "附近的设备") : "附近的设备";
                var count = item.TryGetProperty("file_count", out var countElement) && countElement.TryGetInt32(out var n) ? n : 0;
                var total = item.TryGetProperty("total_size", out var sizeElement) && sizeElement.TryGetInt64(out var size) ? size : 0;
                var message = item.TryGetProperty("message", out var messageElement) ? (messageElement.GetString() ?? "").Trim() : "";
                _incomingDialog = new IncomingDialog(id, _client.BaseUrl, _downloadsDir, peer, count, total, message, () => _incomingDialog = null);
                _incomingDialog.Show();
            }
            catch
            {
                _incomingDialog = null;
            }
        }

        private async Task ToggleHiddenAsync()
        {
            try
            {
                var result = await _client.PostJsonAsync("api/visibility", new { hidden = !_hidden });
                _hidden = result.TryGetProperty("hidden", out var value) && value.ValueKind == JsonValueKind.True;
                _hiddenItem.Checked = _hidden;
                _notifyIcon.Text = _hidden ? DisplayName + " · 隐身中" : DisplayName;
            }
            catch (Exception error)
            {
                MessageBox.Show(this, "无法切换隐身模式：" + error.Message, DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private void OpenSettings()
        {
            using var form = new SettingsForm(
                _client,
                _hidden,
                ReadAutoStart(),
                SetAutoStart,
                _downloadsDir,
                _logPath,
                OpenInvite);
            form.ShowDialog();
            _hidden = form.Hidden;
            _downloadsDir = form.Downloads;
            _hiddenItem.Checked = _hidden;
            _notifyIcon.Text = _hidden ? DisplayName + " · 隐身中" : DisplayName;
        }

        private void OpenInvite()
        {
            using var form = new InviteForm(_client);
            form.ShowDialog();
        }

        private async Task CheckHealthAsync()
        {
            try
            {
                var ports = new List<int>();
                var runtimeFile = Path.Combine(_dataDir, "runtime.json");
                if (File.Exists(runtimeFile))
                {
                    using var document = JsonDocument.Parse(File.ReadAllText(runtimeFile));
                    if (document.RootElement.TryGetProperty("port", out var portElement) &&
                        portElement.TryGetInt32(out var port) && port > 0)
                    {
                        ports.Add(port);
                    }
                }
                if (!ports.Contains(47824)) ports.Add(47824);
                foreach (var port in ports)
                {
                    try
                    {
                        using var http = new System.Net.Http.HttpClient { Timeout = TimeSpan.FromSeconds(1.2) };
                        using var response = await http.GetAsync("http://127.0.0.1:" + port + "/api/public/info");
                        if (!response.IsSuccessStatusCode) continue;
                        var body = await response.Content.ReadAsStringAsync();
                        using var document = JsonDocument.Parse(body);
                        if (!document.RootElement.TryGetProperty("app", out var app) || app.GetString() != "AirShare") continue;
                        _client.BaseUrl = "http://127.0.0.1:" + port + "/";
                        _serviceOnline = true;
                        _statusItem.Text = "后台服务：运行中";
                        return;
                    }
                    catch { }
                }
            }
            catch { }
            _serviceOnline = false;
            _statusItem.Text = "后台服务：未连接";
        }

        private void RebuildDeviceMenu()
        {
            foreach (var item in _deviceItems)
            {
                _trayMenu.Items.Remove(item);
                item.Dispose();
            }
            _deviceItems.Clear();
            var at = _trayMenu.Items.IndexOf(_devicesHeader) + 1;
            if (_peers.Count == 0)
            {
                var empty = new ToolStripMenuItem("未发现附近的 AirShare 设备") { Enabled = false };
                _trayMenu.Items.Insert(at, empty);
                _deviceItems.Add(empty);
                return;
            }
            foreach (var peer in _peers)
            {
                if (string.Equals(peer.Platform, "tv", StringComparison.OrdinalIgnoreCase)
                    && !string.IsNullOrWhiteSpace(peer.Address))
                {
                    var control = new ToolStripMenuItem("打开电视控制：" + peer.Name)
                    {
                        Tag = peer,
                        ToolTipText = "Android TV 控制：截屏、录屏、安装 APK"
                    };
                    control.Click += (_, _) => OpenTvControl((PeerEntry)control.Tag);
                    _trayMenu.Items.Insert(at++, control);
                    _deviceItems.Add(control);
                    continue;
                }
                var item = new ToolStripMenuItem("发送给 " + peer.Name)
                {
                    Tag = peer,
                    ToolTipText = peer.Platform
                };
                item.Click += (_, _) => ShowForPeer((PeerEntry)item.Tag);
                _trayMenu.Items.Insert(at++, item);
                _deviceItems.Add(item);
            }
        }

        private void OpenTvControl(PeerEntry peer)
        {
            if (peer == null || string.IsNullOrWhiteSpace(peer.Address)) return;
            var port = peer.Port > 0 ? peer.Port : 47825;
            try
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = "http://" + peer.Address + ":" + port + "/",
                    UseShellExecute = true
                });
            }
            catch { }
        }

        private void HideToTray()
        {
            Hide();
            _activePeerId = null;
        }

        private void OnFormClosing(object sender, FormClosingEventArgs e)
        {
            if (_quitting) return;
            e.Cancel = true;
            HideToTray();
        }

        private void QuitTray()
        {
            _quitting = true;
            _stateTimer.Stop();
            _healthTimer.Stop();
            _incomingTimer.Stop();
            _notifyIcon.Visible = false;
            _notifyIcon.Dispose();
            Close();
            Application.Exit();
        }

        private void EnsureInitialAutoStart()
        {
            try
            {
                if (!File.Exists(_settingsPath) && !ReadAutoStart()) SetAutoStart(true);
            }
            catch { }
        }

        private bool ReadAutoStart()
        {
            try
            {
                using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run");
                var value = key?.GetValue("AirShareTray") as string;
                return !string.IsNullOrEmpty(value) && value.IndexOf("AirShareTray.exe", StringComparison.OrdinalIgnoreCase) >= 0;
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
                    key.SetValue("AirShareTray", "\"" + Application.ExecutablePath + "\" --tray");
                }
                else
                {
                    key.DeleteValue("AirShareTray", false);
                }
                Directory.CreateDirectory(Path.GetDirectoryName(_settingsPath));
                File.WriteAllText(_settingsPath, JsonSerializer.Serialize(new { autoStart = enabled }));
            }
            catch (Exception error)
            {
                MessageBox.Show(this, "无法修改随系统启动设置：" + error.Message, DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void OpenDownloads()
        {
            try
            {
                Directory.CreateDirectory(_downloadsDir);
                Process.Start(new ProcessStartInfo(_downloadsDir) { UseShellExecute = true });
            }
            catch (Exception error)
            {
                MessageBox.Show(this, "无法打开接收文件夹：" + error.Message, DisplayName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private void ShowStatus(string title, string detail)
        {
            _statusLabel.Text = title;
            _detailLabel.Text = detail;
        }

        private void SetStatus(string title, string detail)
        {
            ShowStatus(title, detail);
        }

        private static string FormatBytes(long bytes)
        {
            if (bytes <= 0) return "0 B";
            string[] units = { "B", "KB", "MB", "GB", "TB" };
            double value = bytes;
            var unit = 0;
            while (value >= 1024 && unit < units.Length - 1)
            {
                value /= 1024;
                unit++;
            }
            return unit == 0 ? string.Format("{0:0} {1}", value, units[unit]) : string.Format("{0:0.#} {1}", value, units[unit]);
        }
    }
}
