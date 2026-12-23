// Muse 리모컨 for Windows: a window and a tray icon around the web app. Built by build.ps1.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

static class Program
{
    [STAThread]
    static void Main()
    {
        bool first;
        using (var show = new EventWaitHandle(false, EventResetMode.AutoReset, "MuseRemoteApp.Show", out first))
        {
            if (!first) { show.Set(); return; }  // already running: bring that window up
            Application.EnableVisualStyles();
            Application.Run(new MainWindow(show));
        }
    }
}

class MainWindow : Form
{
    // One address per line, tried in order: the Mac hub, then the PC itself.
    readonly string[] urls = File.ReadAllLines(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "urls.txt"));
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    readonly Label message = new Label
    {
        Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
        Font = new Font("Malgun Gothic", 12), Text = "연결하는 중이에요"
    };
    readonly System.Windows.Forms.Timer retry = new System.Windows.Forms.Timer { Interval = 5000 };
    readonly NotifyIcon tray;
    Uri home;
    bool quitting, searching;

    public MainWindow(EventWaitHandle show)
    {
        Text = "Muse 리모컨";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(480, 860);
        MinimumSize = new Size(360, 480);
        StartPosition = FormStartPosition.CenterScreen;
        view.Visible = false;
        Controls.Add(view);
        Controls.Add(message);

        var menu = new ContextMenuStrip();
        menu.Items.Add("열기", null, delegate { ShowWindow(); });
        menu.Items.Add("완전히 닫기", null, delegate { quitting = true; Close(); });
        tray = new NotifyIcon { Icon = Icon, Text = Text, Visible = true, ContextMenuStrip = menu };
        tray.MouseClick += delegate(object s, MouseEventArgs e) { if (e.Button == MouseButtons.Left) ShowWindow(); };

        retry.Tick += delegate { Connect(); };
        ThreadPool.RegisterWaitForSingleObject(show, delegate { BeginInvoke((Action)ShowWindow); }, null, -1, false);
        Load += async delegate
        {
            try
            {
                string data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "MuseRemoteApp");
                await view.EnsureCoreWebView2Async(await CoreWebView2Environment.CreateAsync(null, data, null));
            }
            catch (Exception err) { message.Text = "화면을 열지 못했어요.\n" + err.Message; return; }
            view.CoreWebView2.Settings.AreDevToolsEnabled = false;
            view.CoreWebView2.NewWindowRequested += delegate(object s, CoreWebView2NewWindowRequestedEventArgs e) { e.Handled = true; };
            view.CoreWebView2.NavigationStarting += delegate(object s, CoreWebView2NavigationStartingEventArgs e)
            {
                if (home == null || new Uri(e.Uri).Authority != home.Authority) e.Cancel = true;
            };
            view.CoreWebView2.NavigationCompleted += delegate(object s, CoreWebView2NavigationCompletedEventArgs e)
            {
                view.Visible = e.IsSuccess;
                if (!e.IsSuccess) Lost();
            };
            Connect();
        };
    }

    async void Connect()
    {
        if (searching) return;
        searching = true;
        retry.Stop();
        foreach (string line in urls)
        {
            string url = line.Trim();
            if (url.Length == 0 || !await Answers(url)) continue;
            home = new Uri(url);
            view.CoreWebView2.Navigate(url);
            searching = false;
            return;
        }
        searching = false;
        Lost();
    }

    static async System.Threading.Tasks.Task<bool> Answers(string url)
    {
        try
        {
            var request = (HttpWebRequest)WebRequest.Create(url);
            request.Proxy = null;
            var answer = request.GetResponseAsync();
            if (await System.Threading.Tasks.Task.WhenAny(answer, System.Threading.Tasks.Task.Delay(4000)) != answer)
            {
                request.Abort();
                return false;
            }
            using (var response = (HttpWebResponse)await answer) return response.StatusCode == HttpStatusCode.OK;
        }
        catch (WebException) { return false; }
    }

    void Lost()
    {
        message.Text = "연결할 수 없어요.\nTailscale이 켜져 있는지 확인해 주세요.\n5초마다 다시 시도해요.";
        retry.Start();
    }

    void ShowWindow()
    {
        Show();
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Activate();
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (!quitting && e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; Hide(); return; }
        tray.Visible = false;
        base.OnFormClosing(e);
    }
}
