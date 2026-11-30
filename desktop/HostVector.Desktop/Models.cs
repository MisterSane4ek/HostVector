using System.ComponentModel;
using System.Globalization;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Avalonia.Media;

namespace HostVector.Desktop;

public sealed class Metrics
{
    public double? Cpu { get; set; }
    public double? Ram { get; set; }
    public double? Disk { get; set; }
    public double? Load { get; set; }
    public double? Uptime { get; set; }
    public string? Interface { get; set; }
    public Dictionary<string, string>? Services { get; set; }
    [JsonPropertyName("service_details")] public Dictionary<string, ServiceDetail>? ServiceDetails { get; set; }
    [JsonPropertyName("agent_version")] public string? AgentVersion { get; set; }
    [JsonPropertyName("services_available")] public bool? ServicesAvailable { get; set; }
    [JsonPropertyName("connections_available")] public bool? ConnectionsAvailable { get; set; }
    public Dictionary<string, long>? Connections { get; set; }
}

public sealed class ServiceDetail
{
    public string? Status { get; set; }
    public string? Result { get; set; }
}

public sealed class NodeSample
{
    public string? Id { get; set; }
    public string? Name { get; set; }
    public string? Ip { get; set; }
    public string? Status { get; set; }
    public int? Port { get; set; }
    public double? Ping { get; set; }
    public double? Tcp { get; set; }
    public bool Agent { get; set; }
    public Metrics? Metrics { get; set; }
    public double? Ts { get; set; }
    public bool Stale { get; set; }
    [JsonPropertyName("rx_mbps")] public double? RxMbps { get; set; }
    [JsonPropertyName("tx_mbps")] public double? TxMbps { get; set; }
    [JsonPropertyName("probe_error")] public string? ProbeError { get; set; }
    [JsonPropertyName("host_status")] public string? HostStatus { get; set; }
    [JsonPropertyName("service_status")] public string? ServiceStatus { get; set; }
    [JsonPropertyName("port_status")] public string? PortStatus { get; set; }
    [JsonPropertyName("vpn_status")] public string? VpnStatus { get; set; }
    [JsonPropertyName("issue_count")] public int? IssueCount { get; set; }
    [JsonPropertyName("monitor_version")] public string? MonitorVersion { get; set; }
    public JsonElement Issues { get; set; }
    [JsonIgnore] public string DisplayName => Presentation.Text(Name, Id ?? "Unnamed server");
    [JsonIgnore] public bool IsStale => Stale || (Ts is double t && double.IsFinite(t) && DateTimeOffset.UtcNow.ToUnixTimeSeconds() - t > 90);
    [JsonIgnore] public string Health => IsStale ? "stale" : Status is "reachable" or "degraded" ? Status : "unknown";
    [JsonIgnore] public bool ValidId => Id is not null && Regex.IsMatch(Id, @"\A[A-Za-z0-9][A-Za-z0-9_-]{0,47}\z");

    public IReadOnlyList<string> IssueMessages()
    {
        if (Issues.ValueKind != JsonValueKind.Array) return Array.Empty<string>();
        var result = new List<string>();
        foreach (var item in Issues.EnumerateArray().Take(100))
        {
            var value = item.ValueKind == JsonValueKind.String ? item.GetString() :
                item.ValueKind == JsonValueKind.Object && item.TryGetProperty("message", out var m) && m.ValueKind == JsonValueKind.String ? m.GetString() : null;
            if (!string.IsNullOrWhiteSpace(value)) result.Add(Presentation.Text(value));
        }
        return result;
    }
}

public static class Presentation
{
    public static readonly IBrush Ink = new SolidColorBrush(Color.Parse("#E9EFF1"));
    public static readonly IBrush Muted = new SolidColorBrush(Color.Parse("#A3B1B8"));
    public static readonly IBrush Accent = new SolidColorBrush(Color.Parse("#65D9CC"));
    public static readonly IBrush Good = new SolidColorBrush(Color.Parse("#8ADEAD"));
    public static readonly IBrush Warning = new SolidColorBrush(Color.Parse("#EFC083"));
    public static readonly IBrush Error = new SolidColorBrush(Color.Parse("#F59494"));
    public static string Text(string? value, string fallback = "—") => string.IsNullOrWhiteSpace(value) ? fallback : value.Length > 300 ? value[..300] + "…" : value;
    public static bool Valid(double? value) => value.HasValue && double.IsFinite(value.Value) && value.Value >= 0;
    public static bool Percent(double? value) => Valid(value) && value <= 100;
    public static string Value(double? value, string suffix = "", int precision = 1) => Valid(value) ? value!.Value.ToString("F" + precision, CultureInfo.CurrentCulture) + suffix : "—";
    public static string HealthLabel(string state) => state switch { "reachable" => "Reachable", "degraded" => "Needs attention", "stale" => "Stale data", _ => "Unconfirmed" };
    public static IBrush HealthBrush(string state) => state switch { "reachable" => Good, "degraded" or "stale" => Warning, _ => Muted };
    public static string StatusLabel(string? state) => state switch
    {
        "REACHABLE" => "Reachable", "UNREACHABLE" => "Unreachable", "NOT_CONFIGURED" => "Not configured",
        "NOT_TESTED" => "Not tested", "UNKNOWN" => "Unconfirmed", "OK" => "Healthy", "DEGRADED" => "Needs attention",
        "RUNNING" or "active/running" => "Running", "ACTIVE" => "Active", "FAILED" or "failed/failed" => "Failed",
        "RESTARTING" => "Restarting", "STOPPED" or "inactive/dead" => "Stopped", "SCHEDULED" => "Scheduled", "EXECUTING" => "Executing", _ => Text(state)
    };
    public static IBrush StatusBrush(string? state) => state switch
    {
        "REACHABLE" or "OK" or "RUNNING" or "ACTIVE" or "active/running" => Good,
        "FAILED" or "failed/failed" or "UNREACHABLE" => Error,
        "DEGRADED" or "RESTARTING" or "STOPPED" or "inactive/dead" => Warning, _ => Muted
    };
    public static string Uptime(double? value)
    {
        if (!Valid(value) || value > 1e12) return "—";
        var time = TimeSpan.FromSeconds(value!.Value);
        return time.Days > 0 ? $"{time.Days}d {time.Hours}h" : $"{time.Hours}h {time.Minutes}m";
    }
    public static string SampleTime(double? value)
    {
        if (!Valid(value) || value > 253402300799) return "No sample received";
        return DateTimeOffset.FromUnixTimeSeconds((long)value!.Value).ToLocalTime().ToString("HH:mm:ss");
    }
}

public sealed class NodeRow : INotifyPropertyChanged
{
    public string Id { get; }
    private NodeSample _sample;
    public NodeRow(NodeSample sample) { Id = sample.Id!; _sample = sample; }
    public string Name => _sample.DisplayName;
    public string Subtitle => $"{Presentation.Text(_sample.Ip)} · {Presentation.HealthLabel(_sample.Health)}";
    public IBrush HealthBrush => Presentation.HealthBrush(_sample.Health);
    public event PropertyChangedEventHandler? PropertyChanged;
    public void Update(NodeSample sample)
    {
        _sample = sample;
        Changed(nameof(Name)); Changed(nameof(Subtitle)); Changed(nameof(HealthBrush));
    }
    private void Changed([CallerMemberName] string? name = null) => PropertyChanged?.Invoke(this,new PropertyChangedEventArgs(name));
}

public sealed record ServiceRow(string Name, string Status, string Result, IBrush Brush);
