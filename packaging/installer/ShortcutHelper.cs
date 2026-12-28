using System.Diagnostics;
using System.IO;

namespace AudiobookFromPDFSetup;

public static class ShortcutHelper
{
    public static void CreateShortcut(string shortcutPath, string targetExePath, string workingDirectory, string description)
    {
        var parent = Path.GetDirectoryName(shortcutPath);
        if (!string.IsNullOrEmpty(parent))
            Directory.CreateDirectory(parent);

        var psi = new ProcessStartInfo
        {
            FileName = targetExePath,
            WorkingDirectory = workingDirectory,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        psi.ArgumentList.Add("--create-shortcut");
        psi.ArgumentList.Add(shortcutPath);

        using var proc = Process.Start(psi);
        proc?.WaitForExit(15000);
    }
}
