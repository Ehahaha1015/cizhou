using System;
using System.IO;
using System.Reflection;

namespace Cizhou
{
    internal static class Payload
    {
        private const string ResourcePrefix = "payload/";
        private static readonly Assembly Bundle = typeof(Payload).Assembly;

        internal static readonly string AppData = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Cizhou");
        private static readonly string InstallDirectory = Path.Combine(
            AppData, "app-" + Bundle.ManifestModule.ModuleVersionId.ToString("N"));
        internal static readonly string ProjectDirectory = Path.Combine(InstallDirectory, "backend");
        internal static readonly string RuntimeDirectory = Path.Combine(InstallDirectory, "runtime");

        internal static void Install()
        {
            if (Directory.Exists(InstallDirectory))
            {
                return;
            }

            string staging = Path.Combine(AppData, Guid.NewGuid().ToString("N") + ".tmp");
            Directory.CreateDirectory(staging);
            try
            {
                foreach (string name in Bundle.GetManifestResourceNames())
                {
                    if (!name.StartsWith(ResourcePrefix, StringComparison.Ordinal))
                    {
                        continue;
                    }
                    string destination = Path.Combine(staging, name.Substring(ResourcePrefix.Length));
                    Directory.CreateDirectory(Path.GetDirectoryName(destination));
                    using (Stream source = Bundle.GetManifestResourceStream(name))
                    using (FileStream target = File.Create(destination))
                    {
                        source.CopyTo(target);
                    }
                }
                MoveIntoPlace(staging);
            }
            finally
            {
                if (Directory.Exists(staging))
                {
                    Directory.Delete(staging, recursive: true);
                }
            }
        }

        private static void MoveIntoPlace(string staging)
        {
            try
            {
                Directory.Move(staging, InstallDirectory);
            }
            catch (IOException)
            {
                if (!Directory.Exists(InstallDirectory))
                {
                    throw;
                }
            }
        }
    }
}
