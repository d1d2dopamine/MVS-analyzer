using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace MvsAnalyzer;

internal sealed class PluginManifest
{
    public string Id { get; set; } = "";
    public string Name { get; set; } = "";
    public string Version { get; set; } = "1.0.0";
    public string Author { get; set; } = "Unknown";
    public string Type { get; set; } = "visualization";
    public string Description { get; set; } = "";
    public string MinAppVersion { get; set; } = "0.6.0";
    public string PackageHash { get; set; } = "";
    public bool Enabled { get; set; } = true;
    public string Folder { get; set; } = "";
}

internal static class PluginManager
{
    private static string Root => Path.Combine(ApplicationDataPaths.RequireLocalApplicationData(), "MVS_Analyzer", "plugins");
    private static readonly string[] Forbidden = { ".dll", ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".hta", ".com", ".scr" };

    public static List<PluginManifest> ListInstalled()
    {
        Directory.CreateDirectory(Root); var output = new List<PluginManifest>();
        foreach (string dir in Directory.GetDirectories(Root))
        {
            if (Path.GetFileName(dir).EndsWith(".installing", StringComparison.OrdinalIgnoreCase)) continue;
            string file = Path.Combine(dir, "plugin.json");
            if (!File.Exists(file)) continue;
            try
            {
                PluginManifest? manifest = JsonSerializer.Deserialize<PluginManifest>(File.ReadAllText(file), JsonOptions()); if (manifest == null) continue;
                manifest.Folder = dir; manifest.Enabled = !File.Exists(Path.Combine(manifest.Folder, "disabled.flag"));
                string hashFile = Path.Combine(manifest.Folder, "package.sha256"); if (File.Exists(hashFile)) manifest.PackageHash = File.ReadAllText(hashFile).Trim(); output.Add(manifest);
            }
            catch { }
        }
        return output.OrderBy(x => x.Name).ToList();
    }

    private const long MaxUnpackedBytes = 64L * 1024 * 1024;
    private const int MaxEntries = 2000;

    private static void CopyBounded(Stream input, Stream output, ref long totalBytes)
    {
        byte[] buffer = new byte[65536];
        int count;
        while ((count = input.Read(buffer, 0, buffer.Length)) != 0)
        {
            totalBytes += count;
            if (totalBytes > MaxUnpackedBytes) throw new InvalidDataException("The unpacked package would exceed 64 MB.");
            output.Write(buffer, 0, count);
        }
    }

    public static PluginManifest Install(string archivePath)
    {
        Directory.CreateDirectory(Root); string hash = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(archivePath))).ToLowerInvariant();
        using var archive = ZipFile.OpenRead(archivePath); ZipArchiveEntry? manifestEntry = archive.Entries.FirstOrDefault(e => string.Equals(e.FullName.Replace('\\','/'), "plugin.json", StringComparison.OrdinalIgnoreCase));
        if (manifestEntry == null) throw new InvalidDataException("plugin.json was not found at the package root.");
        if (archive.Entries.Count > MaxEntries) throw new InvalidDataException($"The package contains more than {MaxEntries} files.");
        if (archive.Entries.Sum(e => e.Length) > MaxUnpackedBytes) throw new InvalidDataException("The unpacked package would exceed 64 MB.");
        foreach (ZipArchiveEntry entry in archive.Entries)
        {
            string normalized = entry.FullName.Replace('\\', '/');
            if (normalized.StartsWith('/') || normalized.Contains("../", StringComparison.Ordinal) || Forbidden.Contains(Path.GetExtension(normalized), StringComparer.OrdinalIgnoreCase)) throw new InvalidDataException($"Unsafe plugin entry: {entry.FullName}");
        }
        long manifestBytes = 0;
        PluginManifest? manifest;
        using (var memory = new MemoryStream())
        {
            using (var input = manifestEntry.Open()) CopyBounded(input, memory, ref manifestBytes);
            memory.Position = 0;
            manifest = JsonSerializer.Deserialize<PluginManifest>(memory, JsonOptions());
        }
        if (manifest == null || !Regex.IsMatch(manifest.Id, "^[a-z0-9][a-z0-9._-]{2,63}$")) throw new InvalidDataException("Plugin id must contain 3–64 lowercase letters, digits, dots, underscores or hyphens.");
        if (manifest.Type is not ("visualization" or "import-export")) throw new InvalidDataException("Only visualization and import-export plugins are allowed.");
        if (!Version.TryParse(manifest.MinAppVersion, out Version? required)) required = new Version(0, 0);
        if (required > Version.Parse(ReleaseInfo.Version)) throw new InvalidDataException($"This plugin requires MVS Analyzer {manifest.MinAppVersion} or newer.");
        string target = Path.Combine(Root, manifest.Id); string temp = target + ".installing"; if (Directory.Exists(temp)) Directory.Delete(temp, true); Directory.CreateDirectory(temp);
        try
        {
            long extractedBytes = 0;
            string tempRoot = Path.GetFullPath(temp) + Path.DirectorySeparatorChar;
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                if (string.IsNullOrEmpty(entry.Name)) continue; string destination = Path.GetFullPath(Path.Combine(temp, entry.FullName)); if (!destination.StartsWith(tempRoot, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Unsafe plugin path.");
                Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
                using var input = entry.Open();
                using var output = new FileStream(destination, FileMode.Create, FileAccess.Write, FileShare.None);
                CopyBounded(input, output, ref extractedBytes);
            }
            File.WriteAllText(Path.Combine(temp, "package.sha256"), hash); if (Directory.Exists(target)) Directory.Delete(target, true); Directory.Move(temp, target);
        }
        catch
        {
            try { if (Directory.Exists(temp)) Directory.Delete(temp, true); } catch { }
            throw;
        }
        manifest.PackageHash = hash; manifest.Folder = target; manifest.Enabled = true; return manifest;
    }

    public static void SetEnabled(PluginManifest plugin, bool enabled)
    {
        string flag = Path.Combine(plugin.Folder, "disabled.flag"); if (enabled) { if (File.Exists(flag)) File.Delete(flag); } else File.WriteAllText(flag, "disabled");
    }
    public static void Remove(PluginManifest plugin) { if (Directory.Exists(plugin.Folder)) Directory.Delete(plugin.Folder, true); }
    public static IEnumerable<string> EnabledTemplateFiles() => ListInstalled().Where(x => x.Enabled && x.Type == "visualization").SelectMany(x => Directory.Exists(Path.Combine(x.Folder, "templates")) ? Directory.GetFiles(Path.Combine(x.Folder, "templates"), "*.json") : Array.Empty<string>());
    private static JsonSerializerOptions JsonOptions() => new() { PropertyNameCaseInsensitive = true, WriteIndented = true };
}
