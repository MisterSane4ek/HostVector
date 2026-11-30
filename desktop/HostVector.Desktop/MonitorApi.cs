using System.Net;
using System.Text.Json;

namespace HostVector.Desktop;

public sealed class MonitorApi : IDisposable
{
    private const int MaxBody = 32 * 1024 * 1024;
    private static readonly JsonSerializerOptions JsonOptions = new() { PropertyNameCaseInsensitive = true, MaxDepth = 32 };
    private readonly HttpClient _client;

    public MonitorApi(int localPort)
    {
        if (localPort is < 1 or > 65535) throw new ArgumentOutOfRangeException(nameof(localPort));
        _client = new HttpClient(new SocketsHttpHandler
        {
            UseProxy = false, AllowAutoRedirect = false, UseCookies = false,
            ConnectTimeout = TimeSpan.FromSeconds(4), PooledConnectionLifetime = TimeSpan.FromMinutes(2),
            AutomaticDecompression = DecompressionMethods.None
        }) { BaseAddress = new Uri($"http://127.0.0.1:{localPort}/"), Timeout = Timeout.InfiniteTimeSpan };
    }

    private async Task<T> ReadAsync<T>(string path, CancellationToken cancellation) where T:class
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        timeout.CancelAfter(TimeSpan.FromSeconds(10));
        using var response = await _client.GetAsync(path,HttpCompletionOption.ResponseHeadersRead,timeout.Token).ConfigureAwait(false);
        response.EnsureSuccessStatusCode();
        if (response.Content.Headers.ContentLength > MaxBody) throw new InvalidDataException("API response exceeds 32 MiB.");
        await using var source = await response.Content.ReadAsStreamAsync(timeout.Token).ConfigureAwait(false);
        using var target = new MemoryStream();
        var buffer = new byte[65536];
        while (true)
        {
            var read = await source.ReadAsync(buffer.AsMemory(),timeout.Token).ConfigureAwait(false);
            if (read == 0) break;
            if (target.Length + read > MaxBody) throw new InvalidDataException("API response exceeds 32 MiB.");
            target.Write(buffer,0,read);
        }
        target.Position = 0;
        return await JsonSerializer.DeserializeAsync<T>(target,JsonOptions,timeout.Token).ConfigureAwait(false)
            ?? throw new InvalidDataException("Empty JSON response.");
    }

    public async Task<IReadOnlyList<NodeSample>> StatusAsync(CancellationToken token)
    {
        var values = await ReadAsync<List<NodeSample?>>("api/status",token).ConfigureAwait(false);
        if (values.Count > 256) throw new InvalidDataException("Unexpected server inventory size.");
        var ids = new HashSet<string>(StringComparer.Ordinal);
        if (values.Any(n => n is null || !n.ValidId || !ids.Add(n.Id!)))
            throw new InvalidDataException("API returned an invalid or duplicate server identifier.");
        return values.Select(n=>n!).ToArray();
    }

    public async Task<IReadOnlyList<NodeSample>> HistoryAsync(string id,int hours,CancellationToken token)
    {
        if (!System.Text.RegularExpressions.Regex.IsMatch(id,@"\A[A-Za-z0-9][A-Za-z0-9_-]{0,47}\z") || hours is not (1 or 6 or 24))
            throw new ArgumentException("Invalid history request.");
        var values = await ReadAsync<List<NodeSample?>>($"api/history/{Uri.EscapeDataString(id)}?hours={hours}",token).ConfigureAwait(false);
        var start=DateTimeOffset.UtcNow.ToUnixTimeSeconds()-hours*3600;
        return values.Where(n=>n is not null && n.Id==id && Presentation.Valid(n.Ts) && n.Ts>=start).Select(n=>n!).OrderBy(n=>n.Ts).TakeLast(6000).ToArray();
    }
    public void Dispose()=>_client.Dispose();
}
