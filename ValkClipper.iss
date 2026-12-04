[Setup]
AppName=ValkClipper
AppVersion=1.0.0
AppPublisher=ValkClipper
DefaultDirName={localappdata}\Programs\ValkClipper
DefaultGroupName=ValkClipper
UninstallDisplayIcon={app}\ValkClipper.exe
SetupIconFile=icon.ico
OutputDir=dist
OutputBaseFilename=ValkClipperSetup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\ValkClipper\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "cache\*"

[Icons]
Name: "{group}\ValkClipper"; Filename: "{app}\ValkClipper.exe"
Name: "{autodesktop}\ValkClipper"; Filename: "{app}\ValkClipper.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ValkClipper.exe"; Description: "{cm:LaunchProgram,ValkClipper}"; Flags: nowait postinstall skipifsilent
