// Standalone per-user uninstaller. Uses the Windows .NET Framework, so no
// second Python runtime or copy of BatteryTray.exe is needed after setup.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Uninstall
{
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\BatteryTray";
    static readonly string Self = Application.ExecutablePath;
    static readonly string Folder = Path.GetDirectoryName(Self);
    static readonly string App = Path.Combine(Folder, "BatteryTray.exe");
    static readonly string Roaming = Environment.GetEnvironmentVariable("APPDATA");

    static bool Same(string a, string b)
    {
        return string.Equals(a, b, StringComparison.OrdinalIgnoreCase);
    }

    static void CheckInstallation()
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(Key))
        {
            if (key == null || !Same(key.GetValue("DisplayName") as string, "BatteryTray")
                || !Same(key.GetValue("InstallLocation") as string, Folder)
                || !Same(key.GetValue("UninstallString") as string, "\"" + Self + "\"")
                || !Same(Path.GetFileName(Self), "uninstall.exe")
                || Same(Path.GetPathRoot(Folder), Folder) || IsLink(Folder))
                throw new InvalidOperationException("此卸载程序与当前安装位置不匹配。请从 Windows 设置中卸载 BatteryTray。");
        }
    }

    static bool IsLink(string path)
    {
        return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0;
    }

    static bool Confirm(out bool settings)
    {
        using (var dialog = new Form {
            Text = "卸载 BatteryTray", ClientSize = new Size(440, 202),
            FormBorderStyle = FormBorderStyle.FixedDialog, StartPosition = FormStartPosition.CenterScreen,
            MinimizeBox = false, MaximizeBox = false, ShowIcon = false,
            Font = new Font("Microsoft YaHei UI", 9), BackColor = Color.FromArgb(17, 17, 19),
            ForeColor = Color.WhiteSmoke, AutoScaleMode = AutoScaleMode.Dpi
        })
        {
            var title = new Label { Text = "卸载 BatteryTray", AutoSize = true,
                Location = new Point(22, 17), Font = new Font(dialog.Font.FontFamily, 12, FontStyle.Bold) };
            var message = new Label { Text = "将移除程序和快捷方式。默认保留设置和续航记录。",
                AutoSize = true, Location = new Point(23, 55) };
            var path = new Label { Text = Folder, UseMnemonic = false, AutoEllipsis = true,
                ForeColor = Color.Silver, Bounds = new Rectangle(23, 79, 394, 21) };
            var remove = new CheckBox { Text = "同时删除设置和续航记录", AutoSize = true,
                Location = new Point(26, 111) };
            var cancel = new Button { Text = "取消", DialogResult = DialogResult.Cancel,
                Bounds = new Rectangle(232, 151, 88, 34), FlatStyle = FlatStyle.Flat };
            var ok = new Button { Text = "卸载", DialogResult = DialogResult.OK,
                Bounds = new Rectangle(330, 151, 88, 34), FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(0, 230, 118), ForeColor = Color.Black };
            dialog.Controls.AddRange(new Control[] { title, message, path, remove, cancel, ok });
            dialog.CancelButton = cancel;
            bool confirmed = dialog.ShowDialog() == DialogResult.OK;
            settings = remove.Checked;
            return confirmed;
        }
    }

    static void StopInstalledApp()
    {
        foreach (Process p in Process.GetProcessesByName("BatteryTray"))
        using (p)
        {
            try
            {
                if (!Same(p.MainModule.FileName, App)) continue;
                p.Kill();
                p.WaitForExit(5000);
            }
            catch (InvalidOperationException) { } // Already exited.
            catch (System.ComponentModel.Win32Exception) { } // Another user's process.
        }
    }

    static void RemoveShortcut(string path)
    {
        if (!File.Exists(path) || IsLink(path)) return;
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
        if (Same(shell.CreateShortcut(path).TargetPath, App)) File.Delete(path);
    }

    static void RemoveFiles(string path, params string[] names)
    {
        if (!Directory.Exists(path) || IsLink(path)) return;
        foreach (string name in names) File.Delete(Path.Combine(path, name));
        // Leave all other files, including user files in custom install folders.
        try { Directory.Delete(path, false); }
        catch (IOException) { } // Nonempty directory.
    }

    static void ScheduleSelfRemoval()
    {
        // Only the running executable is locked. Never interpolate paths in
        // shell code and never recursively delete the installation directory.
        var start = new ProcessStartInfo {
            FileName = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
            WorkingDirectory = Environment.SystemDirectory, UseShellExecute = false,
            CreateNoWindow = true,
            Arguments = "-NoProfile -NonInteractive -Command \"" +
                "Wait-Process -Id $env:BT_PID -Timeout 30 -ErrorAction SilentlyContinue; " +
                "if (Test-Path -LiteralPath $env:BT_KEY) { exit }; " +
                "for ($i=0; $i -lt 30; $i++) { try { [IO.File]::Delete($env:BT_SELF); break } " +
                "catch { Start-Sleep -Milliseconds 150 } }; " +
                "try { [IO.Directory]::Delete([IO.Path]::GetDirectoryName($env:BT_SELF), $false) } catch {}\""
        };
        start.EnvironmentVariables["BT_PID"] = Process.GetCurrentProcess().Id.ToString();
        start.EnvironmentVariables["BT_SELF"] = Self;
        start.EnvironmentVariables["BT_KEY"] = @"HKCU:\" + Key;
        Process.Start(start).Dispose();
    }

    static void Remove(bool settings)
    {
        CheckInstallation();
        StopInstalledApp();
        File.Delete(App);
        string programs = Path.Combine(Roaming, @"Microsoft\Windows\Start Menu\Programs");
        string menu = Path.Combine(programs, "BatteryTray");
        RemoveShortcut(Path.Combine(menu, "BatteryTray.lnk"));
        RemoveFiles(menu);
        RemoveShortcut(Path.Combine(programs, @"Startup\BatteryTray.lnk"));
        RemoveShortcut(Path.Combine(Environment.GetEnvironmentVariable("USERPROFILE"), @"Desktop\BatteryTray.lnk"));
        if (settings) RemoveFiles(Path.Combine(Roaming, "BatteryTray"), "config.json", "config.tmp",
                                  "mouse-runtime.json", "desktop.log", "status.txt", "batterytray.png");
        RemoveFiles(Path.Combine(Folder, "assets"), "batterytray.ico", "batterytray.png");
        foreach (string name in new[] { "README.md", "check_batterytray.py", "LICENSE", "LICENSE-MIT-legacy.txt" })
            File.Delete(Path.Combine(Folder, name));
        ScheduleSelfRemoval();
        Registry.CurrentUser.DeleteSubKey(Key);
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = Array.Exists(args, a => Same(a, "/quiet") || Same(a, "--quiet"));
        try
        {
            CheckInstallation();
            bool settings = false;
            if (!quiet)
            {
                Application.EnableVisualStyles();
                if (!Confirm(out settings)) return 0;
            }
            Remove(settings);
            return 0;
        }
        catch (Exception e)
        {
            if (!quiet) MessageBox.Show(e.Message, "BatteryTray 卸载失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
