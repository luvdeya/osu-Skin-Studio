#define AppName "osu! Skin Studio"
#define AppVersion "0.2.0"

[Setup]
AppId={{C90D8320-7C25-4F73-9E06-0D10425B8773}
AppName={#AppName}
AppVersion={#AppVersion}
AppComments=Offline desktop app for mixing osu! skins.
DefaultDirName={localappdata}\Programs\osu! Skin Studio
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
SetupIconFile=icon.ico
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\OsuSkinStudio.exe
OutputDir=dist
OutputBaseFilename=OsuSkinStudio-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "dist\OsuSkinStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\osu! Skin Studio"; Filename: "{app}\OsuSkinStudio.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\osu! Skin Studio"; Filename: "{app}\OsuSkinStudio.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\OsuSkinStudio.exe"; Description: "Launch osu! Skin Studio"; Flags: nowait postinstall skipifsilent
