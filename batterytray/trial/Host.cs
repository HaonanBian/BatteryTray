// Windows-only UI process. The parent owns the tray, settings and all hardware.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

using MessageData = System.Collections.Generic.Dictionary<string, object>;

internal sealed class Desktop : ApplicationContext
{
    private readonly Control dispatcher = new Control();
    private readonly Dictionary<string, Surface> windows = new Dictionary<string, Surface>();
    // Reuse warm views for quick tray clicks. The tray process owns shutdown.
    private readonly System.Windows.Forms.Timer idle = new System.Windows.Forms.Timer { Interval = 10000 };
    private int openId;
    private readonly StreamWriter output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true };
    private readonly JavaScriptSerializer json = new JavaScriptSerializer();
    private readonly string document = File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "ui.html"));
    private CoreWebView2Environment environment;
    private MessageData latest;
    private object updateState;
    private int updateOpenId;
    private bool exiting;
    public string Title { get; private set; }

    [DllImport("user32.dll")]
    private static extern bool SetProcessDpiAwarenessContext(IntPtr context);

    [STAThread]
    static void Main(string[] args)
    {
        if (args.Length < 1 || args.Length > 2) return;
        try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) {}
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        var app = new Desktop();
        app.Title = args.Length == 2 ? args[1] : "BatteryTray 试用版";
        app.dispatcher.CreateControl();
        app.dispatcher.BeginInvoke((Action)(() => app.Start(args[0])));
        Application.Run(app);
    }

    async void Start(string profile)
    {
        try
        {
            idle.Tick += (s, e) => {
                idle.Stop();
                if (exiting) return;
                foreach (var window in windows.Values) if (window.Wanted) return;
                try { output.WriteLine(json.Serialize(new { op = "idle", openId = openId })); }
                catch (IOException) { Quit(); }
            };
            environment = await CoreWebView2Environment.CreateAsync(null, profile);
            new Thread(ReadInput) { IsBackground = true }.Start();
        }
        catch (Exception e) { Fail(e); }
    }

    void ReadInput()
    {
        try
        {
            using (var stream = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8))
            {
                string line;
                while ((line = stream.ReadLine()) != null)
                {
                    string packet = line;
                    dispatcher.BeginInvoke((Action)(() => Receive(packet)));
                }
            }
        }
        catch (IOException) {}
        finally { dispatcher.BeginInvoke((Action)Quit); }
    }

    void Receive(string line)
    {
        if (exiting) return;
        try
        {
            MessageData data = json.Deserialize<MessageData>(line);
            string cmd = (string)data["cmd"];
            if (cmd == "error")
            {
                foreach (var form in windows.Values) if (form.Visible) form.Send(line);
                return;
            }
            // An update can finish before the WebView is ready. Keep its state
            // separate so a device poll cannot replace it or reset other views.
            if (cmd == "updateState" || cmd == "dismissUpdate")
            {
                Surface update;
                if (!windows.TryGetValue("update", out update) || !update.Wanted) return;
                if (cmd == "dismissUpdate") update.Dismiss();
                else
                {
                    updateState = data["updateState"];
                    update.Send(line);
                }
                return;
            }
            latest = data;
            if (cmd == "saved" && windows.ContainsKey("settings")) windows["settings"].Dismiss();
            if (cmd == "home" || cmd == "settings" || cmd == "panel" || cmd == "update")
            {
                if (data.ContainsKey("openId")) openId = Convert.ToInt32(data["openId"]);
                if (cmd == "update")
                {
                    updateOpenId = openId;
                    updateState = data["updateState"];
                    data.Remove("updateState");
                }
                Open(cmd, 0);
            }
            else
                foreach (var form in windows.Values) if (form.Visible) form.Send(line);
        }
        catch (Exception e) { Fail(e); }
    }

    void Open(string key, int tab)
    {
        if (latest == null || exiting) return;
        if (key != "panel" && windows.ContainsKey("panel")) windows["panel"].Dismiss();
        idle.Stop();
        Surface form;
        if (!windows.TryGetValue(key, out form))
        {
            form = new Surface(this, key);
            windows.Add(key, form);
            // A direct WM_CLOSE can close the form instead of hiding it.
            // Never reuse a disposed WebView or count it as an open window.
            form.FormClosed += (s, e) => {
                if (exiting) return;
                windows.Remove(key);
                OnDismissed(key);
            };
            form.Initialize(environment, document);
        }
        if (form.Wanted)
        {
            if (key == "panel") form.Dismiss();
            else form.BringForward();
            return;
        }
        form.Request(tab);
    }

    public void OnDismissed(string key)
    {
        if (exiting) return;
        if (key == "update")
        {
            updateState = null;
            try { output.WriteLine(json.Serialize(new { op = "updateClosed", openId = updateOpenId })); }
            catch (IOException) { Quit(); return; }
        }
        // A window awaiting its first WebView layout is wanted but not visible.
        foreach (var window in windows.Values) if (window.Wanted) return;
        idle.Start();
    }

    public string Snapshot(string key, int tab)
    {
        var state = new MessageData(latest);
        state["cmd"] = "open";
        state["view"] = key;
        state["tab"] = tab;
        state["resized"] = windows[key].UserSized;
        if (key == "update") state["updateState"] = updateState;
        return json.Serialize(state);
    }

    public void FromPage(Surface form, string line)
    {
        if (exiting || line.Length > 16384) return;
        var data = json.Deserialize<MessageData>(line);
        string op = (string)data["op"];
        switch (op)
        {
            case "ready": form.Ready(); break;
            case "size": form.Fit(Convert.ToInt32(data["height"])); break;
            case "move": form.DragTitle(); break;
            case "resize": form.DragEdge(data["edge"] as string); break;
            case "hide": form.Dismiss(); break;
            case "home": Open("home", 0); break;
            case "settings": Open("settings", 0); break;
            case "devices": Open("settings", 1); break;
            case "updateAction":
                if (form.Wanted && windows.ContainsKey("update") && windows["update"] == form)
                    output.WriteLine(line);
                break;
            case "save": case "rename": case "refresh": case "mouse": case "diagnose": case "update":
                output.WriteLine(line);
                break;
            case "fatal": Fail(new Exception(Convert.ToString(data["message"]))); break;
        }
    }

    public void Fail(Exception e)
    {
        if (exiting) return;
        try { output.WriteLine(json.Serialize(new { op = "fatal", message = e.ToString() })); }
        catch (IOException) {}
        Quit();
    }

    private void Quit()
    {
        if (exiting) return;
        exiting = true;
        idle.Dispose();
        foreach (var form in windows.Values) form.Dispose();
        ExitThread();
    }
}

internal sealed class Surface : Form
{
    private readonly Desktop app;
    private readonly string key;
    private readonly WebView2 web = new WebView2 { Dock = DockStyle.Fill, AllowExternalDrop = false };
    private bool ready, positioned;
    private Point anchor;
    private int tab;
    public bool Wanted { get; private set; }
    public bool UserSized { get; private set; }

    [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool ReleaseCapture();
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr hwnd, int msg, IntPtr w, IntPtr l);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd, int index, ref int value, int bytes);

    public Surface(Desktop app, string key)
    {
        this.app = app;
        this.key = key;
        Text = app.Title + " · " + (key == "home" ? "我的设备" : key == "settings" ? "设置" :
                                    key == "update" ? "检查更新" : "电量");
        AutoScaleMode = AutoScaleMode.None;
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        ShowInTaskbar = key != "panel";
        TopMost = key == "panel";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BackColor = Color.FromArgb(33, 38, 48);
        web.DefaultBackgroundColor = BackColor;
        Controls.Add(web);
        Location = Screen.FromPoint(Cursor.Position).WorkingArea.Location;
        if (key == "panel")
        {
            // Avoid WinForms tabbing into the first device on first Show().
            // BringForward still focuses the WebView for keyboard navigation.
            web.TabStop = false;
            int preference = 2; // DWMWCP_ROUND
            DwmSetWindowAttribute(Handle, 33, ref preference, 4);
        }
        else
        {
            ClientSizeChanged += (s, e) => RoundCorners();
            DpiChanged += (s, e) => { SetMinimum(); RoundCorners(); };
            SetMinimum();
        }
        ClientSize = new Size(PreferredWidth(), 300);
        FormClosing += (s, e) => {
            if (e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; Dismiss(); }
        };
        if (key == "panel") Deactivate += (s, e) => Dismiss();
    }

    int Physical(int cssPixels)
    {
        return (int)Math.Ceiling(cssPixels * GetDpiForWindow(Handle) / 96.0);
    }

    void RoundCorners()
    {
        int w = ClientSize.Width, h = ClientSize.Height;
        int r = Math.Min(Physical(16), Math.Min(w, h) / 2);
        if (r == 0 || WindowState == FormWindowState.Minimized) return;

        // Mirror the same pixel-centred arc on all four corners. The form
        // owns the region and replaces it when the WebView changes height.
        var outline = new Region(new Rectangle(0, r, w, h - 2 * r));
        for (int y = 0; y < r; y++)
        {
            double dy = r - y - 0.5;
            int inset = (int)Math.Round(r - Math.Sqrt(r * r - dy * dy));
            outline.Union(new Rectangle(inset, y, w - 2 * inset, 1));
            outline.Union(new Rectangle(inset, h - 1 - y, w - 2 * inset, 1));
        }
        Region = outline;
    }

    int PreferredWidth()
    {
        return Physical(key == "panel" ? 386 : key == "settings" ? 740 : 438);
    }

    void SetMinimum()
    {
        var area = Screen.FromControl(this).WorkingArea;
        int width = key == "settings" ? 360 : key == "update" ? 340 : 320;
        int height = key == "settings" ? 300 : key == "update" ? 240 : 220;
        MinimumSize = new Size(Math.Min(Physical(width), area.Width - 16),
                               Math.Min(Physical(height), area.Height - 16));
    }

    public async void Initialize(CoreWebView2Environment env, string document)
    {
        try
        {
            var handle = web.Handle;
            await web.EnsureCoreWebView2Async(env);
            if (IsDisposed) return;
            var core = web.CoreWebView2;
            var settings = core.Settings;
            settings.AreDefaultContextMenusEnabled = false;
            settings.AreDevToolsEnabled = false;
            settings.AreHostObjectsAllowed = false;
            settings.AreBrowserAcceleratorKeysEnabled = false;
            settings.IsZoomControlEnabled = false;
            settings.IsStatusBarEnabled = false;
            settings.IsSwipeNavigationEnabled = false;
            core.NewWindowRequested += (s, e) => e.Handled = true;
            // NavigateToString starts with an internal data URL and commits
            // as about:blank. Permit this single document and no later links.
            bool firstNavigation = true;
            core.NavigationStarting += (s, e) => {
                e.Cancel = !firstNavigation || !(e.Uri == "about:blank" ||
                    e.Uri.StartsWith("data:text/html;", StringComparison.OrdinalIgnoreCase));
                firstNavigation = false;
            };
            core.NavigationCompleted += (s, e) => {
                if (!ready && !e.IsSuccess) app.Fail(new Exception("初始界面加载失败 " + e.WebErrorStatus));
            };
            core.PermissionRequested += (s, e) => e.State = CoreWebView2PermissionState.Deny;
            core.WebMessageReceived += (s, e) => {
                if (e.Source != "about:blank") return;
                try { app.FromPage(this, e.WebMessageAsJson); }
                catch (Exception ex) { app.Fail(ex); }
            };
            core.ProcessFailed += (s, e) => {
                if (!IsDisposed && (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                                    e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited))
                    app.Fail(new Exception(e.ProcessFailedKind.ToString()));
            };
            core.NavigateToString(document);
        }
        catch (Exception e) { if (!IsDisposed) app.Fail(e); }
    }

    public void Request(int tab)
    {
        Wanted = true;
        this.tab = tab;
        anchor = Cursor.Position;
        if (key == "panel" || !positioned) Location = Screen.FromPoint(anchor).WorkingArea.Location;
        if (ready) Send(app.Snapshot(key, tab));
    }

    public void Ready()
    {
        ready = true;
        if (Wanted) Send(app.Snapshot(key, tab));
    }

    public void Send(string packet)
    {
        if (ready && Wanted) web.CoreWebView2.PostWebMessageAsJson(packet);
    }

    public void Fit(int height)
    {
        if (!Wanted || !ready || (UserSized && Visible)) return;
        var cursor = anchor;
        var area = (key == "panel" || !positioned ? Screen.FromPoint(cursor) : Screen.FromControl(this)).WorkingArea;
        int width = Math.Min(UserSized ? Width : PreferredWidth(), area.Width - 16);
        int h = Math.Min(UserSized ? Height : Physical(Math.Max(60, Math.Min(height, 12000))), area.Height - 16);
        int x = positioned ? Left : area.Left + (area.Width - width) / 2;
        int y = positioned ? Top : area.Top + (area.Height - h) / 2;
        if (key == "panel")
        {
            x = cursor.X - width / 2;
            y = cursor.Y - h - 12;
            if (y < area.Top) y = cursor.Y + 12;
        }
        x = Math.Max(area.Left + 8, Math.Min(x, area.Right - width - 8));
        y = Math.Max(area.Top + 8, Math.Min(y, area.Bottom - h - 8));
        Bounds = new Rectangle(x, y, width, h);
        positioned = true;
        if (!Visible)
        {
            Show();
            BringForward();
        }
    }

    public void BringForward()
    {
        if (!Visible) return;
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Activate();
        SetForegroundWindow(Handle);
        web.Focus();
    }

    // WebView2 covers the entire client area, including the resize grips.
    // Hand the drag to Windows so capture, constraints and Escape work normally.
    private static readonly string[] edges = { "w", "e", "n", "nw", "ne", "s", "sw", "se" };

    public void DragEdge(string edge)
    {
        int index = Array.IndexOf(edges, edge);
        if (index >= 0) StartDrag(10 + index); // HTLEFT through HTBOTTOMRIGHT
    }

    public void DragTitle() { StartDrag(2); } // HTCAPTION

    void StartDrag(int hit)
    {
        if (key == "panel" || !Visible || (MouseButtons & MouseButtons.Left) == 0) return;
        Point p = Cursor.Position;
        ReleaseCapture();
        PostMessage(Handle, 0x00A1, new IntPtr(hit), new IntPtr((p.Y << 16) | (p.X & 0xffff)));
    }

    protected override void WndProc(ref Message m)
    {
        // WM_SIZING only occurs during an interactive resize, never for
        // a title drag, DPI adjustment or the initial content measurement.
        if (m.Msg == 0x0214 && !UserSized && key != "panel")
        {
            UserSized = true;
            Send("{\"cmd\":\"resized\"}");
        }
        base.WndProc(ref m);
    }

    public void Dismiss()
    {
        if (!Wanted) return;
        Wanted = false;
        Hide();
        app.OnDismissed(key);
    }
}
