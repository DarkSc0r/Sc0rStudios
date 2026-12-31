using System.Diagnostics;
using System.IO.Compression;
using System.Text.Json;

namespace DarkSc0r;

internal sealed class LauncherForm : Form
{
    private static readonly Color Obsidian = Color.FromArgb(0x14, 0x16, 0x18);
    private static readonly Color Graphite = Color.FromArgb(0x22, 0x25, 0x29);
    private static readonly Color Steel = Color.FromArgb(0x34, 0x3a, 0x40);
    private static readonly Color Amber = Color.FromArgb(0xff, 0x90, 0x00);
    private static readonly Color Cyan = Color.FromArgb(0x56, 0xcb, 0xd9);
    private static readonly Color Ivory = Color.FromArgb(0xff, 0xf4, 0xdc);
    private static readonly Color Error = Color.FromArgb(0xe5, 0x78, 0x72);
    private readonly PackageStore store;
    private readonly string? reviewCapture;
    private UserSettings settings;
    private Build[] available = [];
    private readonly ComboBox channels = new() { DropDownStyle = ComboBoxStyle.DropDownList };
    private readonly ComboBox previous = new() { DropDownStyle = ComboBoxStyle.DropDownList };
    private readonly Label installed = new() { AutoSize = true };
    private readonly Label latest = new() { AutoSize = true };
    private readonly Label status = new() { AutoSize = false, Height = 48, Dock = DockStyle.Top };
    private readonly ProgressBar progress = new() { Dock = DockStyle.Top, Height = 5, Maximum = 1000 };
    private readonly RichTextBox notes = new() { Dock = DockStyle.Fill, ReadOnly = true, DetectUrls = false, BorderStyle = BorderStyle.None };
    private readonly Button launch;
    private readonly Button update;
    private readonly Button repair;
    private readonly Button rollBack;
    private readonly Button check;
    private readonly Button cancel;
    private readonly List<Button> guarded = [];
    private CancellationTokenSource? current;
    private StudioWindow? studio;
    private bool initialization = true;
    private bool closing;

    internal LauncherForm(PackageStore store, string? reviewCapture)
    {
        this.store = store;
        this.reviewCapture = reviewCapture;
        settings = store.Settings();
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Text = "Dark Sc0r Launcher";
        var release = typeof(LauncherForm).Assembly
            .GetCustomAttributes(typeof(System.Reflection.AssemblyInformationalVersionAttribute), false)
            .OfType<System.Reflection.AssemblyInformationalVersionAttribute>().FirstOrDefault();
        if (release is not null) AccessibleDescription = "Launcher " + release.InformationalVersion.Split('+')[0];
        Size = new(1080, 800);
        MinimumSize = new Size(750, 690);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Obsidian;
        ForeColor = Ivory;
        Font = new Font("Segoe UI", 10);
        AutoScaleMode = AutoScaleMode.Dpi;

        var shell = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(22), ColumnCount = 2, RowCount = 4 };
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 35));
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 65));
        shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 82));
        shell.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 62));
        shell.RowStyles.Add(new RowStyle(SizeType.Absolute, 12));
        Controls.Add(shell);

        var title = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft,
            Text = "DS   /   Dark Sc0r Launcher", Font = new Font("Segoe UI Semibold", 22), ForeColor = Ivory };
        shell.Controls.Add(title, 0, 0);
        shell.SetColumnSpan(title, 2);

        var left = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false,
            AutoScroll = true, BackColor = Graphite, Padding = new Padding(14), Margin = new Padding(0, 0, 10, 0) };
        shell.Controls.Add(left, 0, 1);
        left.Controls.Add(Heading("Studio installation"));
        left.Controls.Add(installed);
        left.Controls.Add(latest);
        left.Controls.Add(Labeled("Release channel", channels, 213));
        channels.Items.AddRange(["Development", "Beta · locked", "Stable · Pillow hold"]);
        channels.SelectedIndex = settings.Channel == "beta" ? 1 : settings.Channel == "stable" ? 2 : 0;
        channels.SelectedIndexChanged += async (_, _) =>
        {
            if (initialization || current is not null) return;
            settings = settings with { Channel = channels.SelectedIndex == 0 ? "development" : channels.SelectedIndex == 1 ? "beta" : "stable" };
            store.SaveSettings(settings);
            available = [];
            RefreshSelection();
            await Check();
        };
        launch = Add(left, "Launch Studio", async () => await Run(OpenStudio), true);
        check = Add(left, "Check for approved builds", Check);
        update = Add(left, "Install approved build", async () => await Run(token => Install(false, token)));
        repair = Add(left, "Repair current install", async () => await Run(token => Install(true, token)));
        left.Controls.Add(Labeled("Previous installations", previous, 213));
        rollBack = Add(left, "Rollback to selected version", async () => await Run(Rollback));
        previous.SelectedIndexChanged += (_, _) =>
        {
            rollBack.Enabled = current is null && previous.SelectedItem is not null;
            RefreshNotes();
        };

        var right = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3,
            BackColor = Graphite, Padding = new Padding(16), Margin = new Padding(0) };
        right.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
        right.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        right.RowStyles.Add(new RowStyle(SizeType.Absolute, 100));
        shell.Controls.Add(right, 1, 1);
        right.Controls.Add(Heading("Release notes"), 0, 0);
        notes.BackColor = Obsidian;
        notes.ForeColor = Ivory;
        notes.Font = new Font("Segoe UI", 10);
        notes.Margin = new Padding(0, 2, 0, 9);
        notes.AccessibleName = "Release notes and version history";
        right.Controls.Add(notes, 0, 1);
        var actions = new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = true, AutoScroll = true, Margin = new Padding(0) };
        right.Controls.Add(actions, 0, 2);
        Add(actions, "Settings", async () => await Configure());
        Add(actions, "Diagnostics", async () => await Run(Diagnostics));
        Add(actions, "Feedback", () => { Feedback(); return Task.CompletedTask; });
        Add(actions, "Sc0rDev monitor", () => { OpenMonitor(); return Task.CompletedTask; });
        cancel = Add(actions, "Cancel operation", () => { if (current is not null) current.Cancel(); return Task.CompletedTask; });
        guarded.Remove(cancel);

        status.Padding = new Padding(0, 9, 0, 0);
        status.AccessibleName = "Launcher activity";
        shell.Controls.Add(status, 0, 2);
        shell.SetColumnSpan(status, 2);
        shell.Controls.Add(progress, 0, 3);
        shell.SetColumnSpan(progress, 2);

        Shown += async (_, _) =>
        {
            try
            {
                initialization = false;
                RefreshSelection();
                if (Environment.GetCommandLineArgs().Contains("--studio")) await Run(OpenStudio);
                else await Check();
            }
            catch (Exception ex) { SetStatus(ex.Message, true); }
        };
        FormClosing += (_, e) =>
        {
            if (current is not null) { e.Cancel = true; current.Cancel(); SetStatus("Stopping the current operation…"); return; }
            if (studio is { IsDisposed: false })
            {
                e.Cancel = true;
                closing = true;
                studio.Close();
            }
        };
    }

    private static Label Heading(string value) => new() { Text = value, ForeColor = Cyan, AutoSize = true,
        Padding = new Padding(0, 0, 0, 7), Font = new Font("Segoe UI Semibold", 13) };

    private static Control Labeled(string name, Control field, int width)
    {
        field.AccessibleName = name;
        field.Width = width;
        var column = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoSize = true,
            Margin = new Padding(0, 5, 0, 2) };
        column.Controls.Add(new Label { Text = name, AutoSize = true });
        column.Controls.Add(field);
        return column;
    }

    private Button Add(FlowLayoutPanel panel, string value, Func<Task> action, bool primary = false)
    {
        var button = new Button { Text = value, AutoSize = true, MinimumSize = new Size(panel.FlowDirection == FlowDirection.TopDown ? 215 : 140, 38),
            Padding = new Padding(8, 1, 8, 1), Margin = new Padding(0, 0, 6, 5), FlatStyle = FlatStyle.Flat,
            BackColor = primary ? Amber : Steel, ForeColor = primary ? Obsidian : Ivory, UseVisualStyleBackColor = false };
        button.FlatAppearance.BorderColor = Steel;
        panel.Controls.Add(button);
        guarded.Add(button);
        button.Click += async (_, _) =>
        {
            try { await action(); }
            catch (Exception ex) { SetStatus(ex.Message, true); }
        };
        return button;
    }

    private void SetStatus(string text, bool error = false)
    {
        status.Text = text;
        status.ForeColor = error ? Error : Ivory;
    }

    private async Task Run(Func<CancellationToken, Task> work)
    {
        if (current is not null) return;
        using var source = new CancellationTokenSource();
        current = source;
        foreach (var item in guarded) item.Enabled = false;
        channels.Enabled = previous.Enabled = false;
        cancel.Enabled = true;
        try { await work(source.Token); }
        catch (OperationCanceledException) { SetStatus("Operation stopped. The previous working installation remains selected."); }
        catch (Exception error) { SetStatus(error.Message, true); }
        finally
        {
            current = null;
            foreach (var item in guarded) item.Enabled = true;
            channels.Enabled = previous.Enabled = true;
            cancel.Enabled = false;
            try { RefreshSelection(); }
            catch (Exception error) { SetStatus(error.Message, true); }
        }
    }

    private string? Active => store.State().Active;

    private void RefreshSelection()
    {
        var state = store.State();
        Release? active = state.Active is null ? null : store.Installed(state.Active).Release;
        var newBuild = available.FirstOrDefault();
        installed.Text = "Installed  " + (active?.Version ?? "—");
        latest.Text = "Available  " + (newBuild?.Release.Version ?? "—");
        launch.Enabled = state.Active is not null;
        update.Enabled = newBuild is not null && (active is null ||
            PackageStore.VersionKey(newBuild.Release.Version).CompareTo(PackageStore.VersionKey(active.Version)) > 0);
        update.Text = active is null ? "Install approved build" : "Update Studio";
        repair.Enabled = active is not null && available.Any(build => build.Release == active);
        var picked = previous.SelectedItem as string;
        previous.Items.Clear();
        previous.Items.AddRange(state.History.Where(id => id != state.Active).Cast<object>().ToArray());
        if (picked is not null) previous.SelectedIndex = previous.Items.IndexOf(picked);
        rollBack.Enabled = current is null && previous.SelectedItem is not null;
        RefreshNotes();
    }

    private void RefreshNotes()
    {
        var selected = previous.SelectedItem is string past ? store.Installed(past).Release : null;
        var item = selected ?? available.FirstOrDefault()?.Release ??
            (Active is string active ? store.Installed(active).Release : null);
        if (item is null)
        {
            notes.Text = "Select an approved development feed in Settings.\n\nBeta and Stable are locked. The Pillow stable-release hold is active.";
            return;
        }
        notes.Clear();
        notes.SelectionColor = Cyan;
        notes.SelectionFont = new Font("Segoe UI Semibold", 15);
        notes.AppendText(item.Version + "   ·   " + item.Date + "\n\n");
        notes.SelectionColor = Ivory;
        notes.SelectionFont = new Font("Segoe UI", 10);
        notes.AppendText(item.Notes);
        notes.SelectionStart = 0;
        notes.ScrollToCaret();
    }

    private Task Check() => Run(async token =>
    {
        progress.Value = 0;
        available = [];
        if (settings.Channel != "development")
        {
            SetStatus("This channel is locked. Only explicitly approved internal development builds can be installed.");
            return;
        }
        SetStatus("Checking signed development manifests…");
        available = await store.Discover(settings.Feed, settings.Channel, token);
        SetStatus(available.Length == 0 ? "No approved development builds are available." : $"{available.Length} signed development build(s) verified.");
    });

    internal async void LaunchFromShortcut() => await Run(OpenStudio);

    private async Task OpenStudio(CancellationToken stop)
    {
        if (studio is { IsDisposed: false }) { studio.Activate(); return; }
        string id = Active ?? throw new InvalidOperationException("Install an approved Studio build first.");
        SetStatus("Verifying the selected installation…");
        await store.Verify(id, stop);
        var service = await StudioProcess.Start(store.ResolveBuild(id), settings.Data, settings.Tools, stop);
        studio = new StudioWindow(service, Path.Combine(store.Home, "WebView"), Icon ?? SystemIcons.Application);
        studio.FormClosed += (_, _) =>
        {
            studio = null;
            SetStatus("Studio closed. Its local backend stopped.");
            if (closing) Close();
        };
        var window = studio;
        window.StartupChanged += async (message, ready) =>
        {
            SetStatus(message, !ready);
            if (reviewCapture is null) return;
            try
            {
                Directory.CreateDirectory(reviewCapture);
                if (ready)
                {
                    await using var image = new FileStream(Path.Combine(reviewCapture, "studio-webview.png"), FileMode.Create);
                    await window.Browser.CapturePreviewAsync(Microsoft.Web.WebView2.Core.CoreWebView2CapturePreviewImageFormat.Png, image);
                }
                PackageStore.Atomic(Path.Combine(reviewCapture, "webview-validation.json"), new { dashboardReady = ready, status = message });
            }
            catch (Exception error) { SetStatus("Could not capture the Studio review image. " + error.Message, true); }
        };
        studio.Show(this);
        SetStatus("Waiting for the Studio dashboard…");
    }

    private async Task Probe(string content, CancellationToken stop)
    {
        string data = Path.Combine(store.Home, "HealthChecks", Guid.NewGuid().ToString("N"));
        try { await using var check = await StudioProcess.Start(content, data, settings.Tools, stop, false); }
        finally { if (Directory.Exists(data)) Directory.Delete(data, true); }
    }

    private void RequireClosedStudio()
    {
        if (studio is { IsDisposed: false }) throw new InvalidOperationException("Close Studio before changing its installation.");
        if (settings.Channel != "development") throw new InvalidOperationException("Only the development channel is authorized.");
    }

    private async Task Install(bool restoring, CancellationToken stop)
    {
        RequireClosedStudio();
        var build = restoring && Active is string id
            ? available.FirstOrDefault(candidate => candidate.Release == store.Installed(id).Release)
            : available.FirstOrDefault();
        if (build is null) throw new InvalidOperationException("No matching approved package is available.");
        var stage = new Progress<PackageProgress>(value =>
        {
            SetStatus(value.Stage);
            progress.Value = Math.Clamp((int)(1000 * value.Fraction), 0, 1000);
        });
        await store.Install(build, restoring, Probe, stage, stop);
        SetStatus("Verified installation ready. Projects and settings are stored separately.");
    }

    private async Task Rollback(CancellationToken stop)
    {
        RequireClosedStudio();
        if (previous.SelectedItem is not string id) return;
        if (MessageBox.Show(this, "Verify and activate this previous installation?", "Rollback",
                            MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
        SetStatus("Verifying the previous installation…");
        await store.Verify(id, stop);
        await Probe(store.ResolveBuild(id), stop);
        store.Rollback(id);
        progress.Value = 1000;
        SetStatus("Previous verified installation is active.");
    }

    private async Task Configure()
    {
        if (studio is { IsDisposed: false }) throw new InvalidOperationException("Close Studio before changing storage settings.");
        using var dialog = new Form { Text = "Launcher settings", Icon = Icon, Size = new Size(720, 530),
            StartPosition = FormStartPosition.CenterParent, BackColor = Graphite, ForeColor = Ivory, Font = Font };
        var page = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false,
            AutoScroll = true, Padding = new Padding(16) };
        dialog.Controls.Add(page);
        TextBox Setting(string label, string value, bool browse)
        {
            var field = new TextBox { Text = value, Width = 480, AccessibleName = label };
            var row = new FlowLayoutPanel { Width = 630, Height = 35 };
            row.Controls.Add(field);
            if (browse)
            {
                var button = new Button { Text = "Browse…", AutoSize = true, ForeColor = Obsidian };
                button.Click += (_, _) =>
                {
                    using var folder = new FolderBrowserDialog { Description = label, SelectedPath = Directory.Exists(field.Text) ? field.Text : "" };
                    if (folder.ShowDialog(dialog) == DialogResult.OK) field.Text = folder.SelectedPath;
                };
                row.Controls.Add(button);
            }
            page.Controls.Add(new Label { Text = label, AutoSize = true });
            page.Controls.Add(row);
            return field;
        }
        var data = Setting("Studio data and projects folder", settings.Data, true);
        var tools = Setting("FFmpeg and FFprobe folder", settings.Tools, true);
        var feed = Setting("Approved build folder or HTTPS manifest", settings.Feed, true);
        var monitor = Setting("Sc0rDev monitor address", settings.Monitor, false);
        page.Controls.Add(new Label { Text = "Installation folder", AutoSize = true });
        var folder = new TextBox { Text = store.Home, Width = 490, ReadOnly = true, AccessibleName = "Installation folder" };
        page.Controls.Add(folder);
        var save = new Button { Text = "Save settings", DialogResult = DialogResult.OK, AutoSize = true, BackColor = Amber, ForeColor = Obsidian };
        page.Controls.Add(save);
        dialog.AcceptButton = save;
        if (dialog.ShowDialog(this) != DialogResult.OK) return;
        string path = Path.GetFullPath(data.Text);
        if (Path.GetRelativePath(store.Builds, path) == "." || !Path.GetRelativePath(store.Builds, path).StartsWith("..", StringComparison.Ordinal))
            throw new InvalidOperationException("Choose a data folder outside versioned installations.");
        if (!File.Exists(Path.Combine(tools.Text, "ffmpeg.exe")) || !File.Exists(Path.Combine(tools.Text, "ffprobe.exe")))
            throw new InvalidOperationException("The tools folder must contain FFmpeg and FFprobe.");
        settings = new UserSettings(path, Path.GetFullPath(tools.Text), feed.Text.Trim(), monitor.Text.Trim(), settings.Channel);
        store.SaveSettings(settings);
        await Check();
    }

    private async Task Diagnostics(CancellationToken stop)
    {
        SetStatus("Checking launcher and installation…");
        string integrity = "No Studio build installed";
        if (Active is string id)
        {
            try { await store.Verify(id, stop); integrity = "All package files match the signed inventory"; }
            catch (Exception error) when (error is not OperationCanceledException) { integrity = "Installation verification failed"; }
        }
        string? webview = null;
        try { webview = Microsoft.Web.WebView2.Core.CoreWebView2Environment.GetAvailableBrowserVersionString(); }
        catch (Exception) { }
        var report = new
        {
            recordedAt = DateTimeOffset.UtcNow, windows = Environment.OSVersion.Version.ToString(), runtime = Environment.Version.ToString(),
            activeVersion = Active is string selected ? store.Installed(selected).Release.Version : null,
            webView = webview, status = integrity, pillowStableReleaseHold = true, toolsReady =
                File.Exists(Path.Combine(settings.Tools, "ffmpeg.exe")) && File.Exists(Path.Combine(settings.Tools, "ffprobe.exe"))
        };
        using var save = new SaveFileDialog { Title = "Export sanitized diagnostics", FileName = "sc0r-launcher-diagnostics.json", Filter = "JSON|*.json" };
        if (save.ShowDialog(this) == DialogResult.OK)
        {
            PackageStore.Atomic(save.FileName, report);
            SetStatus("Sanitized diagnostics exported. No project paths, tokens, logs or recordings included.");
        }
        else SetStatus(integrity);
    }

    private void Feedback()
    {
        using var dialog = new Form { Text = "Local feedback", Icon = Icon, Size = new Size(670, 560),
            StartPosition = FormStartPosition.CenterParent, BackColor = Graphite, ForeColor = Ivory, Font = Font };
        var type = new ComboBox { Dock = DockStyle.Top, DropDownStyle = ComboBoxStyle.DropDownList, AccessibleName = "Feedback category" };
        type.Items.AddRange(["Bug report", "Feature suggestion", "Usability feedback"]);
        type.SelectedIndex = 0;
        var body = new TextBox { Dock = DockStyle.Fill, Multiline = true, ScrollBars = ScrollBars.Vertical, MaxLength = 12000,
            PlaceholderText = "What happened? Include the steps or expected result.", AccessibleName = "Feedback text" };
        var actions = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 86, Padding = new Padding(5), AutoScroll = true };
        string? attachment = null;
        var add = new Button { Text = "Attach screenshot…", AutoSize = true, ForeColor = Obsidian };
        add.Click += (_, _) =>
        {
            using var picker = new OpenFileDialog { Filter = "PNG and JPEG screenshots|*.png;*.jpg;*.jpeg" };
            if (picker.ShowDialog(dialog) == DialogResult.OK) { attachment = picker.FileName; add.Text = "Screenshot selected"; }
        };
        actions.Controls.Add(add);
        var save = new Button { Text = "Save locally", AutoSize = true, BackColor = Amber, ForeColor = Obsidian };
        save.Click += (_, _) =>
        {
            if (string.IsNullOrWhiteSpace(body.Text)) return;
            if (attachment is not null && new FileInfo(attachment).Length > 20 * 1024 * 1024)
            { MessageBox.Show(dialog, "Choose a screenshot smaller than 20 MB."); return; }
            var folder = Path.Combine(store.Home, "Feedback", DateTime.UtcNow.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N")[..8]);
            try
            {
                Directory.CreateDirectory(folder);
                if (attachment is not null) File.Copy(attachment, Path.Combine(folder, "screenshot" + Path.GetExtension(attachment).ToLowerInvariant()));
                PackageStore.Atomic(Path.Combine(folder, "feedback.json"), new
                { kind = type.SelectedItem?.ToString(), text = body.Text, createdAt = DateTimeOffset.UtcNow,
                  version = Active is string id ? store.Installed(id).Release.Version : null });
                dialog.DialogResult = DialogResult.OK;
            }
            catch (Exception error) { MessageBox.Show(dialog, error.Message); }
        };
        actions.Controls.Add(save);
        var history = new Button { Text = "Open saved feedback", AutoSize = true, ForeColor = Obsidian };
        history.Click += (_, _) =>
        {
            var path = Directory.CreateDirectory(Path.Combine(store.Home, "Feedback")).FullName;
            Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        };
        actions.Controls.Add(history);
        dialog.Controls.Add(body);
        dialog.Controls.Add(actions);
        dialog.Controls.Add(type);
        if (dialog.ShowDialog(this) == DialogResult.OK) SetStatus("Feedback saved locally.");
    }

    private void OpenMonitor()
    {
        if (!Uri.TryCreate(settings.Monitor, UriKind.Absolute, out var address) ||
            address.Scheme is not ("http" or "https") || address.UserInfo.Length != 0)
            throw new InvalidOperationException("Set the Sc0rDev monitor URL in Settings.");
        Process.Start(new ProcessStartInfo(address.AbsoluteUri) { UseShellExecute = true });
    }
}
