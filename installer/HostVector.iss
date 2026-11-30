#define MyAppName "HostVector"
#define MyAppVersion "1.0.0-beta.2"
#define MyAppExeName "HostVector.Desktop.exe"
[Setup]
AppId={{1B39434D-09AD-4DB5-91C9-21D88735C8B2}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=MisterSane4ek
DefaultDirName={localappdata}\Programs\HostVector
DefaultGroupName=HostVector
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=HostVector-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}
CloseApplications=yes
[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked
; Connection profiles live in {localappdata}\HostVector, outside {app}.
; Neither update nor uninstall deletes them.
[Files]
Source: "..\dist\win-x64\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\HostVector"; Filename: "{app}\{#MyAppExeName}"
Name: "{userdesktop}\HostVector"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,HostVector}"; Flags: nowait postinstall skipifsilent
