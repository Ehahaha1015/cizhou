using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Cizhou
{
    internal sealed class WorkbenchWindow : Form
    {
        private static readonly Color Canvas = Color.FromArgb(246, 247, 242);
        private static readonly Color Forest = Color.FromArgb(31, 90, 69);

        private readonly WebView2 webView = new WebView2 { Dock = DockStyle.Fill, Visible = false };
        private readonly Panel startup = new Panel { Dock = DockStyle.Fill, BackColor = Canvas };
        private readonly Label message = new Label
        {
            AutoSize = true,
            MaximumSize = new Size(570, 0),
            Font = new Font("Microsoft YaHei UI", 10),
            ForeColor = Color.FromArgb(56, 76, 68),
            Margin = new Padding(3, 12, 3, 14)
        };
        private readonly ProgressBar progress = new ProgressBar { Style = ProgressBarStyle.Marquee, Width = 290 };
        private readonly Button retry = new Button { Text = "重试", AutoSize = true, Visible = false };
        private readonly ToolStripMenuItem reconnect = new ToolStripMenuItem("重新连接") { ShortcutKeys = Keys.F5 };
        private Uri address;
        private bool connecting;

        internal WorkbenchWindow()
        {
            Text = "词舟 Lingo";
            MinimumSize = new Size(820, 610);
            Size = new Size(1260, 880);
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Canvas;
            Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);

            var openFolder = new ToolStripMenuItem("打开后端目录");
            var menu = new MenuStrip();
            var appMenu = new ToolStripMenuItem("应用");
            appMenu.DropDownItems.AddRange(new ToolStripItem[] { reconnect, openFolder });
            menu.Items.Add(appMenu);
            MainMenuStrip = menu;
            Controls.Add(webView);
            Controls.Add(startup);
            Controls.Add(menu);

            var centered = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 1 };
            var card = new FlowLayoutPanel
            {
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                FlowDirection = FlowDirection.TopDown,
                WrapContents = false,
                Anchor = AnchorStyles.None,
                Padding = new Padding(18)
            };
            var heading = new Label
            {
                Text = "词舟 Lingo",
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 23, FontStyle.Bold),
                ForeColor = Forest
            };
            card.Controls.AddRange(new Control[] { heading, message, progress, retry });
            centered.Controls.Add(card, 0, 0);
            startup.Controls.Add(centered);

            Shown += async (sender, args) => await ConnectAsync();
            retry.Click += async (sender, args) => await ConnectAsync();
            reconnect.Click += async (sender, args) => await ConnectAsync();
            openFolder.Click += (sender, args) =>
                Process.Start(new ProcessStartInfo(Backend.ProjectDirectory) { UseShellExecute = true });
        }

        private async Task ConnectAsync()
        {
            if (connecting)
            {
                return;
            }
            connecting = true;
            reconnect.Enabled = false;
            startup.Visible = true;
            webView.Visible = false;
            retry.Visible = false;
            progress.Visible = true;
            message.Text = "正在连接本地服务。首次启动可能需要构建 Docker 镜像，请稍候。";

            try
            {
                await InitializeWebViewAsync();
                address = await Backend.StartAsync();
                await NavigateAsync();
                webView.Visible = true;
                startup.Visible = false;
            }
            catch (WebView2RuntimeNotFoundException)
            {
                ShowFailure("请安装 Microsoft Edge WebView2 Runtime，然后点击重试。");
            }
            catch (Exception error)
            {
                ShowFailure(error.Message);
            }
            finally
            {
                reconnect.Enabled = true;
                connecting = false;
            }
        }

        private async Task InitializeWebViewAsync()
        {
            if (webView.CoreWebView2 != null)
            {
                return;
            }
            var environment = await CoreWebView2Environment.CreateAsync(
                userDataFolder: Path.Combine(Payload.AppData, "WebView2"));
            await webView.EnsureCoreWebView2Async(environment);
            CoreWebView2 core = webView.CoreWebView2;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.NavigationStarting += (sender, args) =>
            {
                Uri destination;
                args.Cancel = address == null || !Uri.TryCreate(args.Uri, UriKind.Absolute, out destination)
                    || destination.GetLeftPart(UriPartial.Authority) != address.GetLeftPart(UriPartial.Authority);
            };
            core.NewWindowRequested += (sender, args) => args.Handled = true;
        }

        private async Task NavigateAsync()
        {
            var completion = new TaskCompletionSource<CoreWebView2NavigationCompletedEventArgs>(
                TaskCreationOptions.RunContinuationsAsynchronously);
            EventHandler<CoreWebView2NavigationCompletedEventArgs> handler =
                (sender, args) => completion.TrySetResult(args);

            webView.NavigationCompleted += handler;
            try
            {
                webView.CoreWebView2.Navigate(address.AbsoluteUri);
                Task finished = await Task.WhenAny(completion.Task, Task.Delay(TimeSpan.FromSeconds(20)));
                if (finished != completion.Task)
                {
                    throw new TimeoutException("工作台加载超时，请重试。");
                }
                var result = await completion.Task;
                if (!result.IsSuccess)
                {
                    throw new InvalidOperationException("工作台加载失败（" + result.WebErrorStatus + "）。");
                }
            }
            finally
            {
                webView.NavigationCompleted -= handler;
            }
        }

        private void ShowFailure(string detail)
        {
            message.Text = detail;
            progress.Visible = false;
            retry.Visible = true;
        }
    }
}
