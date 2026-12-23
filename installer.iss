; Inno Setup 6 skripti: PyInstaller papkasini oddiy Setup.exe ga o'raydi.
#define AppName "YouTube Auto Video"
#define AppVersion "1.4.1"
#ifndef AppSourceDir
#define AppSourceDir "dist\YouTubeAutoVideo"
#endif

[Setup]
AppId={{B6E7B1C2-4F2A-4C54-9B7E-5A1D3C0E7A11}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\YouTubeAutoVideo
DefaultGroupName={#AppName}
OutputDir=Output
OutputBaseFilename=YouTubeAutoVideo-Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\YouTubeAutoVideo.exe
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Ish stolida yorliq yaratish"; GroupDescription: "Qo'shimcha:"

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\YouTubeAutoVideo.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\YouTubeAutoVideo.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\YouTubeAutoVideo.exe"; Description: "Dasturni ochish"; Flags: nowait postinstall skipifsilent
