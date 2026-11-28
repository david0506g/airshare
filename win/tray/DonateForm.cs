using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

namespace AirShareTray
{
    internal sealed class DonateForm : Form
    {
        public DonateForm()
        {
            Text = "支持纸飞机";
            ClientSize = new Size(440, 600);
            StartPosition = FormStartPosition.CenterParent;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            BackColor = Color.FromArgb(244, 240, 230);
            Font = new Font("Microsoft YaHei UI", 9f);

            var title = new Label
            {
                Text = "如果纸飞机帮到了你",
                Font = new Font("Microsoft YaHei UI", 17f, FontStyle.Bold),
                ForeColor = Color.FromArgb(21, 42, 36),
                AutoSize = false,
                TextAlign = ContentAlignment.MiddleCenter,
                Location = new Point(30, 22),
                Size = new Size(380, 32)
            };
            Controls.Add(title);

            var subtitle = new Label
            {
                Text = "可以请作者喝杯咖啡，感谢支持",
                ForeColor = Color.FromArgb(105, 120, 112),
                AutoSize = false,
                TextAlign = ContentAlignment.MiddleCenter,
                Location = new Point(30, 56),
                Size = new Size(380, 20)
            };
            Controls.Add(subtitle);

            var picture = new PictureBox
            {
                Location = new Point(50, 92),
                Size = new Size(340, 340),
                SizeMode = PictureBoxSizeMode.Zoom,
                BackColor = Color.White
            };
            var imagePath = Path.Combine(Application.StartupPath, "donate.jpg");
            if (File.Exists(imagePath))
            {
                using var stream = new FileStream(imagePath, FileMode.Open, FileAccess.Read, FileShare.Read);
                using var image = Image.FromStream(stream);
                picture.Image = new Bitmap(image);
            }
            Controls.Add(picture);

            var note = new Label
            {
                Text = "赞赏完全自愿，不影响任何功能。",
                ForeColor = Color.FromArgb(133, 145, 136),
                AutoSize = false,
                TextAlign = ContentAlignment.MiddleCenter,
                Location = new Point(30, 450),
                Size = new Size(380, 20)
            };
            Controls.Add(note);

            var close = new Button
            {
                Text = "关闭",
                Location = new Point(168, 500),
                Size = new Size(104, 32),
                DialogResult = DialogResult.OK,
                FlatStyle = FlatStyle.System
            };
            Controls.Add(close);
            AcceptButton = close;
            CancelButton = close;
        }
    }
}
