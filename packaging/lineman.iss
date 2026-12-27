; Inno Setup: the Windows installer. Build with  ISCC /DVersion=x.y.z packaging\lineman.iss
#ifndef Version
  #error Pass /DVersion=x.y.z
#endif
[Setup]
AppId={{B5696C01-1784-40E2-9D75-664E1EF5374C}
AppName=Lineman
AppVersion={#Version}
AppVerName=Lineman {#Version}
AppPublisher=Steve Spence (KK4HFJ)
AppPublisherURL=https://github.com/KK4HFJ/lineman
AppSupportURL=https://github.com/KK4HFJ/lineman/issues
VersionInfoVersion={#Version}
DefaultDirName={autopf}\Lineman
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=Lineman-{#Version}-Windows-Setup
SetupIconFile=..\lineman\assets\icon.ico
UninstallDisplayIcon={app}\lineman.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Claude desktop keeps lineman-mcp.exe running. Setup offers to close it.
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Lineman\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Lineman"; Filename: "{app}\lineman.exe"; AppUserModelID: "KK4HFJ.Lineman"; Comment: "Network scanner and tools"
Name: "{autodesktop}\Lineman"; Filename: "{app}\lineman.exe"; AppUserModelID: "KK4HFJ.Lineman"; Tasks: desktopicon

[Run]
Filename: "{app}\lineman.exe"; Description: "{cm:LaunchProgram,Lineman}"; Flags: nowait postinstall skipifsilent
