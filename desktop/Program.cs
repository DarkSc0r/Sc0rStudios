using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace DarkSc0r;

internal static class Program
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr FindWindow(string? className, string name);
    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr handle, int mode);
    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr handle);

    [STAThread]
    private static int Main(string[] args)
    {
        string? Argument(string name)
        {
            int position = Array.IndexOf(args, name);
            return position >= 0 && position+1 < args.Length ? args[position+1] : null;
        }
        var home = Path.GetFullPath(Argument("--home") ??
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DarkSc0r", "Launcher"));
        string suffix = Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(home.ToUpperInvariant())))[..20];
        using var single = new Mutex(true, "Local\\DarkSc0rLauncher-" + suffix, out bool first);
        using var launch = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\DarkSc0rStudio-" + suffix);
        if (!first)
        {
            if (args.Contains("--studio")) launch.Set();
            var handle = FindWindow(null, "Dark Sc0r Launcher");
            if (handle != IntPtr.Zero)
            {
                ShowWindow(handle, 9);
                SetForegroundWindow(handle);
            }
            return 2;
        }
        var report = Argument("--result");
        try
        {
            var resource = typeof(Program).Assembly.GetManifestResourceStream("ReviewAuthority.pem") ??
                throw new InvalidOperationException("This launcher must be built with an approved public review key.");
            using var key = new StreamReader(resource);
            var trust = key.ReadToEnd();
            var store = new PackageStore(home, trust);
            if (args.Contains("--configure"))
            {
                var old = store.Settings();
                store.SaveSettings(old with { Feed = Argument("--feed") ?? old.Feed,
                    Data = Argument("--data") ?? old.Data, Tools = Argument("--tools") ?? old.Tools,
                    Monitor = Argument("--monitor") ?? old.Monitor });
                return 0;
            }
            if (args.Contains("--exercise-updates"))
            {
                if (report is null) throw new InvalidOperationException("Supply a test report path.");
                var evidence = Exercise(trust, store.Settings()).GetAwaiter().GetResult();
                PackageStore.Atomic(report, evidence);
                return 0;
            }
            if (args.Contains("--install-latest"))
            {
                var settings = store.Settings();
                var versions = store.Discover(settings.Feed, settings.Channel, CancellationToken.None).GetAwaiter().GetResult();
                if (versions.Length == 0) throw new InvalidOperationException("No approved development build is available.");
                string id = store.Install(versions[0], false, (content, token) => Probe(store, content, settings.Tools, token),
                    null, CancellationToken.None).GetAwaiter().GetResult();
                if (report is not null) PackageStore.Atomic(report, new { installed = store.Installed(id).Release.Version });
                return 0;
            }
            ApplicationConfiguration.Initialize();
            using var form = new LauncherForm(store, Argument("--review-capture"));
            var registration = ThreadPool.RegisterWaitForSingleObject(launch, (_, _) =>
            {
                if (form.IsHandleCreated && !form.IsDisposed) form.BeginInvoke(form.LaunchFromShortcut);
            }, null, Timeout.Infinite, false);
            try { Application.Run(form); }
            finally { registration.Unregister(null); }
            return 0;
        }
        catch (Exception error)
        {
            if (report is not null) PackageStore.Atomic(report, new { error = error.Message });
            else MessageBox.Show(error.Message, "Dark Sc0r Launcher", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static async Task Probe(PackageStore store, string content, string tools, CancellationToken stop)
    {
        string data = Path.Combine(store.Home, "HealthChecks", Guid.NewGuid().ToString("N"));
        try
        {
            await using var probe = await StudioProcess.Start(content, data, tools, stop, false);
            using var publicClient = new HttpClient(new HttpClientHandler { UseProxy = false }) { Timeout = TimeSpan.FromSeconds(3) };
            using var request = await publicClient.GetAsync(probe.Address, stop);
            if ((int)request.StatusCode != 401) throw new InvalidDataException("Backend authentication failed its health check.");
        }
        finally { if (Directory.Exists(data)) Directory.Delete(data, true); }
    }

    private static async Task<object> Exercise(string trust, UserSettings settings)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(10));
        var token = timeout.Token;
        string temp = Path.Combine(Path.GetTempPath(), "Sc0r-updater-validation-" + Guid.NewGuid().ToString("N"));
        var store = new PackageStore(temp, trust);
        try
        {
            var builds = await store.Discover(settings.Feed, "development", token);
            if (builds.Length < 2) throw new InvalidOperationException("Provide two approved test manifests.");
            var older = builds[1];
            var newer = builds[0];
            var seed = Path.Combine(temp, "StudioData", "fixture-project.json");
            Directory.CreateDirectory(Path.GetDirectoryName(seed)!);
            await File.WriteAllTextAsync(seed, "{\"title\":\"Existing project\"}", token);
            string hash = await PackageStore.Hash(seed, token);
            async Task Test(string release, CancellationToken ct) => await Probe(store, release, settings.Tools, ct);
            string first = await store.Install(older, false, Test, null, token);

            string orphan = Path.Combine(temp, ".stage-simulated-interruption");
            Directory.CreateDirectory(orphan);
            await File.WriteAllTextAsync(Path.Combine(orphan, "partial.zip"), "interrupted", token);
            store = new PackageStore(temp, trust);
            if (store.State().Active != first) throw new InvalidDataException("Interrupted staging changed the selected installation.");
            await store.Verify(first, token);

            try
            {
                await store.Install(newer, false, (_, _) => throw new IOException("Simulated launch failure"), null, token);
                throw new InvalidOperationException("A failed health check activated a build.");
            }
            catch (IOException error) when (error.Message == "Simulated launch failure") { }
            if (store.State().Active != first) throw new InvalidDataException("Failed validation replaced the working installation.");

            using (var interrupt = CancellationTokenSource.CreateLinkedTokenSource(token))
            {
                try
                {
                    await store.Install(newer, false, (_, _) =>
                    {
                        interrupt.Cancel();
                        return Task.CompletedTask;
                    }, null, interrupt.Token);
                    throw new InvalidOperationException("A canceled build was activated.");
                }
                catch (OperationCanceledException) when (interrupt.IsCancellationRequested) { }
            }
            if (store.State().Active != first) throw new InvalidDataException("Cancellation changed the selected installation.");
            var altered = JsonSerializer.Deserialize<Envelope>(newer.Signed, PackageStore.Json)!;
            var alteredPayload = Convert.FromBase64String(altered.Payload);
            alteredPayload[^1] ^= 1;
            byte[] changed = JsonSerializer.SerializeToUtf8Bytes(altered with { Payload = Convert.ToBase64String(alteredPayload) }, PackageStore.Json);
            try
            {
                store.Authenticate(changed, newer.Source);
                throw new InvalidOperationException("Modified signed metadata was accepted.");
            }
            catch (InvalidDataException error) when (error.Message.Contains("not signed")) { }

            string second = await store.Install(newer, false, Test, null, token);
            if (store.State().Active != second) throw new InvalidDataException("Update did not activate.");
            await store.Verify(first, token);
            await Test(store.ResolveBuild(first), token);
            store.Rollback(first);
            if (store.State().Active != first || hash != await PackageStore.Hash(seed, token))
                throw new InvalidDataException("Rollback did not preserve user data or restore the selected install.");
            string repaired = await store.Install(older, true, Test, null, token);
            if (repaired == first || store.State().Active != repaired || hash != await PackageStore.Hash(seed, token))
                throw new InvalidDataException("Repair changed data or failed to reselect the verified build.");
            return new { first = older.Release.Version, second = newer.Release.Version, update = true, rollback = true, repair = true,
                failedHealthRecovery = true, interruptedStagingRecovery = true, cancelRecovery = true, manifestTamperRejected = true,
                unauthenticatedBackendRejected = true, projectDataPreserved = true };
        }
        finally { if (Directory.Exists(temp)) Directory.Delete(temp, true); }
    }
}
