using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace DarkSc0r;

internal record Envelope(string Payload, string Signature);
internal record Release(string Version, string Channel, string Commit, string Date, string Package,
                        long Bytes, string Sha256, string InventorySha256, string Notes);
internal record Build(Release Release, byte[] Signed, string Source);
internal record InstallState(string? Active, string[] History);
internal record UserSettings(string Data, string Tools, string Feed, string Monitor, string Channel);
internal record PackageProgress(string Stage, double Fraction);

internal sealed partial class PackageStore
{
    internal static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    internal static readonly HttpClient Http = new(new HttpClientHandler { AllowAutoRedirect = false, UseProxy = false })
    { Timeout = TimeSpan.FromSeconds(25) };
    internal readonly string Home;
    internal readonly string Builds;
    private readonly string trust;
    private string Pointer => Path.Combine(Home, "installation.json");
    private string SettingsFile => Path.Combine(Home, "settings.json");
    private const long MaxPackage = 2L * 1024 * 1024 * 1024;
    private const long MaxExpanded = 4L * 1024 * 1024 * 1024;

    internal PackageStore(string home, string publicKey)
    {
        Home = Path.GetFullPath(home);
        Builds = Path.Combine(Home, "versions");
        Directory.CreateDirectory(Builds);
        RejectLinks(Builds);
        trust = publicKey;
    }

    internal UserSettings Settings() => Read<UserSettings>(SettingsFile) ??
        new(Path.Combine(Home, "StudioData"), "", Path.Combine(Home, "ApprovedBuilds"), "http://127.0.0.1:8768", "development");

    internal void SaveSettings(UserSettings settings) => Atomic(SettingsFile, settings);

    internal InstallState State()
    {
        try { return Read<InstallState>(Pointer) ?? Read<InstallState>(Pointer + ".previous") ?? new(null, []); }
        catch (JsonException) { return Read<InstallState>(Pointer + ".previous") ?? throw new InvalidDataException("Installation state needs repair."); }
    }

    internal async Task<Build[]> Discover(string feed, string channel, CancellationToken stop)
    {
        if (channel != "development") return [];
        if (Directory.Exists(feed))
        {
            RejectLinks(feed);
            var manifests = Directory.EnumerateFiles(feed, "*.manifest.json").Take(257).ToArray();
            if (manifests.Length > 256) throw new InvalidDataException("Too many release manifests in the selected directory.");
            var builds = new List<Build>();
            foreach (var manifest in manifests)
                builds.Add(Authenticate(await LocalManifest(manifest, stop), manifest));
            return builds.OrderByDescending(item => VersionKey(item.Release.Version)).ToArray();
        }
        if (Uri.TryCreate(feed, UriKind.Absolute, out var address) && address.Scheme == "https")
        {
            using var response = await Http.GetAsync(address, HttpCompletionOption.ResponseHeadersRead, stop);
            response.EnsureSuccessStatusCode();
            await using var content = await response.Content.ReadAsStreamAsync(stop);
            using var bytes = new MemoryStream();
            await CopyBounded(content, bytes, 131072, null, stop);
            return [Authenticate(bytes.ToArray(), feed)];
        }
        throw new InvalidDataException("Choose a directory of approved manifests or an HTTPS manifest URL.");
    }

    private static async Task<byte[]> LocalManifest(string path, CancellationToken stop)
    {
        RejectLinks(path);
        if (new FileInfo(path).Length > 131072) throw new InvalidDataException("Manifest exceeds its size limit.");
        return await File.ReadAllBytesAsync(path, stop);
    }

    internal Build Authenticate(byte[] document, string source)
    {
        if (document.Length > 131072) throw new InvalidDataException("Manifest exceeds its size limit.");
        var signed = JsonSerializer.Deserialize<Envelope>(document, Json) ?? throw new InvalidDataException("Manifest is empty.");
        byte[] payload = Convert.FromBase64String(signed.Payload);
        using var signer = RSA.Create();
        signer.ImportFromPem(trust);
        if (signer.KeySize < 3072 ||
            !signer.VerifyData(payload, Convert.FromBase64String(signed.Signature), HashAlgorithmName.SHA256, RSASignaturePadding.Pss))
            throw new InvalidDataException("This manifest was not signed by the trusted review authority.");
        var item = JsonSerializer.Deserialize<Release>(payload, Json) ?? throw new InvalidDataException("Release metadata is empty.");
        _ = VersionKey(item.Version);
        if (item.Channel != "development" || !Hex(40).IsMatch(item.Commit) ||
            !Hex(64).IsMatch(item.Sha256) || !Hex(64).IsMatch(item.InventorySha256) ||
            item.Package != $"DarkSc0rStudio-{item.Version}-win-x64.zip" ||
            !DateOnly.TryParseExact(item.Date, "yyyy-MM-dd", out _) || string.IsNullOrWhiteSpace(item.Notes) ||
            item.Bytes < 1 || item.Bytes > MaxPackage)
            throw new InvalidDataException("Release metadata is invalid or its channel is not approved for installation.");
        return new(item, document, source);
    }

    private static Regex Hex(int count) => new("^[0-9a-f]{" + count + "}$", RegexOptions.CultureInvariant);
    [GeneratedRegex(@"\A(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})-(dev|alpha|beta|rc)\.(0|[1-9][0-9]{0,5})\z", RegexOptions.CultureInvariant)]
    private static partial Regex DevelopmentVersion();

    internal static (int, int, int, int, int) VersionKey(string value)
    {
        var match = DevelopmentVersion().Match(value);
        if (!match.Success) throw new InvalidDataException("Use a supported internal prerelease, such as 0.4.0-alpha.1.");
        // Legacy dev builds sort before alpha. All other supported stage names follow SemVer lexical order.
        int stage = match.Groups[4].Value switch { "dev" => 0, "alpha" => 1, "beta" => 2, _ => 3 };
        return (int.Parse(match.Groups[1].Value), int.Parse(match.Groups[2].Value),
                int.Parse(match.Groups[3].Value), stage, int.Parse(match.Groups[5].Value));
    }

    internal async Task<string> Install(Build build, bool repair, Func<string, CancellationToken, Task> probe,
        IProgress<PackageProgress>? progress, CancellationToken stop)
    {
        // Reauthenticate the selected bytes at the trust boundary.
        build = Authenticate(build.Signed, build.Source);
        var old = State();
        if (old.Active is not null)
        {
            var installed = Installed(old.Active).Release;
            if (repair && installed != build.Release ||
                !repair && VersionKey(build.Release.Version).CompareTo(VersionKey(installed.Version)) <= 0)
                throw new InvalidOperationException("Use a newer approved build, or use Repair or Rollback.");
        }
        string ticket = Guid.NewGuid().ToString("N");
        string stage = Path.Combine(Home, ".stage-" + ticket);
        string content = Path.Combine(stage, "content");
        Directory.CreateDirectory(content);
        try
        {
            var archive = Path.Combine(stage, "candidate.zip");
            await using (var destination = new FileStream(archive, FileMode.CreateNew, FileAccess.Write, FileShare.None, 65536, true))
            {
                void Report(long count) => progress?.Report(new("Downloading approved package", (double)count / build.Release.Bytes));
                long length;
                if (Uri.TryCreate(build.Source, UriKind.Absolute, out var remote) && remote.Scheme == "https")
                {
                    using var response = await Http.GetAsync(new Uri(remote, build.Release.Package), HttpCompletionOption.ResponseHeadersRead, stop);
                    response.EnsureSuccessStatusCode();
                    await using var stream = await response.Content.ReadAsStreamAsync(stop);
                    length = await CopyBounded(stream, destination, build.Release.Bytes, Report, stop);
                }
                else
                {
                    var path = Path.Combine(Path.GetDirectoryName(build.Source)!, build.Release.Package);
                    RejectLinks(path);
                    await using var stream = File.OpenRead(path);
                    length = await CopyBounded(stream, destination, build.Release.Bytes, Report, stop);
                }
                if (length != build.Release.Bytes) throw new InvalidDataException("Package size differs from the signed manifest.");
            }
            progress?.Report(new("Verifying signed package integrity", 0));
            if (await Hash(archive, stop) != build.Release.Sha256)
                throw new InvalidDataException("Package integrity check failed.");
            await Extract(archive, content, progress, stop);
            await Validate(content, build.Release, false, stop);
            await File.WriteAllBytesAsync(Path.Combine(content, ".manifest.json"), build.Signed, stop);
            progress?.Report(new("Starting an isolated Studio health check", 0));
            await probe(content, stop);
            stop.ThrowIfCancellationRequested();
            string id = build.Release.Version + "-" + ticket[..12];
            var destinationFolder = ResolveBuild(id);
            Directory.Move(content, destinationFolder);
            // The old installation stays selected until the new directory is complete.
            Select(id, old);
            progress?.Report(new("Installation verified", 1));
            return id;
        }
        finally
        {
            try { Directory.Delete(stage, true); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static async Task Extract(string archive, string root, IProgress<PackageProgress>? progress, CancellationToken stop)
    {
        using var zip = ZipFile.OpenRead(archive);
        if (zip.Entries.Count > 24000) throw new InvalidDataException("Package has too many files.");
        long total = 0;
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in zip.Entries)
        {
            stop.ThrowIfCancellationRequested();
            string target = SafePath(root, entry.FullName);
            if ((entry.ExternalAttributes & 0x400) != 0 || (entry.ExternalAttributes >> 16 & 0xF000) == 0xA000 ||
                !names.Add(entry.FullName) || (total += entry.Length) > MaxExpanded)
                throw new InvalidDataException("Package contains unsupported or oversized entries.");
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            await using var output = new FileStream(target, FileMode.CreateNew, FileAccess.Write, FileShare.None, 65536, true);
            await using var input = entry.Open();
            if (await CopyBounded(input, output, entry.Length, null, stop) != entry.Length)
                throw new InvalidDataException("Package entry is incomplete.");
            if (names.Count % 128 == 0)
                progress?.Report(new("Installing files into staging", (double)names.Count / zip.Entries.Count));
        }
    }

    internal Build Installed(string id)
    {
        string folder = ResolveBuild(id);
        string path = Path.Combine(folder, ".manifest.json");
        RejectLinks(path);
        if (new FileInfo(path).Length > 131072) throw new InvalidDataException("Installed manifest exceeds its size limit.");
        var build = Authenticate(File.ReadAllBytes(path), path);
        if (!id.StartsWith(build.Release.Version + "-", StringComparison.Ordinal))
            throw new InvalidDataException("Installed version does not match its signed manifest.");
        return build;
    }

    internal async Task Verify(string id, CancellationToken stop)
    {
        var installed = Installed(id);
        await Validate(ResolveBuild(id), installed.Release, true, stop);
    }

    private static async Task Validate(string content, Release release, bool installed, CancellationToken stop)
    {
        string inventory = Path.Combine(content, "inventory.json");
        RejectLinks(inventory);
        if (new FileInfo(inventory).Length > 4 * 1024 * 1024 || await Hash(inventory, stop) != release.InventorySha256)
            throw new InvalidDataException("The installed inventory does not match the signed build.");
        var items = Read<Dictionary<string, string>>(inventory) ?? throw new InvalidDataException("Inventory is missing.");
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var pair in items)
        {
            stop.ThrowIfCancellationRequested();
            string path = SafePath(content, pair.Key);
            RejectLinks(path);
            if (!seen.Add(pair.Key) || !Hex(64).IsMatch(pair.Value) || await Hash(path, stop) != pair.Value)
                throw new InvalidDataException("Installed file failed verification: " + pair.Key);
        }
        seen.Add("inventory.json");
        if (installed) seen.Add(".manifest.json");
        if (!seen.Contains("Runtime/python.exe") || !seen.Contains("App/studio/desktop_backend.py"))
            throw new InvalidDataException("Package is missing a required entry point.");
        CheckTree(content, content, seen);
        if (seen.Count != 0) throw new InvalidDataException("Package inventory has missing files.");
    }

    private static void CheckTree(string root, string folder, HashSet<string> expected)
    {
        foreach (var path in Directory.EnumerateFileSystemEntries(folder))
        {
            RejectLinks(path);
            if (Directory.Exists(path)) CheckTree(root, path, expected);
            else if (!expected.Remove(Path.GetRelativePath(root, path).Replace('\\', '/')))
                throw new InvalidDataException("Package has an unlisted file.");
        }
    }

    internal void Rollback(string id)
    {
        var old = State();
        if (id == old.Active || !old.History.Contains(id)) throw new InvalidOperationException("Choose a previous verified installation.");
        Select(id, old);
    }

    private void Select(string id, InstallState old)
    {
        var history = new[] { id, old.Active }.Concat(old.History).OfType<string>().Distinct().ToArray();
        Atomic(Pointer, new InstallState(id, history));
    }

    internal string ResolveBuild(string id)
    {
        if (id.Length <= 13 || id[^13] != '-' || !Hex(12).IsMatch(id[^12..]))
            throw new InvalidDataException("Invalid installed version identifier.");
        _ = VersionKey(id[..^13]);
        var folder = Path.Combine(Builds, id);
        RejectLinks(folder);
        return folder;
    }

    internal static void RejectLinks(string path)
    {
        for (string? current = Path.GetFullPath(path); current is not null; current = Path.GetDirectoryName(current))
        {
            FileAttributes attributes;
            try { attributes = File.GetAttributes(current); }
            catch (FileNotFoundException) { continue; }
            catch (DirectoryNotFoundException) { continue; }
            if ((attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("Linked files or folders are not supported here.");
        }
    }

    private static string SafePath(string root, string name)
    {
        if (name.Length > 220 || name.Split('/').Any(part => part is "." or ".." or "" || part.EndsWith('.') ||
                part.EndsWith(' ') || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                Regex.IsMatch(part.Split('.')[0], "^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])$", RegexOptions.IgnoreCase)))
            throw new InvalidDataException("Package contains an unsafe path.");
        return Path.Combine(root, name.Replace('/', Path.DirectorySeparatorChar));
    }

    private static async Task<long> CopyBounded(Stream input, Stream output, long limit, Action<long>? progress, CancellationToken stop)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(stop);
        deadline.CancelAfter(TimeSpan.FromMinutes(20));
        byte[] buffer = new byte[65536];
        long count = 0;
        var last = System.Diagnostics.Stopwatch.StartNew();
        while (true)
        {
            int read = await input.ReadAsync(buffer, deadline.Token);
            if (read == 0) return count;
            if ((count += read) > limit) throw new InvalidDataException("Package exceeded its declared size.");
            await output.WriteAsync(buffer.AsMemory(0, read), deadline.Token);
            if (last.ElapsedMilliseconds > 125)
            {
                progress?.Invoke(count);
                last.Restart();
            }
        }
    }

    internal static async Task<string> Hash(string file, CancellationToken stop)
    {
        await using var stream = File.OpenRead(file);
        return Convert.ToHexStringLower(await SHA256.HashDataAsync(stream, stop));
    }

    private static T? Read<T>(string path) => File.Exists(path) ? JsonSerializer.Deserialize<T>(File.ReadAllBytes(path), Json) : default;

    internal static void Atomic<T>(string path, T value)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(stream, value, Json);
                stream.Flush(true);
            }
            if (File.Exists(path)) File.Replace(temp, path, path + ".previous");
            else File.Move(temp, path);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }
}
