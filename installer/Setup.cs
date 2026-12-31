// The wizard runs inside the bundled app. Keep only one copy of Python/Tk.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

internal static class Setup
{
    static readonly string[] Files = {
        "BatteryTray.exe", "README.md", "check_batterytray.py", "LICENSE",
        "LICENSE-MIT-legacy.txt", @"assets\batterytray.ico", @"assets\batterytray.png"
    };

    [STAThread]
    static int Main(string[] args)
    {
        string folder = Path.Combine(Path.GetTempPath(), "BatteryTray-Setup-" + Guid.NewGuid().ToString("N"));
        string options = "--setup";
        foreach (string arg in args)
        {
            switch (arg.ToLowerInvariant())
            {
                case "/silent": case "--silent":
                case "/quiet": case "--quiet":
                case "/uninstall": case "--uninstall":
                    options += " " + arg;
                    break;
            }
        }
        try
        {
            Directory.CreateDirectory(Path.Combine(folder, "assets"));
            var assembly = Assembly.GetExecutingAssembly();
            foreach (string name in Files)
            {
                using (Stream input = assembly.GetManifestResourceStream(Path.GetFileName(name)))
                using (var output = File.Open(Path.Combine(folder, name), FileMode.CreateNew, FileAccess.Write))
                    input.CopyTo(output);
            }
            var start = new ProcessStartInfo(Path.Combine(folder, "BatteryTray.exe"), options) {
                UseShellExecute = false, WorkingDirectory = folder
            };
            using (var process = Process.Start(start))
            {
                process.WaitForExit();
                return process.ExitCode;
            }
        }
        catch (Exception e)
        {
            if (options == "--setup")
                MessageBox.Show(e.Message, "BatteryTray 安装失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        finally
        {
            try
            {
                foreach (string name in Files) File.Delete(Path.Combine(folder, name));
                Directory.Delete(Path.Combine(folder, "assets"), false);
                Directory.Delete(folder, false);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }
}
