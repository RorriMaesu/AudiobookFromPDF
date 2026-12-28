using System.Windows;

namespace AudiobookFromPDFSetup;

public partial class App : System.Windows.Application
{
    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var args = e.Args;

        if (args.Any(a => a.Equals("--uninstall", StringComparison.OrdinalIgnoreCase)))
        {
            var code = await InstallerEngine.HandleUninstallArgsAsync(args);
            Shutdown(code);
            return;
        }

        if (args.Any(a => a.Equals("--silent", StringComparison.OrdinalIgnoreCase)))
        {
            var code = await InstallerEngine.HandleSilentInstallAsync(args);
            Shutdown(code);
            return;
        }

        var window = new MainWindow();
        MainWindow = window;
        ShutdownMode = ShutdownMode.OnMainWindowClose;
        window.Show();
    }
}
