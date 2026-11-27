using System;
using System.IO;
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
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException += (_, eventArgs) => ReportCrash(eventArgs.Exception);
            AppDomain.CurrentDomain.UnhandledException += (_, eventArgs) =>
            {
                if (eventArgs.ExceptionObject is Exception exception) ReportCrash(exception);
            };
            Application.Run(new MainForm(args));
        }

        private static void ReportCrash(Exception exception)
        {
            var logPath = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
                "AirShare",
                "airshare.log");
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(logPath)!);
                File.AppendAllText(
                    logPath,
                    $"[{DateTime.Now:O}] Unhandled UI exception:\n{exception}\n");
            }
            catch { }

            MessageBox.Show(
                "AirShare 遇到错误，详细信息已写入：\n" + logPath + "\n\n" +
                exception.Message,
                "AirShare",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
        }
    }
}
