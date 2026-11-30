using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace HostVector.Desktop;

public sealed record ConnectionSettings
{
    public bool ExternalTunnel { get; init; }
    public string Host { get; init; } = "";
    public string User { get; init; } = "";
    public int SshPort { get; init; } = 22;
    public int LocalPort { get; init; } = 18765;
    public int RemotePort { get; init; } = 18765;
    public string IdentityFile { get; init; } = "";
    public string KnownHostsFile { get; init; } = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".ssh", "known_hosts");
    public bool Remember { get; init; } = true;
    public bool AutoConnect { get; init; }

    public void Validate()
    {
        if (LocalPort is < 1 or > 65535) throw new ArgumentException("Enter a valid local API port (1–65535).");
        if (ExternalTunnel) return;
        if (string.IsNullOrWhiteSpace(Host) || Host.Length > 253 || Host.Contains('%') ||
            !(IPAddress.TryParse(Host, out _) || Regex.IsMatch(Host,@"\A[A-Za-z0-9][A-Za-z0-9.-]{0,252}\z") && !Host.Contains("..") && !Host.EndsWith('.')))
            throw new ArgumentException("Enter an IP address or DNS host name, without a URL or port.");
        if (string.IsNullOrWhiteSpace(User) || !Regex.IsMatch(User,@"\A[A-Za-z_][A-Za-z0-9_.-]{0,63}\z"))
            throw new ArgumentException("Enter a valid SSH account name.");
        if (SshPort is < 1 or > 65535 || RemotePort is < 1 or > 65535) throw new ArgumentException("Ports must be between 1 and 65535.");
        if (string.IsNullOrWhiteSpace(IdentityFile) || !Path.IsPathFullyQualified(IdentityFile) || !File.Exists(IdentityFile))
            throw new ArgumentException("Choose an existing private SSH key file. The key stays on your computer.");
        if (string.IsNullOrWhiteSpace(KnownHostsFile) || !Path.IsPathFullyQualified(KnownHostsFile) || !File.Exists(KnownHostsFile))
            throw new ArgumentException("Choose a known_hosts file containing the independently verified server host key.");
        if (KnownHostsFile.IndexOfAny(['"','\r','\n']) >= 0 || IdentityFile.IndexOfAny(['\r','\n']) >= 0)
            throw new ArgumentException("Unsupported characters in the key file paths.");
    }
}

internal static class SettingsStore
{
    private static string Root => Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    public static ConnectionSettings Load(out string? warning) => LoadFrom(Root, out warning);
    public static void Save(ConnectionSettings value) => SaveTo(Root, value);

    internal static ConnectionSettings LoadFrom(string root, out string? warning)
    {
        warning = null;
        try
        {
            var current = Path.Combine(root, "HostVector", "connection.json");
            if (File.Exists(current)) return Read(current);
            var legacy = Path.Combine(root, "MivviMonitor", "connection.json");
            if (File.Exists(legacy))
            {
                var saved = Read(legacy);
                if (saved.Remember)
                {
                    var migrated = saved with { AutoConnect = false };
                    try { SaveTo(root, migrated); }
                    catch (Exception ex) when (IsStorageError(ex))
                    { warning = "Imported old settings, but could not save them to HostVector."; }
                    return migrated;
                }
            }
        }
        catch (Exception ex) when (IsStorageError(ex))
        { warning = "Saved connection settings could not be read. Check the local settings file."; }
        return new();
    }

    private static bool IsStorageError(Exception ex) => ex is IOException or UnauthorizedAccessException or JsonException or NotSupportedException or ArgumentException or System.Security.SecurityException;

    private static ConnectionSettings Read(string path)
    {
        if (new FileInfo(path).Length > 32768) throw new IOException("Connection settings file is too large.");
        var saved = JsonSerializer.Deserialize<ConnectionSettings>(File.ReadAllText(path)) ?? throw new JsonException("Empty connection settings.");
        return saved.Remember ? saved : new ConnectionSettings { Remember = false };
    }

    internal static void SaveTo(string root, ConnectionSettings value)
    {
        if (string.IsNullOrWhiteSpace(root)) throw new IOException("Local application data folder is unavailable.");
        var folder = Path.Combine(root, "HostVector");
        var filePath = Path.Combine(folder, "connection.json");
        Directory.CreateDirectory(folder);
        if (!OperatingSystem.IsWindows()) File.SetUnixFileMode(folder, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
        var path = Path.Combine(folder, Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            using (var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                if (!OperatingSystem.IsWindows()) File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite);
                // Keep only an opt-out marker, preventing legacy re-import after the user forgets a profile.
                if (value.Remember) JsonSerializer.Serialize(stream, value, new JsonSerializerOptions { WriteIndented = true });
                else JsonSerializer.Serialize(stream, new { Remember = false });
                stream.Flush(flushToDisk: true);
            }
            File.Move(path, filePath, true);
        }
        finally { if (File.Exists(path)) File.Delete(path); }
    }
}
