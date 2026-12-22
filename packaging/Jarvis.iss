#define AppName "Jarvis"
#define AppVersion "5.5.0"
#define AppPublisher "Jarvis"
#define AppExeName "Jarvis.exe"
#ifndef AppExeSource
#define AppExeSource "..\dist\Jarvis.exe"
#endif

[Setup]
AppId={{E48C99F3-6220-4F2B-9A9D-3730A41882DB}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={userappdata}\Jarvis
UsePreviousAppDir=no
DefaultGroupName=Jarvis
DisableProgramGroupPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Jarvis-Setup
SetupIconFile=..\assets\jarvis.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName} {#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"; Flags: unchecked

[Dirs]
Name: "{app}\assets"
Name: "{app}\data"
Name: "{app}\data\skills"
Name: "{app}\data\voices"
Name: "{app}\data\models"
Name: "{app}\llama_runtime"

[Files]
Source: "{#AppExeSource}"; DestDir: "{app}"; DestName: "{#AppExeName}"; Flags: ignoreversion
Source: "..\assets\jarvis.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\runtime\llama\*"; DestDir: "{app}\llama_runtime"; Flags: ignoreversion
Source: "defaults\data\config.json"; DestDir: "{app}\data"; Flags: onlyifdoesntexist
Source: "defaults\data\USER.md"; DestDir: "{app}\data"; Flags: onlyifdoesntexist
Source: "defaults\data\scheduled_tasks.json"; DestDir: "{app}\data"; Flags: onlyifdoesntexist
Source: "defaults\data\jarvis_memory.json"; DestDir: "{app}\data"; Flags: onlyifdoesntexist
Source: "defaults\data\notas.json"; DestDir: "{app}\data"; Flags: onlyifdoesntexist
Source: "defaults\data\skills\*.md"; DestDir: "{app}\data\skills"; Flags: onlyifdoesntexist

[Icons]
Name: "{group}\Jarvis"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\assets\jarvis.ico"
Name: "{group}\Carpeta de datos de Jarvis"; Filename: "{app}\data"
Name: "{group}\Desinstalar Jarvis"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Jarvis"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\assets\jarvis.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Iniciar Jarvis"; Flags: postinstall nowait skipifsilent

; The installer deploys clean default templates with onlyifdoesntexist so fresh
; installs work out of the box without overwriting existing user data on upgrades.
; Personal API keys, chat history (jarvis_history.db) and voice recordings are never packaged.
