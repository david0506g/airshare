using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace AirShareTray
{
    internal sealed class SettingsForm : Form
    {
        private readonly CoreClient _client;
        private readonly TextBox _nameInput;
        private readonly CheckBox _hiddenToggle;
        private readonly CheckBox _autoStartToggle;
        private readonly Label _nameStatus;
        private readonly Action<bool> _setAutoStart;
        private readonly Action _openInvite;
        private readonly string _downloads;
        private readonly string _logPath;
        private bool _hidden;
        private bool _busy;

        public bool Hidden => _hidden;

        public SettingsForm(
            CoreClient client,
            bool hidden,
            bool autoStart,
            Action<bool> setAutoStart,
            string downloads,
            string logPath,
            Action openInvite)
        {
            _client = client;
            _hidden = hidden;
            _setAutoStart = setAutoStart;
            _openInvite = openInvite;
            _downloads = downloads;
            _logPath = logPath;

            Text = "纸飞机 · 设置";
            ClientSize = new Size(480, 540);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            BackColor = Color.FromArgb(244, 240, 230);
            Font = new Font("Microsoft YaHei UI", 9f);

            var title = new Label
            {
                Text = "设置",
                Font = new Font("Microsoft YaHei UI", 21f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = true,
                Location = new Point(28, 22)
            };
            Controls.Add(title);

            var nameLabel = new Label { Text = "这台设备的名字", ForeColor = Color.FromArgb(105, 120, 112), AutoSize = true, Location = new Point(28, 82) };
            Controls.Add(nameLabel);
            _nameInput = new TextBox
            {
                Font = new Font("Microsoft YaHei UI", 10f),
                Location = new Point(28, 104),
                Width = 330,
                MaxLength = 40
            };
            Controls.Add(_nameInput);
            var saveName = new Button
            {
                Text = "保存",
                Location = new Point(366, 103),
                Size = new Size(84, 28),
                FlatStyle = FlatStyle.System
            };
            saveName.Click += async (_, _) => await SaveNameAsync();
            Controls.Add(saveName);
            _nameStatus = new Label
            {
                Text = "",
                ForeColor = Color.FromArgb(105, 120, 112),
                AutoSize = true,
                Location = new Point(28, 136)
            };
            Controls.Add(_nameStatus);

            _hiddenToggle = new CheckBox
            {
                Text = "隐身（别人看不到我，但我仍可主动发送）",
                Location = new Point(28, 176),
                AutoSize = true,
                Checked = hidden
            };
            _hiddenToggle.CheckedChanged += async (_, _) => await SaveHiddenAsync();
            Controls.Add(_hiddenToggle);

            _autoStartToggle = new CheckBox
            {
                Text = "随系统启动",
                Location = new Point(28, 208),
                AutoSize = true,
                Checked = autoStart
            };
            _autoStartToggle.CheckedChanged += (_, _) =>
            {
                _setAutoStart(_autoStartToggle.Checked);
                if (_autoStartToggle.Checked) _autoStartToggle.Text = "随系统启动";
            };
            Controls.Add(_autoStartToggle);

            var folderLabel = new Label { Text = "接收文件夹", ForeColor = Color.FromArgb(105, 120, 112), AutoSize = true, Location = new Point(28, 250) };
            var folderPath = new Label
            {
                Text = _downloads,
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoEllipsis = true,
                AutoSize = false,
                Location = new Point(104, 250),
                Size = new Size(230, 20)
            };
            var openFolder = new Button { Text = "打开", Location = new Point(344, 244), Size = new Size(72, 28), FlatStyle = FlatStyle.System };
            openFolder.Click += (_, _) => OpenPath(_downloads);
            Controls.Add(folderLabel);
            Controls.Add(folderPath);
            Controls.Add(openFolder);

            var logs = new Button
            {
                Text = "后台日志",
                Location = new Point(28, 292),
                Size = new Size(106, 30),
                FlatStyle = FlatStyle.System
            };
            logs.Click += (_, _) => OpenPath(File.Exists(_logPath) ? _logPath : Path.GetDirectoryName(_logPath));
            Controls.Add(logs);

            var qr = new Button
            {
                Text = "手机扫码",
                Location = new Point(146, 292),
                Size = new Size(106, 30),
                FlatStyle = FlatStyle.System
            };
            qr.Click += (_, _) => _openInvite();
            Controls.Add(qr);

            var donate = new Button
            {
                Text = "赞赏支持",
                Location = new Point(264, 292),
                Size = new Size(106, 30),
                FlatStyle = FlatStyle.System
            };
            donate.Click += (_, _) =>
            {
                using var form = new DonateForm();
                form.ShowDialog(this);
            };
            Controls.Add(donate);

            var version = new Label
            {
                Text = "纸飞机 · AirShare 0.2.0",
                ForeColor = Color.FromArgb(133, 145, 136),
                AutoSize = true,
                Location = new Point(28, 470)
            };
            Controls.Add(version);

            var close = new Button
            {
                Text = "关闭",
                Location = new Point(366, 480),
                Size = new Size(84, 30),
                DialogResult = DialogResult.OK,
                FlatStyle = FlatStyle.System
            };
            Controls.Add(close);
            AcceptButton = close;
            CancelButton = close;

            Load += async (_, _) =>
            {
                await RefreshNameAsync();
                _autoStartToggle.Checked = autoStart;
            };
        }

        private async Task RefreshNameAsync()
        {
            try
            {
                var state = await _client.GetStateAsync();
                if (state.TryGetProperty("device", out var device) &&
                    device.TryGetProperty("name", out var name))
                {
                    _nameInput.Text = name.GetString() ?? "";
                }
            }
            catch { }
        }

        private async Task SaveNameAsync()
        {
            var name = _nameInput.Text.Trim();
            if (string.IsNullOrWhiteSpace(name))
            {
                _nameStatus.Text = "名字不能为空";
                return;
            }
            _busy = true;
            try
            {
                var result = await _client.PostJsonAsync("api/rename", new { name });
                _nameStatus.Text = "已保存";
                _nameInput.Text = result.TryGetProperty("name", out var saved) ? (saved.GetString() ?? name) : name;
            }
            catch (Exception error)
            {
                _nameStatus.Text = "保存失败：" + error.Message;
            }
            finally
            {
                _busy = false;
            }
        }

        private async Task SaveHiddenAsync()
        {
            if (_busy) return;
            _busy = true;
            try
            {
                var result = await _client.PostJsonAsync("api/visibility", new { hidden = _hiddenToggle.Checked });
                _hidden = result.TryGetProperty("hidden", out var value) && value.ValueKind == JsonValueKind.True;
                _hiddenToggle.Checked = _hidden;
            }
            catch (Exception error)
            {
                _hiddenToggle.Checked = _hidden;
                MessageBox.Show(this, "无法切换隐身模式：" + error.Message, "纸飞机", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            finally
            {
                _busy = false;
            }
        }

        private static void OpenPath(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return;
            try
            {
                Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
            }
            catch { }
        }
    }
}
