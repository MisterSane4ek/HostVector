using System.Text.Json;
using HostVector.Desktop;
var root = Path.Combine(Path.GetTempPath(), "hv-settings-test-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
void Check(bool ok, string description) { if (!ok) throw new Exception(description); Console.WriteLine("PASS: " + description); }
try
{
    Check(SettingsStore.LoadFrom(root, out _).Remember, "new profile remembers by default");
    var old = new ConnectionSettings { Host = "192.0.2.10", User = "monitor", IdentityFile = "example-key-path", Remember = true };
    var legacy = Path.Combine(root, "MivviMonitor"); Directory.CreateDirectory(legacy);
    File.WriteAllText(Path.Combine(legacy, "connection.json"), JsonSerializer.Serialize(old));
    Check(SettingsStore.LoadFrom(root, out var warning).Host == old.Host && warning is null, "legacy import");
    var profile = old with { Host = "192.0.2.11", AutoConnect = true, RemotePort = 12345 };
    SettingsStore.SaveTo(root, profile);
    Check(SettingsStore.LoadFrom(root, out _) == profile, "round trip and current profile priority");
    SettingsStore.SaveTo(root, profile with { Remember = false });
    var cleared = SettingsStore.LoadFrom(root, out _);
    Check(!cleared.Remember && !cleared.AutoConnect && cleared.Host == "", "opt-out prevents legacy reimport");
    var file = Path.Combine(root, "HostVector", "connection.json");
    Check(!File.ReadAllText(file).Contains("192.0.2"), "opt-out stores no host");
    File.WriteAllText(file, "bad json");
    Check(SettingsStore.LoadFrom(root, out warning).Host == "" && warning is not null, "corrupt file is reported");
}
finally { Directory.Delete(root, true); }
