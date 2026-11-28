using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

namespace Cizhou
{
    internal static class Backend
    {
        private const string ReadyPrefix = "CIZHOU_READY ";
        internal static readonly string ProjectDirectory = ResolveProjectDirectory();

        private static string ResolveProjectDirectory()
        {
            string source = Environment.GetEnvironmentVariable("CIZHOU_PROJECT_DIR");
            if (string.IsNullOrWhiteSpace(source) || !File.Exists(Path.Combine(source, "compose.yaml")))
            {
                return Payload.ProjectDirectory;
            }
            return Path.GetFullPath(source);
        }

        internal static async Task<Uri> StartAsync()
        {
            var launcher = new ProcessStartInfo
            {
                FileName = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
                Arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File start-windows.ps1 -NoBrowser",
                WorkingDirectory = Payload.ProjectDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            launcher.EnvironmentVariables["CIZHOU_PROJECT_DIR"] = ProjectDirectory;

            using (Process process = Process.Start(launcher))
            {
                Task<string> readOutput = process.StandardOutput.ReadToEndAsync();
                Task<string> readErrors = process.StandardError.ReadToEndAsync();
                await Task.Run(() => process.WaitForExit());
                string output = await readOutput;
                string errors = await readErrors;
                string[] lines = output.Split('\n').Select(line => line.Trim())
                    .Where(line => line.Length > 0).ToArray();
                string readyLine = lines.LastOrDefault(line => line.StartsWith(ReadyPrefix, StringComparison.Ordinal));

                Uri address;
                if (process.ExitCode == 0 && readyLine != null &&
                    Uri.TryCreate(readyLine.Substring(ReadyPrefix.Length), UriKind.Absolute, out address) &&
                    address.Scheme == Uri.UriSchemeHttp && address.Host == "127.0.0.1" &&
                    address.UserInfo.Length == 0 && address.PathAndQuery == "/" && address.Fragment.Length == 0)
                {
                    return address;
                }

                string log = Path.Combine(Payload.AppData, "startup.log");
                File.WriteAllText(log, output + Environment.NewLine + errors);
                string detail = lines.LastOrDefault() ?? "词舟后端启动失败。";
                throw new InvalidOperationException(detail + "\n启动日志保存于 " + log);
            }
        }
    }
}
