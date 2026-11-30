using System.Diagnostics;
using System.Net;
using System.Net.Sockets;

namespace HostVector.Desktop;

public sealed class SshTunnel : IDisposable
{
    private readonly Process _process;
    private readonly object _gate = new();
    private string _lastError = "";
    private bool _disposed;
    private SshTunnel(Process process)
    {
        _process=process;
        _process.ErrorDataReceived += (_,args)=>
        {
            if (string.IsNullOrWhiteSpace(args.Data)) return;
            lock (_gate) _lastError=Presentation.Text(args.Data, "");
        };
    }

    public bool HasExited
    {
        get { try { return _process.HasExited; } catch (InvalidOperationException) { return true; } }
    }
    public string LastError { get { lock (_gate) return _lastError; } }

    public static SshTunnel Start(ConnectionSettings settings)
    {
        settings.Validate();
        if (settings.ExternalTunnel) throw new InvalidOperationException("External tunnel mode does not start SSH.");
        var candidates=OperatingSystem.IsWindows() ?
            new[]{Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"OpenSSH","ssh.exe")} :
            new[]{"/usr/bin/ssh","/bin/ssh"};
        var executable=candidates.FirstOrDefault(File.Exists) ?? throw new FileNotFoundException("System OpenSSH client not found. Install it or use an existing local tunnel.");
        var listener = new TcpListener(IPAddress.Loopback,0);
        listener.Start();
        var port=((IPEndPoint)listener.LocalEndpoint).Port;
        listener.Stop();
        var info=new ProcessStartInfo(executable){UseShellExecute=false,CreateNoWindow=true,RedirectStandardError=true,RedirectStandardInput=true};
        string knownHosts=settings.KnownHostsFile.Replace('\\','/');
        string[] args=["-F","none","-N","-T","-L",$"127.0.0.1:{port}:127.0.0.1:{settings.RemotePort}",
            "-p",settings.SshPort.ToString(System.Globalization.CultureInfo.InvariantCulture),"-i",settings.IdentityFile,
            "-o","ExitOnForwardFailure=yes","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes",
            "-o","IdentitiesOnly=yes","-o",$"UserKnownHostsFile=\"{knownHosts}\"","-o","GlobalKnownHostsFile=none",
            "-o","ForwardAgent=no","-o","ConnectTimeout=8","-o","ServerAliveInterval=15","-o","ServerAliveCountMax=2",
            "--",$"{settings.User}@{settings.Host}"];
        foreach(var arg in args)info.ArgumentList.Add(arg);
        var process=new Process{StartInfo=info,EnableRaisingEvents=true};
        var tunnel=new SshTunnel(process){LocalPort=port};
        try
        {
            if(!process.Start())throw new IOException("Could not start OpenSSH.");
            process.StandardInput.Close();
            process.BeginErrorReadLine();
            return tunnel;
        }
        catch{tunnel.Dispose();throw;}
    }

    public int LocalPort { get; private init; }
    public void Dispose()
    {
        if(_disposed)return;_disposed=true;
        try{if(!_process.HasExited)_process.Kill(entireProcessTree:true);}
        catch(Exception ex) when(ex is InvalidOperationException or System.ComponentModel.Win32Exception or NotSupportedException){}
        _process.Dispose();
    }
}
