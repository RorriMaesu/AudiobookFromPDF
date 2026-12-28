using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text.Json;
using Microsoft.Win32;

namespace AudiobookFromPDFSetup;

public sealed record DriveEntry(
    string Letter,
    string RootPath,
    string VolumeLabel,
    double FreeGb,
    double TotalGb,
    bool IsSystemDrive)
{
    public string DisplayLabel
    {
        get
        {
            var label = string.IsNullOrWhiteSpace(VolumeLabel)
                ? (IsSystemDrive ? "Windows" : "Local Disk")
                : VolumeLabel;
            var sys = IsSystemDrive ? " (Windows drive)" : "";
            var rec = !IsSystemDrive && FreeGb >= 10.0 ? "   ·   Recommended" : "";
            return $"{Letter}  {label}{sys}   —   {FreeGb:F1} GB free of {TotalGb:F0} GB{rec}";
        }
    }
}

public sealed class InstallOptions
{
    public required string InstallDir { get; init; }
    public required string DataDir { get; init; }
    public required string ModelsDir { get; init; }
    public bool CreateDesktopShortcut { get; init; } = true;
    public bool CreateStartMenuShortcut { get; init; } = true;
}

public static class InstallerEngine
{
    private const string AppName = "AudiobookFromPDF";
    private const string AppVersion = "1.0.0";
    private const string PayloadResourceName = "AudiobookFromPDF-Payload.zip";
    private const string UninstallSubKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\AudiobookFromPDF";

    public static List<DriveEntry> ListLocalDrives()
    {
        var sysDrive = (Environment.GetEnvironmentVariable("SystemDrive") ?? "C:").TrimEnd('\\');
        var list = new List<DriveEntry>();
        foreach (var d in DriveInfo.GetDrives())
        {
            if (d.DriveType != DriveType.Fixed || !d.IsReady)
                continue;
            var letter = d.Name.TrimEnd('\\');
            bool isSys = letter.Equals(sysDrive, StringComparison.OrdinalIgnoreCase)
                || letter.Equals("C:", StringComparison.OrdinalIgnoreCase);
            list.Add(new DriveEntry(
                letter,
                d.RootDirectory.FullName,
                d.VolumeLabel,
                d.AvailableFreeSpace / (double)(1024L * 1024L * 1024L),
                d.TotalSize / (double)(1024L * 1024L * 1024L),
                isSys));
        }
        return list
            .OrderBy(d => d.IsSystemDrive ? 1 : 0)
            .ThenByDescending(d => d.FreeGb)
            .ToList();
    }

    public static string DefaultInstallDir()
    {
        var drives = ListLocalDrives();
        var nonSys = drives.FirstOrDefault(d => !d.IsSystemDrive && d.FreeGb >= 10.0);
        if (nonSys != null)
            return Path.Combine(nonSys.RootPath, AppName);
        return Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Programs",
            AppName);
    }

    public static string DefaultDataDirFor(string installDir)
    {
        var full = Path.GetFullPath(installDir);
        var progFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        var localPrograms = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs");
        if (full.StartsWith(progFiles, StringComparison.OrdinalIgnoreCase)
            || full.StartsWith(localPrograms, StringComparison.OrdinalIgnoreCase))
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), AppName);
        }
        return Path.Combine(full, "Library");
    }

    public static double FreeGigabytesFor(string path)
    {
        try
        {
            var root = Path.GetPathRoot(Path.GetFullPath(path));
            if (string.IsNullOrEmpty(root))
                return -1;
            var di = new DriveInfo(root);
            return di.IsReady ? di.AvailableFreeSpace / (double)(1024L * 1024L * 1024L) : -1;
        }
        catch
        {
            return -1;
        }
    }

    private static Stream OpenPayloadStream()
    {
        var asm = Assembly.GetExecutingAssembly();
        var embedded = asm.GetManifestResourceStream(PayloadResourceName);
        if (embedded != null)
            return embedded;

        var baseDir = AppContext.BaseDirectory;
        foreach (var candidate in new[]
        {
            Path.Combine(baseDir, PayloadResourceName),
            Path.Combine(baseDir, "AudiobookFromPDF-Portable-win-x64.zip"),
        })
        {
            if (File.Exists(candidate))
                return File.OpenRead(candidate);
        }
        throw new FileNotFoundException("Installation archive could not be found inside Setup.");
    }

    public static Task<string> InstallAsync(InstallOptions options, IProgress<(int percent, string message)>? progress = null)
    {
        return Task.Run(() =>
        {
            var installDir = Path.GetFullPath(options.InstallDir);
            var dataDir = Path.GetFullPath(options.DataDir);
            var modelsDir = Path.GetFullPath(options.ModelsDir);

            progress?.Report((2, "Checking destination folders…"));
            Directory.CreateDirectory(installDir);
            Directory.CreateDirectory(dataDir);
            Directory.CreateDirectory(modelsDir);

            // Verify write permissions upfront before extracting.
            VerifyWritable(installDir);
            VerifyWritable(dataDir);
            VerifyWritable(modelsDir);

            long totalInstalledBytes = 0;
            using (var payload = OpenPayloadStream())
            using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
            {
                var entries = archive.Entries.Where(e => !string.IsNullOrEmpty(e.Name)).ToList();
                int count = Math.Max(1, entries.Count);
                var normalizedRoot = installDir.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
                    + Path.DirectorySeparatorChar;

                for (int i = 0; i < entries.Count; i++)
                {
                    var entry = entries[i];
                    // Never drop portable.flag into an installed layout; installed mode stores config in LocalAppData.
                    if (entry.FullName.Equals("portable.flag", StringComparison.OrdinalIgnoreCase))
                        continue;

                    var targetPath = Path.GetFullPath(Path.Combine(installDir, entry.FullName));
                    if (!targetPath.StartsWith(normalizedRoot, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidOperationException($"Unsafe archive path: {entry.FullName}");

                    var parent = Path.GetDirectoryName(targetPath);
                    if (!string.IsNullOrEmpty(parent))
                        Directory.CreateDirectory(parent);

                    entry.ExtractToFile(targetPath, overwrite: true);
                    totalInstalledBytes += entry.Length;

                    if (i % 15 == 0 || i == entries.Count - 1)
                    {
                        int pct = 5 + (int)(85.0 * (i + 1) / count);
                        progress?.Report((pct, $"Installing files ({i + 1} / {entries.Count}): {entry.Name}"));
                    }
                }
            }

            var exePath = Path.Combine(installDir, "AudiobookFromPDF.exe");
            if (!File.Exists(exePath))
                throw new FileNotFoundException($"Expected application binary was not found after extraction: {exePath}");

            progress?.Report((92, "Saving storage and model folder preferences…"));
            WriteBootstrapConfig(installDir, dataDir, modelsDir);

            if (options.CreateDesktopShortcut)
            {
                progress?.Report((94, "Creating Desktop shortcut…"));
                var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                ShortcutHelper.CreateShortcut(
                    Path.Combine(desktop, $"{AppName}.lnk"),
                    exePath,
                    installDir,
                    "Local Audiobook Studio for Windows");
            }

            if (options.CreateStartMenuShortcut)
            {
                progress?.Report((96, "Creating Start Menu shortcut…"));
                var programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                var folder = Path.Combine(programs, AppName);
                Directory.CreateDirectory(folder);
                ShortcutHelper.CreateShortcut(
                    Path.Combine(folder, $"{AppName}.lnk"),
                    exePath,
                    installDir,
                    "Local Audiobook Studio for Windows");
            }

            progress?.Report((98, "Registering Windows Apps uninstall entry…"));
            RegisterUninstaller(installDir, exePath, totalInstalledBytes);

            progress?.Report((100, "AudiobookFromPDF is ready!"));
            return exePath;
        });
    }

    private static void VerifyWritable(string folder)
    {
        var probe = Path.Combine(folder, $".setup-probe-{Environment.ProcessId}");
        File.WriteAllText(probe, "ok");
        File.Delete(probe);
    }

    private static void WriteBootstrapConfig(string installDir, string dataDir, string modelsDir)
    {
        var payload = new Dictionary<string, string>
        {
            ["data_dir"] = dataDir,
            ["models_dir"] = modelsDir,
        };
        var json = JsonSerializer.Serialize(payload, new JsonSerializerOptions { WriteIndented = true });
        var localApp = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (string.IsNullOrWhiteSpace(localApp))
            localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        try
        {
            var cfgDir = Path.Combine(localApp, AppName);
            Directory.CreateDirectory(cfgDir);
            var cfgPath = Path.Combine(cfgDir, "config.json");
            var tmp = cfgPath + ".writing";
            File.WriteAllText(tmp, json);
            File.Move(tmp, cfgPath, overwrite: true);
        }
        catch
        {
            // Fallback beside the installed executable if LocalAppData is restricted.
            var fallback = Path.Combine(installDir, "studio-config.json");
            File.WriteAllText(fallback, json);
        }
    }

    private static void RegisterUninstaller(string installDir, string exePath, long installedBytes)
    {
        try
        {
            var uninstallScript = Path.Combine(installDir, "Uninstall-AudiobookFromPDF.cmd");
            var desktopLink = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                $"{AppName}.lnk");
            var startMenuDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                AppName);

            var script = string.Join("\r\n", new[]
            {
                "@echo off",
                "setlocal",
                "echo Removing AudiobookFromPDF application files...",
                "echo Your audiobooks and downloaded AI models in your Library folder will NOT be deleted.",
                $"if exist \"{desktopLink}\" del /f /q \"{desktopLink}\"",
                $"if exist \"{startMenuDir}\" rmdir /s /q \"{startMenuDir}\"",
                $"reg delete \"HKCU\\{UninstallSubKey}\" /f >nul 2>&1",
                $"start \"\" /b cmd /c \"ping 127.0.0.1 -n 2 >nul & rmdir /s /q \\\"{installDir}\\\"\"",
                "exit /b 0",
            });
            File.WriteAllText(uninstallScript, script);

            using var key = Registry.CurrentUser.CreateSubKey(UninstallSubKey);
            key.SetValue("DisplayName", AppName);
            key.SetValue("DisplayVersion", AppVersion);
            key.SetValue("Publisher", "Andrew J. Green");
            key.SetValue("InstallLocation", installDir);
            key.SetValue("DisplayIcon", exePath);
            key.SetValue("UninstallString", $"\"{uninstallScript}\"");
            key.SetValue("EstimatedSize", (int)Math.Max(1, installedBytes / 1024), RegistryValueKind.DWord);
            key.SetValue("NoModify", 1, RegistryValueKind.DWord);
            key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
        catch
        {
            // Registry write is best-effort so installation never fails in restricted environments.
        }
    }

    public static async Task<int> HandleSilentInstallAsync(string[] args)
    {
        try
        {
            var installDir = GetArg(args, "--install-dir") ?? DefaultInstallDir();
            var dataDir = GetArg(args, "--data-dir") ?? DefaultDataDirFor(installDir);
            var modelsDir = GetArg(args, "--models-dir") ?? Path.Combine(dataDir, "models");
            bool noShortcuts = args.Any(a => a.Equals("--no-shortcuts", StringComparison.OrdinalIgnoreCase));
            await InstallAsync(new InstallOptions
            {
                InstallDir = installDir,
                DataDir = dataDir,
                ModelsDir = modelsDir,
                CreateDesktopShortcut = !noShortcuts,
                CreateStartMenuShortcut = !noShortcuts,
            });
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.ToString());
            return 1;
        }
    }

    public static Task<int> HandleUninstallArgsAsync(string[] args)
    {
        return Task.Run(() =>
        {
            try
            {
                var target = GetArg(args, "--uninstall");
                if (!string.IsNullOrWhiteSpace(target) && Directory.Exists(target))
                {
                    var full = Path.GetFullPath(target);
                    if (File.Exists(Path.Combine(full, "AudiobookFromPDF.exe")))
                        Directory.Delete(full, recursive: true);
                }
                try { Registry.CurrentUser.DeleteSubKeyTree(UninstallSubKey, throwOnMissingSubKey: false); } catch { }
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.ToString());
                return 1;
            }
        });
    }

    private static string? GetArg(string[] args, string flag)
    {
        for (int i = 0; i < args.Length - 1; i++)
        {
            if (args[i].Equals(flag, StringComparison.OrdinalIgnoreCase))
                return args[i + 1];
        }
        return null;
    }
}
