using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Text.Json;
using Avalonia.Controls;
using Avalonia.Markup.Xaml;
using Avalonia.Media;
using Avalonia.Controls.Shapes;

namespace HostVector.Desktop;

public partial class MainWindow : Window
{
    private IReadOnlyList<NodeSample> _nodes=Array.Empty<NodeSample>();
    private IReadOnlyList<NodeSample> _history=Array.Empty<NodeSample>();
    private readonly ObservableCollection<NodeRow> _visible=new();
    private readonly Dictionary<string,NodeRow> _rows=new(StringComparer.Ordinal);
    private readonly ObservableCollection<string> _activity=new();
    private readonly Dictionary<string,string> _stable=new(StringComparer.Ordinal);
    private readonly Dictionary<string,(string State,DateTimeOffset Since)> _candidates=new(StringComparer.Ordinal);
    private string? _selected;
    private int _hours=1;
    private string? _historyKey;
    private DateTimeOffset _lastHistory;
    private long _historyEpoch;
    private bool _hasSnapshot,_paused,_live,_updatingList,_forceHistory,_dialogOpen,_closing;
    private CancellationTokenSource? _sessionCts,_historyCts;
    private SemaphoreSlim? _wake;
    private Task? _sessionTask;
    private SshTunnel? _activeTunnel;
    private ConnectionSettings _settings;
    private string? _settingsWarning;

    private T Find<T>(string name) where T:Control => this.FindControl<T>(name) ?? throw new InvalidOperationException(name);
    private void Text(string name,string value,IBrush? brush=null)
    {
        var block=Find<TextBlock>(name);block.Text=value;
        if(brush is not null)block.Foreground=brush;
    }

    public MainWindow()
    {
        AvaloniaXamlLoader.Load(this);
        _settings=SettingsStore.Load(out _settingsWarning);
        Opened+=(_,_)=>
        {
            ShowNotice(_settingsWarning);
            if (!_settings.Remember || !_settings.AutoConnect || _sessionCts is not null) return;
            try { _settings.Validate(); BeginSession(_settings); }
            catch (Exception ex) when (IsConnectionFailure(ex))
            { ShowNotice("Saved connection needs attention. Open Connect to review the settings."); }
        };
        Find<ListBox>("NodeList").ItemsSource=_visible;
        Find<ItemsControl>("ActivityList").ItemsSource=_activity;
        Find<Button>("ConnectButton").Click+=async(_,_)=>await ConnectOrDisconnect();
        Find<Button>("EmptyConnectButton").Click+=async(_,_)=>await ConnectOrDisconnect();
        Find<Button>("PauseButton").Click+=(_,_)=>TogglePause();
        Find<Button>("RefreshButton").Click+=(_,_)=>{_forceHistory=true;Signal();};
        Find<TextBox>("SearchBox").TextChanged+=(_,_)=>UpdateNodeList();
        Find<ListBox>("NodeList").SelectionChanged+=(_,_)=>
        {
            if(!_updatingList&&Find<ListBox>("NodeList").SelectedItem is NodeRow row)SelectNode(row.Id);
        };
        Find<ComboBox>("HistoryRange").SelectionChanged+=(_,_)=>
        {
            var index=Find<ComboBox>("HistoryRange").SelectedIndex;
            if(index<0||index>2)return;
            var value=new[]{1,6,24}[index];if(value==_hours)return;
            _hours=value;ResetHistory();Signal();
        };
        Closed+=(_,_)=>
        {
            _closing=true;_sessionCts?.Cancel();_historyCts?.Cancel();_activeTunnel?.Dispose();
        };
    }

    private async Task ConnectOrDisconnect()
    {
        if(_closing||_dialogOpen)return;
        if(_sessionCts is not null)
        {
            Find<Button>("ConnectButton").IsEnabled=false;
            _sessionCts.Cancel();_historyCts?.Cancel();
            if(_sessionTask is not null)await _sessionTask;
            if(!_closing)Find<Button>("ConnectButton").IsEnabled=true;
            return;
        }
        _dialogOpen=true;
        try
        {
            var chosen=await new ConnectionDialog(_settings).ShowDialog<ConnectionSettings?>(this);
            if(chosen is null||_closing)return;
            _settings=chosen;_settingsWarning=null;
            try{SettingsStore.Save(chosen);}
            catch(Exception ex) when(ex is IOException or UnauthorizedAccessException or NotSupportedException or JsonException or ArgumentException or System.Security.SecurityException)
            {_settingsWarning="Connection settings could not be saved locally. Check %LOCALAPPDATA%\\HostVector.";}
            BeginSession(chosen);
        }
        finally{_dialogOpen=false;}
    }

    private void BeginSession(ConnectionSettings settings)
    {
        _nodes=Array.Empty<NodeSample>();_selected=null;_rows.Clear();_activity.Clear();_stable.Clear();_candidates.Clear();
        _hasSnapshot=false;_paused=false;_live=false;ResetHistory();
        Find<StackPanel>("ActivityPanel").IsVisible=false;
        var cts=new CancellationTokenSource();var wake=new SemaphoreSlim(0,1);
        _sessionCts=cts;_wake=wake;
        Find<Button>("ConnectButton").Content="Disconnect";
        Find<Button>("PauseButton").IsEnabled=true;Find<Button>("PauseButton").Content="Pause";
        Find<Button>("RefreshButton").IsEnabled=true;Find<Button>("EmptyConnectButton").IsEnabled=false;
        Text("VersionText","1.0 beta.2 · Desktop");
        SetConnection("Connecting…",Presentation.Muted);
        RenderSnapshot();ShowNotice(_settingsWarning);
        _sessionTask=RunSessionAsync(settings,cts,wake);
    }

    private async Task RunSessionAsync(ConnectionSettings settings,CancellationTokenSource cts,SemaphoreSlim wake)
    {
        await Task.Yield();
        var token=cts.Token;
        string? failure=null;
        try
        {
            var restarts=0;
            while(!token.IsCancellationRequested)
            {
                SshTunnel? tunnel=null;
                try
                {
                    if(!settings.ExternalTunnel)
                    {
                        SetConnection(restarts==0?"Opening SSH…":"Reconnecting…",Presentation.Muted);
                        tunnel=SshTunnel.Start(settings);_activeTunnel=tunnel;
                        await Task.Delay(750,token);
                    }
                    using var api=new MonitorApi(tunnel?.LocalPort??settings.LocalPort);
                    var failures=0;
                    while(!token.IsCancellationRequested)
                    {
                        if(tunnel?.HasExited==true)throw new IOException("SSH tunnel closed. "+Presentation.Text(tunnel.LastError,"Check the server and host key."));
                        if(_paused){await wake.WaitAsync(TimeSpan.FromSeconds(8),token);continue;}
                        try
                        {
                            var samples=await api.StatusAsync(token);
                            token.ThrowIfCancellationRequested();
                            if(_paused)continue;
                            failures=0;restarts=0;_nodes=samples;_hasSnapshot=true;_live=true;
                            if(!_nodes.Any(n=>n.Id==_selected))
                            {_selected=_nodes.FirstOrDefault()?.Id;ResetHistory();}
                            SetConnection("Updated "+DateTime.Now.ToString("HH:mm:ss"),Presentation.Good);
                            TrackChanges(samples);RenderSnapshot();
                            await UpdateHistory(api,token);
                        }
                        catch(Exception ex) when(!token.IsCancellationRequested&&IsConnectionFailure(ex))
                        {
                            if(_paused)continue;
                            failures++;_live=false;SetConnection("API unavailable",Presentation.Error);
                            RenderSnapshot();ShowNotice("The local API is unavailable. "+(_hasSnapshot?"Showing the last received snapshot.":"Check the monitor service and SSH tunnel.")+(failures<5?" Retrying…":""));
                            if(!settings.ExternalTunnel&&failures>=5)throw new IOException("The API did not respond through the SSH tunnel.");
                        }
                        await wake.WaitAsync(TimeSpan.FromSeconds(8),token);
                    }
                }
                catch(Exception ex) when(!token.IsCancellationRequested&&IsConnectionFailure(ex))
                {
                    _live=false;failure=Presentation.Text(ex.Message,"Connection failed.");
                    if(settings.ExternalTunnel||++restarts>=3){SetConnection("Connection failed",Presentation.Error);break;}
                    SetConnection("Reconnecting…",Presentation.Warning);RenderSnapshot();
                    ShowNotice(failure+" Retrying the SSH connection.");
                }
                finally{_activeTunnel=null;tunnel?.Dispose();}
                if(!token.IsCancellationRequested)await Task.Delay(TimeSpan.FromSeconds(5*restarts),token);
            }
        }
        catch(OperationCanceledException) when(token.IsCancellationRequested){}
        catch(Exception ex)
        {
            failure=Presentation.Text(ex.Message,"Unexpected connection failure.");
        }
        finally
        {
            if(ReferenceEquals(_sessionCts,cts))
            {
                _sessionCts=null;_wake=null;_sessionTask=null;_live=false;_paused=false;
                if(!_closing)
                {
                    Find<Button>("ConnectButton").Content="Connect";
                    Find<Button>("ConnectButton").IsEnabled=true;
                    Find<Button>("EmptyConnectButton").IsEnabled=true;
                    Find<Button>("PauseButton").IsEnabled=false;Find<Button>("PauseButton").Content="Pause";
                    Find<Button>("RefreshButton").IsEnabled=false;
                    SetConnection(token.IsCancellationRequested?"Disconnected":"Connection failed",token.IsCancellationRequested?Presentation.Muted:Presentation.Error);
                    RenderSnapshot();
                    ShowNotice(token.IsCancellationRequested?(_hasSnapshot?"Disconnected. Showing the last received snapshot.":null):failure??"Connection failed. Check the SSH settings and try again.");
                }
            }
            cts.Dispose();wake.Dispose();
        }
    }

    private static bool IsConnectionFailure(Exception ex)=>ex is IOException or HttpRequestException or JsonException or OperationCanceledException or Win32Exception or UnauthorizedAccessException or ArgumentException or InvalidOperationException;

    private async Task UpdateHistory(MonitorApi api,CancellationToken token)
    {
        var id=_selected;if(id is null||_paused)return;
        var range=_hours;var key=$"{id}/{range}";
        if(!_forceHistory&&_historyKey==key&&DateTimeOffset.UtcNow-_lastHistory<TimeSpan.FromSeconds(30))return;
        _forceHistory=false;var epoch=_historyEpoch;
        using var cts=CancellationTokenSource.CreateLinkedTokenSource(token);_historyCts=cts;
        Text("HistoryText","Loading history…");
        try
        {
            var samples=await api.HistoryAsync(id,range,cts.Token);
            token.ThrowIfCancellationRequested();
            if(epoch!=_historyEpoch||_paused||cts.IsCancellationRequested)return;
            _history=samples;_historyKey=key;_lastHistory=DateTimeOffset.UtcNow;
            Text("HistoryText",samples.Count>0?$"{samples.Count} samples · past {range}h":"No stored samples in this range");
            DrawHistory();
        }
        catch(Exception ex) when(!token.IsCancellationRequested&&IsConnectionFailure(ex))
        {
            if(epoch==_historyEpoch&&!_paused&&!cts.IsCancellationRequested)
                Text("HistoryText",_history.Count>0?"History refresh failed · showing previous samples":"History unavailable");
        }
        finally{if(ReferenceEquals(_historyCts,cts))_historyCts=null;}
    }

    private void Signal()
    {
        var wake=_wake;if(wake is null||wake.CurrentCount>0)return;
        try{wake.Release();}catch(SemaphoreFullException){}catch(ObjectDisposedException){}
    }
    private void SetConnection(string label,IBrush brush)
    {
        if(_closing)return;
        Text("ConnectionText",label,brush);Find<Ellipse>("ConnectionDot").Fill=brush;
    }
    private void ShowNotice(string? message)
    {
        if(_closing)return;
        Find<Border>("Notice").IsVisible=!string.IsNullOrEmpty(message);Text("NoticeText",message??"");
    }
    private void TogglePause()
    {
        if(_sessionCts is null)return;
        _paused=!_paused;
        Find<Button>("PauseButton").Content=_paused?"Resume":"Pause";
        Find<Button>("RefreshButton").IsEnabled=!_paused;
        if(_paused)
        {
            _historyEpoch++;_historyCts?.Cancel();_candidates.Clear();
            SetConnection("Paused",Presentation.Warning);Text("HistoryText","Updates paused");
            ShowNotice("Updates paused. Values are from the last displayed snapshot.");
        }
        else{_forceHistory=true;SetConnection("Resuming…",Presentation.Muted);Signal();}
    }
    private void ResetHistory()
    {
        _historyEpoch++;_historyCts?.Cancel();_history=Array.Empty<NodeSample>();_historyKey=null;_forceHistory=true;
        Text("HistoryText",_paused?"Resume updates to load history":"Waiting for measurements");DrawHistory();
    }
    private void DrawHistory()
    {
        Find<MetricChart>("ResourceChart").SetData(_history,_hours);Find<MetricChart>("NetworkChart").SetData(_history,_hours);
    }
    private void SelectNode(string id)
    {
        if(_selected==id)return;
        _selected=id;ResetHistory();RenderSnapshot();Signal();
    }

    private void UpdateNodeList()
    {
        if(_closing)return;
        _updatingList=true;
        try
        {
            var valid=new HashSet<string>(_nodes.Select(n=>n.Id!),StringComparer.Ordinal);
            foreach(var key in _rows.Keys.Where(k=>!valid.Contains(k)).ToArray())_rows.Remove(key);
            var query=Find<TextBox>("SearchBox").Text?.Trim()??"";
            var desired=new List<NodeRow>();
            foreach(var n in _nodes)
            {
                if(!_rows.TryGetValue(n.Id!,out var row))_rows[n.Id!]=row=new NodeRow(n);else row.Update(n);
                if(n.DisplayName.Contains(query,StringComparison.OrdinalIgnoreCase)||(n.Ip??"").Contains(query,StringComparison.OrdinalIgnoreCase))desired.Add(row);
            }
            for(var i=_visible.Count-1;i>=0;i--)if(!desired.Contains(_visible[i]))_visible.RemoveAt(i);
            for(var i=0;i<desired.Count;i++)
            {
                var index=_visible.IndexOf(desired[i]);
                if(index<0)_visible.Insert(i,desired[i]);else if(index!=i)_visible.Move(index,i);
            }
            var list=Find<ListBox>("NodeList");var selection=desired.FirstOrDefault(x=>x.Id==_selected);
            if(!ReferenceEquals(list.SelectedItem,selection))list.SelectedItem=selection;
            var empty=Find<TextBlock>("ListEmpty");empty.IsVisible=desired.Count==0;empty.Text=_nodes.Count>0?"No matching servers.":_hasSnapshot?"No servers configured.":"Connect to load servers.";
        }
        finally{_updatingList=false;}
    }

    private void RenderSnapshot()
    {
        if(_closing)return;
        var count=_nodes.Count;string Count(int n)=>_hasSnapshot?n.ToString():"—";
        Text("NodeCount",Count(count));Text("TotalText",Count(count));
        Text("ReachableText",Count(_nodes.Count(n=>n.Health=="reachable")));Text("DegradedText",Count(_nodes.Count(n=>n.Health=="degraded")));
        Text("UnknownText",Count(_nodes.Count(n=>n.Health is "unknown" or "stale")));
        Text("AgentsText",_hasSnapshot?$"{_nodes.Count(n=>n.Agent&&!n.IsStale)}/{count}":"—");
        UpdateNodeList();
        var n=_nodes.FirstOrDefault(x=>x.Id==_selected);
        Find<Border>("EmptyPanel").IsVisible=n is null;
        Find<StackPanel>("DetailsPanel").IsVisible=n is not null;
        if(n is null)
        {
            Text("EmptyTitle",_hasSnapshot?"No servers available":"Connect to your monitor");
            Text("EmptyText",_hasSnapshot?"Configure servers in the central monitor and refresh.":_sessionCts is null?"Use an existing local SSH tunnel or connect using your verified server host key and private SSH key. No credentials are sent to a third-party service.":"Waiting for the local monitoring API to respond.");
            return;
        }
        var m=n.Metrics;
        Text("SelectedName",n.DisplayName);Text("SelectedAddress",Presentation.Text(n.Ip)+(n.Port.HasValue?$" · TCP {n.Port}":" · No TCP probe configured"));
        Text("SelectedHealth",Presentation.HealthLabel(n.Health),Presentation.HealthBrush(n.Health));
        Text("SampleText",Presentation.Valid(n.Ts)?"Sample "+Presentation.SampleTime(n.Ts):"No sample received");
        if(!string.IsNullOrWhiteSpace(n.MonitorVersion))Text("VersionText","1.0 beta.2 · Core "+Presentation.Text(n.MonitorVersion));
        SetCheck("HostText",n.HostStatus);SetCheck("ServiceText",n.ServiceStatus);
        SetCheck("PortText",n.PortStatus??(n.Port is null?"NOT_CONFIGURED":null));SetCheck("VpnText",n.VpnStatus??"NOT_TESTED");
        Text("AgentText",n.Agent?"Agent "+Presentation.Text(m?.AgentVersion,"legacy"):"Agent not reporting");
        SetMetric("CpuText","CpuBar",m?.Cpu);SetMetric("RamText","RamBar",m?.Ram);SetMetric("DiskText","DiskBar",m?.Disk);
        Text("PingText",Presentation.Value(n.Ping," ms"));Text("TcpText",Presentation.Value(n.Tcp," ms"));
        Text("RxText",Presentation.Value(n.RxMbps,"",2));Text("TxText",Presentation.Value(n.TxMbps,"",2));
        Text("UptimeText",Presentation.Uptime(m?.Uptime));Text("LoadText",Presentation.Value(m?.Load,"",2));Text("InterfaceText",Presentation.Text(m?.Interface));
        Text("SocketsText",m?.Connections is not null&&m.ConnectionsAvailable!=false?m.Connections.Values.Where(v=>v>=0&&v<=1_000_000_000).Sum().ToString():"—");
        var services=(m?.Services??new Dictionary<string,string>()).Take(256).Select(kv=>
        {
            ServiceDetail? detail=null;m?.ServiceDetails?.TryGetValue(kv.Key,out detail);
            var state=detail?.Status??kv.Value;
            return new ServiceRow(Presentation.Text(kv.Key),Presentation.StatusLabel(state),Presentation.Text(detail?.Result??kv.Value),Presentation.StatusBrush(state));
        }).OrderBy(s=>s.Status=="Failed"?0:s.Status is "Restarting" or "Stopped"?1:2).ThenBy(s=>s.Name,StringComparer.OrdinalIgnoreCase).ToArray();
        Find<ItemsControl>("ServicesList").ItemsSource=services;
        var available=n.Agent&&m?.ServicesAvailable!=false;
        Text("ServiceCountText",available?$"{services.Length} monitored":"Unavailable");
        Find<TextBlock>("ServicesEmpty").IsVisible=services.Length==0;Text("ServicesEmpty",available?"No matching services. Configure the agent service list if needed.":"Service inventory is unavailable.");
        var issues=n.IssueMessages();
        if(issues.Count==0&&n.IssueCount>0)issues=new[]{$"{n.IssueCount} issue(s) reported. The core did not provide details."};
        Find<ItemsControl>("IssueList").ItemsSource=issues;Find<Border>("IssuesPanel").IsVisible=issues.Count>0;
        if(_paused)ShowNotice("Updates paused. Values are from the last displayed snapshot.");
        else if(!_live)ShowNotice("API disconnected. Values are the last received snapshot.");
        else if(n.IsStale)ShowNotice("The latest sample is older than 90 seconds. Values below are last observed.");
        else if(!string.IsNullOrWhiteSpace(n.ProbeError))ShowNotice("Agent collection did not complete ("+Presentation.Text(n.ProbeError)+"). Missing measurements are not replaced with zeros.");
        else ShowNotice(_settingsWarning);
    }
    private void SetCheck(string name,string? value)=>Text(name,Presentation.StatusLabel(value),Presentation.StatusBrush(value));
    private void SetMetric(string text,string bar,double? value)
    {
        Text(text,Presentation.Percent(value)?Presentation.Value(value,"%"):"—");
        var p=Find<ProgressBar>(bar);p.IsVisible=Presentation.Percent(value);
        if(p.IsVisible){p.Value=value!.Value;p.Foreground=value>=90?Presentation.Warning:Presentation.Accent;}
    }
    private void TrackChanges(IReadOnlyList<NodeSample> nodes)
    {
        var now=DateTimeOffset.UtcNow;
        var ids=nodes.Select(n=>n.Id!).ToHashSet(StringComparer.Ordinal);
        foreach(var id in _stable.Keys.Where(k=>!ids.Contains(k)).ToArray()){_stable.Remove(id);_candidates.Remove(id);}
        foreach(var n in nodes)
        {
            if(n.IsStale||!Presentation.Valid(n.Ts)){_candidates.Remove(n.Id!);continue;}
            var state=n.Health;var id=n.Id!;
            if(!_stable.TryGetValue(id,out var old)){_stable[id]=state;continue;}
            if(old==state){_candidates.Remove(id);continue;}
            if(!_candidates.TryGetValue(id,out var pending)||pending.State!=state){_candidates[id]=(state,now);continue;}
            if(now-pending.Since<TimeSpan.FromSeconds(60))continue;
            _stable[id]=state;_candidates.Remove(id);
            _activity.Insert(0,$"{now.ToLocalTime():HH:mm:ss} · {n.DisplayName}: {Presentation.HealthLabel(old)} → {Presentation.HealthLabel(state)}");
            if(_activity.Count>20)_activity.RemoveAt(_activity.Count-1);
        }
        Find<StackPanel>("ActivityPanel").IsVisible=_activity.Count>0;
    }
}
