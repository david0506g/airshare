using System;
using System.Drawing;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace AirShareTray
{
    internal sealed class InviteForm : Form
    {
        private readonly CoreClient _client;
        private readonly PictureBox _qr;
        private readonly Label _code;
        private readonly TextBox _url;
        private readonly Label _error;
        private string _joinUrl = "";

        public InviteForm(CoreClient client)
        {
            _client = client;
            Text = "纸飞机 · 手机互传";
            ClientSize = new Size(460, 560);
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
                Location = new Point(26, 70),
                Size = new Size(260, 260),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.White,
                BorderStyle = BorderStyle.FixedSingle
            };
            Controls.Add(_qr);

            var codeLabel = new Label { Text = "6 位访问码", ForeColor = Color.FromArgb(105, 120, 112), AutoSize = true, Location = new Point(304, 76) };
            _code = new Label
            {
                Text = "------",
                Font = new Font("Consolas", 24f, FontStyle.Bold),
                ForeColor = Color.FromArgb(31, 90, 65),
                AutoSize = true,
                Location = new Point(304, 100)
            };
            Controls.Add(codeLabel);
            Controls.Add(_code);

            var urlLabel = new Label { Text = "加入链接", ForeColor = Color.FromArgb(105, 120, 112), AutoSize = true, Location = new Point(26, 348) };
            Controls.Add(urlLabel);
            _url = new TextBox
            {
                Location = new Point(26, 370),
                Width = 408,
                ReadOnly = true,
                Font = new Font("Consolas", 9f)
            };
            Controls.Add(_url);

            var copy = new Button
            {
                Text = "复制链接",
                Location = new Point(26, 406),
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

            var note = new Label
            {
                Text = "手机和电脑需要在同一个 Wi-Fi、热点或蓝牙网络中。传输前仍需要你确认接收。",
                ForeColor = Color.FromArgb(105, 120, 112),
                AutoSize = false,
                Location = new Point(26, 452),
                Size = new Size(408, 48)
            };
            Controls.Add(note);

            _error = new Label
            {
                Text = "",
                ForeColor = Color.FromArgb(170, 65, 40),
                AutoSize = false,
                Location = new Point(26, 500),
                Size = new Size(408, 20)
            };
            Controls.Add(_error);

            var close = new Button
            {
                Text = "关闭",
                Location = new Point(350, 512),
                Size = new Size(84, 30),
                DialogResult = DialogResult.OK,
                FlatStyle = FlatStyle.System
            };
            Controls.Add(close);
            AcceptButton = close;
            CancelButton = close;

            Load += async (_, _) =>
            {
                try { await _client.PostEmptyAsync("api/phone-hub/open"); }
                catch { }
                await LoadAsync();
            };
            FormClosed += async (_, _) =>
            {
                try { await _client.PostEmptyAsync("api/phone-hub/close"); }
                catch { }
            };
        }

        private async Task LoadAsync()
        {
            try
            {
                var state = await _client.GetStateAsync();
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
                _error.Text = "二维码加载失败：" + error.Message;
            }
        }
    }
}
