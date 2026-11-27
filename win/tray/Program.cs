using System;
using System.Threading;
using System.Windows.Forms;

namespace AirShareTray
{
    internal static class Program
    {
        private static Mutex? _mutex;

        [STAThread]
        private static void Main(string[] args)
        {
            bool createdNew;
            _mutex = new Mutex(true, "Local\\AirShareTray.Instance", out createdNew);
            if (!createdNew)
            {
                try
                {
                    using var activate = EventWaitHandle.OpenExisting("Local\\AirShareTray.Activate");
                    activate.Set();
                }
                catch
                {
                    // If the existing tray is stuck, a second process is still
                    // less harmful than opening a duplicate background UI.
                }
                return;
            }

            Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm(args));
        }
    }
}
