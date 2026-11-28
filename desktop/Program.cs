using System;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

[assembly: AssemblyTitle("词舟 Lingo")]
[assembly: AssemblyProduct("词舟 Lingo")]
[assembly: AssemblyDescription("词舟桌面翻译与词典工作台")]
[assembly: AssemblyVersion("1.0.0.0")]

namespace Cizhou
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try
            {
                Payload.Install();
                AppDomain.CurrentDomain.AssemblyResolve += LoadWebViewAssembly;
                RunWorkbench();
            }
            catch (Exception error)
            {
                MessageBox.Show(error.Message, "词舟 Lingo", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private static Assembly LoadWebViewAssembly(object sender, ResolveEventArgs args)
        {
            string name = new AssemblyName(args.Name).Name;
            if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms")
            {
                return null;
            }
            return Assembly.LoadFrom(Path.Combine(Payload.RuntimeDirectory, name + ".dll"));
        }

        // Register assembly resolution before the JIT sees any WebView2 types.
        [MethodImpl(MethodImplOptions.NoInlining)]
        private static void RunWorkbench()
        {
            CoreWebView2Environment.SetLoaderDllFolderPath(Payload.RuntimeDirectory);
            Application.Run(new WorkbenchWindow());
        }
    }
}
