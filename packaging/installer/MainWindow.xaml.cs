using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;

namespace AudiobookFromPDFSetup;

public partial class MainWindow : Window
{
    private readonly List<DriveEntry> _drives = new();
    private bool _installing;

    public MainWindow()
    {
        InitializeComponent();
        LoadDrives();
    }

    private void LoadDrives()
    {
        _drives.Clear();
        _drives.AddRange(InstallerEngine.ListLocalDrives());
        DriveList.Items.Clear();
        foreach (var d in _drives)
        {
            DriveList.Items.Add(d.DisplayLabel);
        }
        if (_drives.Count > 0)
        {
            DriveList.SelectedIndex = 0;
        }
        else
        {
            var fallback = InstallerEngine.DefaultInstallDir();
            InstallDirBox.Text = fallback;
            DataDirBox.Text = Path.Combine(fallback, "Library");
        }
        UpdateSpaceSummary();
    }

    private void DriveList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (DriveList.SelectedIndex < 0 || DriveList.SelectedIndex >= _drives.Count)
            return;
        var chosen = _drives[DriveList.SelectedIndex];
        var installPath = chosen.IsSystemDrive
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "AudiobookFromPDF")
            : Path.Combine(chosen.RootPath, "AudiobookFromPDF");
        InstallDirBox.Text = installPath;
        if (SameLibraryCheck.IsChecked == true)
        {
            DataDirBox.Text = chosen.IsSystemDrive
                ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "AudiobookFromPDF")
                : Path.Combine(installPath, "Library");
        }
        UpdateSpaceSummary();
    }

    private void SameLibraryCheck_Changed(object sender, RoutedEventArgs e)
    {
        if (LibraryPanel == null)
            return;
        bool same = SameLibraryCheck.IsChecked == true;
        LibraryPanel.Visibility = same ? Visibility.Collapsed : Visibility.Visible;
        if (same && !string.IsNullOrWhiteSpace(InstallDirBox.Text))
        {
            DataDirBox.Text = InstallerEngine.DefaultDataDirFor(InstallDirBox.Text.Trim());
        }
        UpdateSpaceSummary();
    }

    private void PathBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        UpdateSpaceSummary();
    }

    private void UpdateSpaceSummary()
    {
        if (SpaceSummary == null || string.IsNullOrWhiteSpace(InstallDirBox.Text))
            return;
        var installDir = InstallDirBox.Text.Trim();
        var dataDir = SameLibraryCheck.IsChecked == true
            ? InstallerEngine.DefaultDataDirFor(installDir)
            : DataDirBox.Text.Trim();
        var freeGb = InstallerEngine.FreeGigabytesFor(installDir);
        SpaceSummary.Text = freeGb >= 0
            ? $"App folder: {installDir}\nLibrary & models: {dataDir}\nFree space available: {freeGb:F1} GB"
            : "Enter or browse to a valid folder path.";
    }

    private void BrowseInstall_Click(object sender, RoutedEventArgs e)
    {
        var picked = PickFolder("Choose where to install AudiobookFromPDF", InstallDirBox.Text);
        if (picked != null)
        {
            InstallDirBox.Text = picked;
            if (SameLibraryCheck.IsChecked == true)
                DataDirBox.Text = InstallerEngine.DefaultDataDirFor(picked);
        }
    }

    private void BrowseData_Click(object sender, RoutedEventArgs e)
    {
        var picked = PickFolder("Choose where to store audiobooks and AI models", DataDirBox.Text);
        if (picked != null)
            DataDirBox.Text = picked;
    }

    private static string? PickFolder(string description, string initialPath)
    {
        using var dialog = new System.Windows.Forms.FolderBrowserDialog
        {
            Description = description,
            UseDescriptionForTitle = true,
            ShowNewFolderButton = true,
        };
        if (!string.IsNullOrWhiteSpace(initialPath) && Directory.Exists(initialPath))
            dialog.SelectedPath = initialPath;
        return dialog.ShowDialog() == System.Windows.Forms.DialogResult.OK ? dialog.SelectedPath : null;
    }

    private void CancelBtn_Click(object sender, RoutedEventArgs e)
    {
        if (!_installing)
            Close();
    }

    private async void InstallBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_installing)
            return;

        var installDir = InstallDirBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(installDir))
        {
            System.Windows.MessageBox.Show(this, "Choose an installation folder first.", "Install folder required",
                MessageBoxButton.OK, MessageBoxImage.Warning);
            return;
        }

        var dataDir = SameLibraryCheck.IsChecked == true
            ? InstallerEngine.DefaultDataDirFor(installDir)
            : DataDirBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(dataDir))
            dataDir = InstallerEngine.DefaultDataDirFor(installDir);

        _installing = true;
        InstallBtn.IsEnabled = false;
        CancelBtn.IsEnabled = false;
        DriveList.IsEnabled = false;
        InstallProgress.Visibility = Visibility.Visible;
        InstallProgress.Value = 0;

        var options = new InstallOptions
        {
            InstallDir = Path.GetFullPath(installDir),
            DataDir = Path.GetFullPath(dataDir),
            ModelsDir = Path.Combine(Path.GetFullPath(dataDir), "models"),
            CreateDesktopShortcut = DesktopShortcutCheck.IsChecked == true,
            CreateStartMenuShortcut = StartMenuShortcutCheck.IsChecked == true,
        };

        var progress = new Progress<(int percent, string message)>(p =>
        {
            InstallProgress.Value = p.percent;
            StatusText.Text = p.message;
        });

        try
        {
            var exePath = await InstallerEngine.InstallAsync(options, progress);
            InstallProgress.Value = 100;
            StatusText.Text = "Installation complete!";
            if (LaunchAfterCheck.IsChecked == true && File.Exists(exePath))
            {
                Process.Start(new ProcessStartInfo(exePath) { UseShellExecute = true });
            }
            else
            {
                System.Windows.MessageBox.Show(
                    this,
                    $"AudiobookFromPDF was installed to:\n{options.InstallDir}\n\nBooks & AI models folder:\n{options.DataDir}",
                    "Installation Complete",
                    MessageBoxButton.OK,
                    MessageBoxImage.Information);
            }
            Close();
        }
        catch (Exception ex)
        {
            _installing = false;
            InstallBtn.IsEnabled = true;
            CancelBtn.IsEnabled = true;
            DriveList.IsEnabled = true;
            InstallProgress.Visibility = Visibility.Collapsed;
            StatusText.Text = "Installation did not finish.";
            System.Windows.MessageBox.Show(this, ex.Message, "Setup Error",
                MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }
}
