; Shakal Camera installer
#define MyAppName "Shakal Camera"
#define MyAppVersion "1.0.0"

[Setup]
AppId={{C3D4E5F6-A7B8-9012-CDEF-345678901234}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=C:/FusionGate/installers
OutputBaseFilename=ShakalCamera_Setup_{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets/icon.ico
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Ярлыки:"; Flags: unchecked

[Files]
Source: "shakal_gui.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "cam.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "config.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "install.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "assets/background.jpg"; DestDir: "{app}/assets"; Flags: ignoreversion skipifsourcedoesntexist
Source: "assets/icon.ico"; DestDir: "{app}/assets"; Flags: ignoreversion skipifsourcedoesntexist
Source: "assets/icon.png"; DestDir: "{app}/assets"; Flags: ignoreversion skipifsourcedoesntexist


[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install.ps1"" -NoLaunch"; WorkingDir: "{app}"; StatusMsg: "Установка зависимостей (venv + pip)..."; Flags: runhidden waituntilterminated

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\__pycache__"
