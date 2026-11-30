using Avalonia.Controls;
using Avalonia.Markup.Xaml;
using Avalonia.Platform.Storage;

namespace HostVector.Desktop;

public partial class ConnectionDialog : Window
{
    private T Find<T>(string name) where T:Control => this.FindControl<T>(name) ?? throw new InvalidOperationException(name);
    private string Field(string name)=>Find<TextBox>(name).Text?.Trim()??"";
    private void Set(string name,string value)=>Find<TextBox>(name).Text=value;
    private int Port(string name,string label)
    {
        if(!int.TryParse(Field(name),out var port)||port is <1 or >65535)throw new ArgumentException($"Enter a valid {label} (1–65535).");
        return port;
    }

    public ConnectionDialog() : this(new ConnectionSettings()) { }
    public ConnectionDialog(ConnectionSettings value)
    {
        AvaloniaXamlLoader.Load(this);
        Find<ComboBox>("Mode").SelectedIndex=value.ExternalTunnel?1:0;
        Set("HostField",value.Host);Set("UserField",value.User);Set("SshPortField",value.SshPort.ToString());
        Set("IdentityField",value.IdentityFile);Set("KnownHostsField",value.KnownHostsFile);Set("LocalPortField",value.LocalPort.ToString());Set("RemotePortField",value.RemotePort.ToString());
        var remember=Find<CheckBox>("RememberField");
        var auto=Find<CheckBox>("AutoConnectField");
        remember.IsChecked=value.Remember;
        auto.IsChecked=value.Remember && value.AutoConnect;
        auto.IsEnabled=value.Remember;
        remember.PropertyChanged+=(_,e)=>{if(e.Property==CheckBox.IsCheckedProperty){auto.IsEnabled=remember.IsChecked==true;if(!auto.IsEnabled)auto.IsChecked=false;}};
        Find<ComboBox>("Mode").SelectionChanged+=(_,_)=>UpdateMode();
        Find<Button>("CancelButton").Click+=(_,_)=>Close(null);
        Find<Button>("ApplyButton").Click+=(_,_)=>Apply();
        Find<Button>("BrowseIdentity").Click+=async(_,_)=>await Browse("IdentityField","Select your private SSH key");
        Find<Button>("BrowseKnownHosts").Click+=async(_,_)=>await Browse("KnownHostsField","Select a verified known_hosts file");
        UpdateMode();
    }

    private void UpdateMode()
    {
        var external=Find<ComboBox>("Mode").SelectedIndex==1;
        Find<StackPanel>("SshFields").IsVisible=!external;Find<StackPanel>("ExternalFields").IsVisible=external;
        Find<TextBlock>("ErrorText").IsVisible=false;
    }

    private async Task Browse(string name,string title)
    {
        try
        {
            var files=await StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions{Title=title,AllowMultiple=false});
            if(files.Count>0&&files[0].TryGetLocalPath() is string path)Set(name,path);
        }
        catch(Exception ex) when(ex is IOException or UnauthorizedAccessException or InvalidOperationException or NotSupportedException)
        { ShowError("File picker unavailable. Enter the local path manually."); }
    }

    private void Apply()
    {
        try
        {
            var external=Find<ComboBox>("Mode").SelectedIndex==1;
            var settings=new ConnectionSettings{ExternalTunnel=external,Host=Field("HostField"),User=Field("UserField"),
                IdentityFile=Field("IdentityField"),KnownHostsFile=Field("KnownHostsField"),
                SshPort=external?22:Port("SshPortField","SSH port"),LocalPort=external?Port("LocalPortField","local API port"):18765,
                RemotePort=external?18765:Port("RemotePortField","remote API port"),Remember=Find<CheckBox>("RememberField").IsChecked==true,
                AutoConnect=Find<CheckBox>("RememberField").IsChecked==true && Find<CheckBox>("AutoConnectField").IsChecked==true};
            settings.Validate();Close(settings);
        }
        catch(Exception ex) when(ex is ArgumentException or IOException or UnauthorizedAccessException){ShowError(ex.Message);}
    }
    private void ShowError(string message){var e=Find<TextBlock>("ErrorText");e.Text=message;e.IsVisible=true;}
}
