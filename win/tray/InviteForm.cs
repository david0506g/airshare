using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace AirShareTray
{
    internal sealed class InviteForm : Form
    {
        private sealed class PhoneInfo
        {
            public string Id { get; set; } = "";
            public string Name { get; set; } = "手机";
            public string Platform { get; set; } = "";

            public override string ToString()
            {
                return string.IsNullOrWhiteSpace(Platform) ? Name : Name + " · " + Platform;
            }
        }

        private readonly CoreClient _client;
        private readonly PictureBox _qr;
        private readonly Label _code;
        private readonly TextBox _url;
        private readonly Label _error;
        private readonly ListBox _phones;
        private readonly Button _send;
        private readonly Label _status;
        private readonly ProgressBar _progress;
        private readonly System.Windows.Forms.Timer _poll;
        private string _joinUrl = "";
        private bool _refreshing;
        private bool _sending;

        public InviteForm(CoreClient client)
        {
            _client = client;
            Text = "纸飞机 · 手机互传";
            ClientSize = new Size(480, 748);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            BackColor = Color.FromArgb(244, 240, 230);
            Font = new Font("Microsoft YaHei UI", 9f);

            var title = new Label
            {
                Text = "让手机加入这片网络",
                Font = new Font("Microsoft YaHei UI", 19f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = true,
                Location = new Point(26, 20)
            };
            Controls.Add(title);

            _qr = new PictureBox
            {
                Location = new Point(26, 68),
                Size = new Size(220, 220),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.White,
                BorderStyle = BorderStyle.FixedSingle
            };
            Controls.Add(_qr);

            var codeLabel = new Label { Text = "6 位访问码", ForeColor = Color.FromArgb(105, 120, 112), AutoSize = true, Location = new Point(266, 74) };
            _code = new Label
            {
                Text = "------",
                Font = new Font("Consolas", 22f, FontStyle.Bold),
                ForeColor = Color.FromArgb(31, 90, 65),
                AutoSize = true,
                Location = new Point(266, 96)
            };
            Controls.Add(codeLabel);
            Controls.Add(_code);

            var urlLabel = new Label { Text = "本次加入链接", ForeColor = Color.FromArgb(105, 120, 112), AutoSize = true, Location = new Point(26, 302) };
            Controls.Add(urlLabel);
            _url = new TextBox
            {
                Location = new Point(26, 324),
                Width = 428,
                ReadOnly = true,
                Font = new Font("Consolas", 9f)
            };
            Controls.Add(_url);

            var copy = new Button
            {
                Text = "复制链接",
                Location = new Point(26, 360),
                Size = new Size(108, 30),
                FlatStyle = FlatStyle.System
            };
            copy.Click += (_, _) =>
            {
                if (!string.IsNullOrEmpty(_joinUrl))
                {
                    try { Clipboard.SetText(_joinUrl); } catch { }
                }
            };
            Controls.Add(copy);

            var phoneLabel = new Label
            {
                Text = "已连接手机",
                Font = new Font("Microsoft YaHei UI", 10f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = true,
                Location = new Point(26, 408)
            };
            Controls.Add(phoneLabel);

            _phones = new ListBox
            {
                Location = new Point(26, 432),
                Size = new Size(428, 88),
                IntegralHeight = false,
                Font = new Font("Microsoft YaHei UI", 10f)
            };
            _phones.SelectedIndexChanged += (_, _) => UpdateSendButton();
            Controls.Add(_phones);

            _send = new Button
            {
                Text = "选择文件发给手机",
                Location = new Point(26, 532),
                Size = new Size(160, 34),
                FlatStyle = FlatStyle.System,
                Enabled = false
            };
            _send.Click += async (_, _) => await ChooseAndSendAsync();
            Controls.Add(_send);

            _status = new Label
            {
                Text = "手机扫码后会出现在这里",
                ForeColor = Color.FromArgb(105, 120, 112),
                AutoSize = false,
                Location = new Point(200, 538),
                Size = new Size(254, 24)
            };
            Controls.Add(_status);

            _progress = new ProgressBar
            {
                Location = new Point(26, 574),
                Size = new Size(428, 8),
                Style = ProgressBarStyle.Continuous,
                Minimum = 0,
                Maximum = 100,
                Value = 0
            };
            Controls.Add(_progress);

            var note = new Label
            {
                Text = "手机和电脑需要在同一个 Wi-Fi、热点或蓝牙网络中。手机只和本机互传，关闭本窗口会断开所有手机连接。",
                ForeColor = Color.FromArgb(105, 120, 112),
                AutoSize = false,
                Location = new Point(26, 598),
                Size = new Size(428, 44)
            };
            Controls.Add(note);

            _error = new Label
            {
                Text = "",
                ForeColor = Color.FromArgb(170, 65, 40),
                AutoSize = false,
                Location = new Point(26, 650),
                Size = new Size(428, 20)
            };
            Controls.Add(_error);

            var close = new Button
            {
                Text = "关闭",
                Location = new Point(370, 686),
                Size = new Size(84, 30),
                DialogResult = DialogResult.OK,
                FlatStyle = FlatStyle.System
            };
            Controls.Add(close);
            AcceptButton = close;
            CancelButton = close;

            _poll = new System.Windows.Forms.Timer { Interval = 2000 };
            _poll.Tick += async (_, _) => await RefreshPhonesAsync();

            Load += async (_, _) =>
            {
                try { await _client.PostEmptyAsync("api/phone-hub/open"); }
                catch (Exception error) { _error.Text = "无法打开手机互传：" + error.Message; }
                await LoadAsync();
                _poll.Start();
            };
            FormClosed += async (_, _) =>
            {
                _poll.Stop();
                try { await _client.PostEmptyAsync("api/phone-hub/close"); }
                catch { }
            };
        }

        private async Task LoadAsync()
        {
            try
            {
                var state = await _client.GetStateAsync();
                var phones = ReadPhones(state);
                ApplyPhones(phones);
                if (state.TryGetProperty("device", out var device))
                {
                    _code.Text = device.TryGetProperty("access_code", out var code) ? (code.GetString() ?? "") : "";
                    _joinUrl = device.TryGetProperty("join_url", out var join) ? (join.GetString() ?? "") : "";
                    _url.Text = _joinUrl;
                    if (string.IsNullOrWhiteSpace(_joinUrl) &&
                        device.TryGetProperty("lan_urls", out var urls) && urls.ValueKind == JsonValueKind.Array)
                    {
                        foreach (var item in urls.EnumerateArray())
                        {
                            if (item.TryGetProperty("join_url", out var candidate))
                            {
                                _joinUrl = candidate.GetString() ?? "";
                                _url.Text = _joinUrl;
                                break;
                            }
                        }
                    }
                }
                var png = await _client.GetBytesAsync("api/invite/qr.png");
                using var stream = new MemoryStream(png);
                using var image = Image.FromStream(stream);
                _qr.Image = new Bitmap(image);
            }
            catch (Exception error)
            {
                _error.Text = "手机互传加载失败：" + error.Message;
            }
        }

        private async Task RefreshPhonesAsync()
        {
            if (_refreshing || _sending) return;
            _refreshing = true;
            try
            {
                var state = await _client.GetStateAsync();
                ApplyPhones(ReadPhones(state));
            }
            catch
            {
                // Retry on the next tick.
            }
            finally
            {
                _refreshing = false;
            }
        }

        private static List<PhoneInfo> ReadPhones(JsonElement state)
        {
            var result = new List<PhoneInfo>();
            if (!state.TryGetProperty("phones", out var phones) || phones.ValueKind != JsonValueKind.Array)
                return result;
            foreach (var phone in phones.EnumerateArray())
            {
                if (phone.TryGetProperty("online", out var online) && online.ValueKind == JsonValueKind.False)
                    continue;
                result.Add(new PhoneInfo
                {
                    Id = phone.TryGetProperty("id", out var id) ? (id.GetString() ?? "") : "",
                    Name = phone.TryGetProperty("name", out var name) ? (name.GetString() ?? "手机") : "手机",
                    Platform = phone.TryGetProperty("platform", out var platform) ? (platform.GetString() ?? "") : ""
                });
            }
            return result;
        }

        private void ApplyPhones(List<PhoneInfo> phones)
        {
            var selected = (_phones.SelectedItem as PhoneInfo)?.Id ?? "";
            _phones.BeginUpdate();
            try
            {
                _phones.Items.Clear();
                foreach (var phone in phones) _phones.Items.Add(phone);
                if (!string.IsNullOrWhiteSpace(selected))
                {
                    for (var index = 0; index < _phones.Items.Count; index++)
                    {
                        if ((_phones.Items[index] as PhoneInfo)?.Id == selected)
                        {
                            _phones.SelectedIndex = index;
                            break;
                        }
                    }
                }
                if (_phones.SelectedIndex < 0 && _phones.Items.Count > 0)
                    _phones.SelectedIndex = 0;
            }
            finally
            {
                _phones.EndUpdate();
            }
            _status.Text = phones.Count == 0 ? "手机扫码后会出现在这里" : phones.Count + " 台手机已连接";
            UpdateSendButton();
        }

        private void UpdateSendButton()
        {
            _send.Enabled = !_sending && _phones.SelectedItem is PhoneInfo;
        }

        private async Task ChooseAndSendAsync()
        {
            if (_sending) return;
            var phone = _phones.SelectedItem as PhoneInfo;
            if (phone == null)
            {
                _status.Text = "请先扫码连接一台手机";
                return;
            }
            using var dialog = new OpenFileDialog
            {
                Title = "选择要发送到手机的文件",
                Multiselect = true,
                CheckFileExists = true
            };
            if (dialog.ShowDialog(this) != DialogResult.OK || dialog.FileNames.Length == 0) return;

            _sending = true;
            UpdateSendButton();
            _progress.Value = 0;
            _error.Text = "";
            try
            {
                var files = dialog.FileNames.Select(path => new
                {
                    name = Path.GetFileName(path),
                    relative_path = Path.GetFileName(path),
                    size = new FileInfo(path).Length
                }).ToArray();
                _status.Text = "正在创建发送任务…";
                var result = await _client.PostJsonAsync("api/guest/shares", new { guest_id = phone.Id, files });
                var shareId = result.TryGetProperty("id", out var id) ? (id.GetString() ?? "") : "";
                if (string.IsNullOrWhiteSpace(shareId)) throw new InvalidOperationException("电脑没有创建发送任务");

                for (var index = 0; index < dialog.FileNames.Length; index++)
                {
                    var path = dialog.FileNames[index];
                    var label = Path.GetFileName(path);
                    _status.Text = "正在发送 " + (index + 1) + "/" + dialog.FileNames.Length + "：" + label;
                    var baseIndex = index;
                    var progress = new Progress<long>(sent =>
                    {
                        var file = new FileInfo(path);
                        var perFile = file.Length > 0 ? (int)(sent * 100 / file.Length) : 100;
                        _progress.Value = Math.Max(0, Math.Min(100, (int)((baseIndex * 100.0 + perFile) / dialog.FileNames.Length)));
                    });
                    await _client.UploadToPathAsync(
                        "api/guest/shares/" + shareId + "/files/" + index,
                        path,
                        progress,
                        CancellationToken.None);
                    _progress.Value = (int)((index + 1) * 100.0 / dialog.FileNames.Length);
                }
                _status.Text = "已发送到手机";
            }
            catch (Exception error)
            {
                _status.Text = "发送失败";
                _error.Text = error.Message;
            }
            finally
            {
                _sending = false;
                UpdateSendButton();
            }
        }
    }
}
