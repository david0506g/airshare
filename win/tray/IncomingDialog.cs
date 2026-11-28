using System;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace AirShareTray
{
    /// <summary>
    /// Bottom-right receive prompt. It is the only UI for an incoming transfer:
    /// accept/reject, progress, then close automatically when finished.
    /// </summary>
    internal sealed class IncomingDialog : Form
    {
        private readonly string _transferId;
        private readonly string _baseUrl;
        private readonly string _downloadsDir;
        private readonly Action _onClosed;
        private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(2.5) };
        private readonly Label _title;
        private readonly Label _subtitle;
        private readonly Label _message;
        private readonly Label _status;
        private readonly ProgressBar _progress;
        private readonly Button _accept;
        private readonly Button _decline;
        private readonly Button _stop;
        private readonly System.Windows.Forms.Timer _pollTimer;
        private bool _closed;
        private bool _accepted;
        private bool _declined;
        private bool _pollBusy;
        private bool _busy;

        public IncomingDialog(
            string transferId,
            string baseUrl,
            string downloadsDir,
            string peerName,
            int fileCount,
            long totalSize,
            string message,
            Action onClosed)
        {
            _transferId = transferId;
            _baseUrl = baseUrl;
            _downloadsDir = downloadsDir;
            _onClosed = onClosed;

            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.Manual;
            Size = new Size(380, 154);
            BackColor = Color.FromArgb(250, 247, 240);
            ShowInTaskbar = false;
            TopMost = true;
            KeyPreview = true;
            DoubleBuffered = true;

            _title = new Label
            {
                Text = $"{peerName} 想发送文件",
                Font = new Font("Microsoft YaHei UI", 10.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = false,
                Location = new Point(18, 18),
                Size = new Size(344, 24),
            };
            _subtitle = new Label
            {
                Text = fileCount > 0
                    ? $"{fileCount} 个文件 · {FormatSize(totalSize)}"
                    : "一个文件接收请求",
                Font = new Font("Microsoft YaHei UI", 9f),
                ForeColor = Color.FromArgb(104, 121, 112),
                AutoSize = false,
                Location = new Point(18, 43),
                Size = new Size(344, 20),
            };
            _message = new Label
            {
                Text = message,
                Font = new Font("Microsoft YaHei UI", 8.5f),
                ForeColor = Color.FromArgb(132, 145, 136),
                AutoEllipsis = true,
                AutoSize = false,
                Location = new Point(18, 64),
                Size = new Size(344, 17),
                Visible = !string.IsNullOrWhiteSpace(message),
            };
            _progress = new ProgressBar
            {
                Minimum = 0,
                Maximum = 100,
                Value = 0,
                Location = new Point(18, 86),
                Size = new Size(344, 8),
                Visible = false,
            };
            _status = new Label
            {
                Text = "正在接收…",
                Font = new Font("Microsoft YaHei UI", 8.5f),
                ForeColor = Color.FromArgb(104, 121, 112),
                AutoSize = false,
                Location = new Point(18, 99),
                Size = new Size(344, 18),
                Visible = false,
            };

            _decline = new Button
            {
                Text = "拒绝",
                Font = new Font("Microsoft YaHei UI", 9f),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(236, 232, 224),
                ForeColor = Color.FromArgb(21, 42, 36),
                Size = new Size(68, 28),
                Location = new Point(200, 112),
                TabStop = true,
            };
            _decline.FlatAppearance.BorderSize = 0;
            _decline.Click += async (_, _) => await DeclineAsync();

            _accept = new Button
            {
                Text = "接收",
                Font = new Font("Microsoft YaHei UI", 9f, FontStyle.Bold),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(229, 101, 64),
                ForeColor = Color.White,
                Size = new Size(88, 28),
                Location = new Point(276, 112),
                TabStop = true,
            };
            _accept.FlatAppearance.BorderSize = 0;
            _accept.Click += async (_, _) => await AcceptAsync();

            _stop = new Button
            {
                Text = "停止",
                Font = new Font("Microsoft YaHei UI", 9f, FontStyle.Bold),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(236, 232, 224),
                ForeColor = Color.FromArgb(21, 42, 36),
                Size = new Size(88, 28),
                Location = new Point(276, 112),
                TabStop = true,
                Visible = false,
            };
            _stop.FlatAppearance.BorderSize = 0;
            _stop.Click += async (_, _) => await StopAsync();

            AcceptButton = _accept;
            CancelButton = _decline;

            Controls.AddRange(new Control[] { _title, _subtitle, _message, _progress, _status, _decline, _accept, _stop });

            _pollTimer = new System.Windows.Forms.Timer { Interval = 550 };
            _pollTimer.Tick += async (_, _) => await PollAsync();

            Shown += (_, _) =>
            {
                var area = Screen.FromPoint(Cursor.Position).WorkingArea;
                Location = new Point(area.Right - Width - 16, area.Bottom - Height - 16);
                Activate();
                _accept.Focus();
                System.Media.SystemSounds.Exclamation.Play();
            };
            FormClosing += async (_, e) =>
            {
                if (!_closed && !_accepted && !_declined)
                {
                    // Closing without choosing is an implicit reject, not a
                    // dangling request that would be re-alerted forever.
                    _declined = true;
                    await PostAsync("decline");
                }
            };
            KeyDown += async (_, e) =>
            {
                if (e.KeyCode == Keys.Escape)
                {
                    e.Handled = true;
                    if (_accepted) await StopAsync();
                    else await DeclineAsync();
                }
            };
            Paint += (_, e) =>
            {
                using var pen = new Pen(Color.FromArgb(220, 213, 202));
                e.Graphics.DrawRectangle(pen, 0, 0, Width - 1, Height - 1);
            };
        }

        private async Task AcceptAsync()
        {
            if (_busy || _closed) return;
            _busy = true;
            _accept.Enabled = false;
            _decline.Enabled = false;
            _status.Text = "正在准备接收…";
            _status.Visible = true;
            var ok = await PostAsync("accept");
            if (!ok)
            {
                _status.Text = "无法开始接收";
                await Task.Delay(2200);
                Finish();
                return;
            }
            _accepted = true;
            _accept.Visible = false;
            _decline.Visible = false;
            _stop.Visible = true;
            _progress.Visible = true;
            _status.Text = "正在接收…";
            _busy = false;
            _pollTimer.Start();
            await PollAsync();
        }

        private async Task StopAsync()
        {
            if (_busy || _closed) return;
            _busy = true;
            _stop.Enabled = false;
            _status.Text = "正在停止…";
            var ok = await PostAsync("cancel");
            if (ok)
            {
                Finish();
            }
            else
            {
                _status.Text = "停止失败";
                _stop.Enabled = true;
                _busy = false;
            }
        }

        private async Task DeclineAsync()
        {
            if (_busy || _closed) return;
            _busy = true;
            _declined = true;
            _decline.Enabled = false;
            _accept.Enabled = false;
            await PostAsync("decline");
            Finish();
        }

        private async Task<bool> PostAsync(string action)
        {
            try
            {
                using var request = new HttpRequestMessage(
                    HttpMethod.Post,
                    $"{_baseUrl}api/incoming/{_transferId}/{action}");
                request.Headers.Add("X-AirShare-Request", "1");
                using var response = await _http.SendAsync(request);
                return response.IsSuccessStatusCode;
            }
            catch
            {
                return false;
            }
        }

        private async Task PollAsync()
        {
            if (_closed || _pollBusy) return;
            _pollBusy = true;
            try
            {
                using var response = await _http.GetAsync(_baseUrl + "api/state");
                if (!response.IsSuccessStatusCode) return;
                using var document = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
                if (!document.RootElement.TryGetProperty("incoming", out var incoming) ||
                    incoming.ValueKind != JsonValueKind.Array)
                {
                    return;
                }
                JsonElement? found = null;
                foreach (var item in incoming.EnumerateArray())
                {
                    if (item.TryGetProperty("id", out var id) && id.GetString() == _transferId)
                    {
                        found = item.Clone();
                        break;
                    }
                }
                if (found is null)
                {
                    Finish();
                    return;
                }
                var transfer = found.Value;
                var status = transfer.TryGetProperty("status", out var statusElement)
                    ? (statusElement.GetString() ?? "pending")
                    : "pending";
                if (status == "completed")
                {
                    try
                    {
                        Directory.CreateDirectory(_downloadsDir);
                        System.Diagnostics.Process.Start(
                            new System.Diagnostics.ProcessStartInfo(_downloadsDir) { UseShellExecute = true });
                    }
                    catch
                    {
                        // Opening the folder is a convenience; never block completion.
                    }
                    Finish();
                    return;
                }
                if (status is "declined" or "expired" or "failed" or "canceled")
                {
                    Finish();
                    return;
                }
                if (status is "accepted" or "receiving")
                {
                    _accepted = true;
                    _accept.Visible = false;
                    _decline.Visible = false;
                    _stop.Visible = true;
                    _progress.Visible = true;
                    _status.Visible = true;
                    var percent = transfer.TryGetProperty("progress", out var progressElement) &&
                                  progressElement.TryGetInt32(out var value)
                        ? value
                        : 0;
                    _progress.Value = Math.Max(0, Math.Min(100, percent));
                    _status.Text = percent > 0 ? $"正在接收 {percent}%" : "等待对方开始发送…";
                }
            }
            catch
            {
                // Keep the dialog open; the next tick retries.
            }
            finally
            {
                _pollBusy = false;
            }
        }

        private void Finish()
        {
            if (_closed) return;
            _closed = true;
            _pollTimer.Stop();
            Close();
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            _pollTimer.Stop();
            _http.Dispose();
            _onClosed();
            base.OnFormClosed(e);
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
    }
}
