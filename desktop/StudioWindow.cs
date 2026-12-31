using System.Diagnostics;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace DarkSc0r;

internal sealed class StudioProcess : IAsyncDisposable
{
    private readonly Process process;
    private readonly string token;
    internal Uri Address { get; }
    internal string Token => token;
    private readonly HttpClient http;

    private StudioProcess(Process process, string token, Uri address)
    {
        this.process = process;
        this.token = token;
        Address = address;
        http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
        { BaseAddress = address, Timeout = TimeSpan.FromSeconds(2) };
        http.DefaultRequestHeaders.Add("X-Studio-Window", token);
    }

    internal static async Task<StudioProcess> Start(string release, string data, string tools, CancellationToken stop, bool checkLegacy = true)
    {
        if (checkLegacy)
        {
            using var check = new TcpClient();
            try
            {
                await check.ConnectAsync("127.0.0.1", 8765, stop);
                throw new InvalidOperationException("Close the legacy Studio server on port 8765 before starting the desktop window.");
            }
            catch (SocketException) { }
        }
        if (!File.Exists(Path.Combine(tools, "ffmpeg.exe")) || !File.Exists(Path.Combine(tools, "ffprobe.exe")))
            throw new InvalidOperationException("Select a folder with FFmpeg and FFprobe in Settings.");
        var application = Path.Combine(release, "App");
        var start = new ProcessStartInfo(Path.Combine(release, "Runtime", "python.exe"))
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = application
        };
        foreach (string arg in new[] { "-I", "-B", "-u", Path.Combine(application, "studio", "desktop_backend.py") })
            start.ArgumentList.Add(arg);
        var token = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
        foreach (var field in start.Environment.Keys.Where(key => key.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase)).ToArray())
            start.Environment.Remove(field);
        start.Environment["STUDIO_DATA_DIR"] = Path.GetFullPath(data);
        start.Environment["STUDIO_FFMPEG_DIR"] = Path.GetFullPath(tools);
        start.Environment["STUDIO_DESKTOP_TOKEN"] = token;
        var process = Process.Start(start) ?? throw new InvalidOperationException("Could not start the packaged Python service.");
        process.BeginErrorReadLine(); // Do not surface private traceback paths in launcher diagnostics.
        StudioProcess? service = null;
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(stop);
            timeout.CancelAfter(TimeSpan.FromSeconds(30));
            var line = await process.StandardOutput.ReadLineAsync(timeout.Token);
            if (line is null) throw new InvalidOperationException("Studio exited before startup. Check whether the selected data folder is already in use.");
            using var document = JsonDocument.Parse(line);
            int port = document.RootElement.GetProperty("port").GetInt32();
            if (port is < 1024 or > 65535) throw new InvalidDataException("Backend returned an invalid port.");
            service = new StudioProcess(process, token, new Uri($"http://127.0.0.1:{port}/"));
            while (true)
            {
                if (process.HasExited) throw new InvalidOperationException("Studio exited during startup.");
                try
                {
                    using var response = await service.http.GetAsync("api/desktop-health", timeout.Token);
                    if (response.IsSuccessStatusCode)
                    {
                        // Continue draining stdout in case optional processing libraries log there.
                        _ = process.StandardOutput.ReadToEndAsync();
                        return service;
                    }
                }
                catch (HttpRequestException) { }
                await Task.Delay(120, timeout.Token);
            }
        }
        catch
        {
            if (service is not null) await service.DisposeAsync();
            else
            {
                if (!process.HasExited) process.Kill(entireProcessTree: true);
                process.Dispose();
            }
            throw;
        }
    }

    internal async Task<int> ActiveJobs()
    {
        using var response = await http.GetAsync("api/desktop-health");
        response.EnsureSuccessStatusCode();
        using var document = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync());
        return document.RootElement.GetProperty("active_jobs").GetInt32();
    }

    public async ValueTask DisposeAsync()
    {
        try
        {
            if (process.HasExited) return;
            try { using var response = await http.PostAsync("api/desktop-pause", null); }
            catch (HttpRequestException) { }
            catch (OperationCanceledException) { }
            process.StandardInput.Close();
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(12));
            try { await process.WaitForExitAsync(timeout.Token); }
            catch (OperationCanceledException)
            {
                if (!process.HasExited) process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync();
            }
        }
        finally
        {
            http.Dispose();
            process.Dispose();
        }
    }
}

internal sealed class StudioWindow : Form
{
    private readonly StudioProcess server;
    private readonly WebView2 view = new() { Dock = DockStyle.Fill, DefaultBackgroundColor = Color.FromArgb(20, 22, 24) };
    private readonly string profile;
    private bool closing;
    private bool stopped;
    internal event Action<string, bool>? StartupChanged;
    internal CoreWebView2 Browser => view.CoreWebView2;


    internal StudioWindow(StudioProcess service, string profile, Icon icon)
    {
        server = service;
        this.profile = profile;
        Text = "Dark Sc0r Studio";
        Icon = icon;
        Size = new(1350, 910);
        MinimumSize = new Size(750, 560);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(20, 22, 24);
        Controls.Add(view);
        Shown += async (_, _) => await Connect();
        FormClosing += OnClosing;
    }

    private async Task Connect()
    {
        try
        {
            await view.EnsureCoreWebView2Async(await CoreWebView2Environment.CreateAsync(userDataFolder: profile));
            if (IsDisposed) return;
            var web = view.CoreWebView2;
            web.Settings.AreHostObjectsAllowed = false;
            web.Settings.IsWebMessageEnabled = false;
            web.Settings.AreDevToolsEnabled = false;
            web.AddWebResourceRequestedFilter(server.Address.AbsoluteUri + "*", CoreWebView2WebResourceContext.All,
                CoreWebView2WebResourceRequestSourceKinds.All);
            web.WebResourceRequested += (_, eventArgs) =>
            {
                if (Local(eventArgs.Request.Uri)) eventArgs.Request.Headers.SetHeader("X-Studio-Window", server.Token);
            };
            web.NavigationStarting += (_, eventArgs) => eventArgs.Cancel = !Local(eventArgs.Uri);
            web.FrameNavigationStarting += (_, eventArgs) => eventArgs.Cancel = !Local(eventArgs.Uri);
            web.NewWindowRequested += (_, eventArgs) => eventArgs.Handled = true;
            web.ProcessFailed += (_, _) =>
            {
                if (!closing && !IsDisposed) BeginInvoke(() =>
                {
                    MessageBox.Show(this, "The Studio rendering window stopped. Reopen Studio from the launcher.");
                    Close();
                });
            };
            web.NavigationCompleted += async (_, eventArgs) =>
            {
                if (!eventArgs.IsSuccess)
                {
                    StartupChanged?.Invoke($"Studio page failed to load ({eventArgs.WebErrorStatus}, HTTP {eventArgs.HttpStatusCode}).", false);
                    return;
                }
                try
                {
                    for (int attempt = 0; attempt < 45 && !closing; attempt++)
                    {
                        const string check = "Boolean(document.querySelector('#nav') && typeof state !== 'undefined' && state.bootstrap)";
                        if (await web.ExecuteScriptAsync(check) == "true")
                        {
                            StartupChanged?.Invoke("Studio dashboard ready.", true);
                            return;
                        }
                        await Task.Delay(180);
                    }
                    if (!closing) StartupChanged?.Invoke("Studio opened, but its dashboard could not load. Close and retry.", false);
                }
                catch (InvalidOperationException) when (closing) { }
                catch (Exception error) { StartupChanged?.Invoke("Studio page check failed. " + error.Message, false); }
            };
            view.Source = server.Address;
        }
        catch (Exception error)
        {
            if (IsDisposed) return;
            MessageBox.Show(this, "Studio could not open WebView2. " + error.Message, Text);
            Close();
        }
    }

    private bool Local(string value) => Uri.TryCreate(value, UriKind.Absolute, out var address) &&
        address.Scheme == "http" && address.Host == "127.0.0.1" && address.Port == server.Address.Port;

    private async void OnClosing(object? sender, FormClosingEventArgs args)
    {
        if (stopped) return;
        args.Cancel = true;
        if (closing) return;
        closing = true;
        try
        {
            int active = await server.ActiveJobs();
            if (active > 0 && MessageBox.Show(this, "Pause active jobs and close Studio?", Text,
                    MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
            { closing = false; return; }
        }
        catch (HttpRequestException) { }
        catch (OperationCanceledException) { }
        try { await server.DisposeAsync(); }
        finally { stopped = true; Close(); }
    }
}
