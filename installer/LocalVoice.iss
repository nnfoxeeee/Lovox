#ifndef BuildRoot
#if GetEnv("LOCALVOICE_BUILD_ROOT") != ""
#define BuildRoot GetEnv("LOCALVOICE_BUILD_ROOT")
#else
#define BuildRoot "..\dist"
#endif
#endif
#define AppVersion Trim(FileRead(FileOpen("..\VERSION")))
[Setup]
#ifdef InstallerQA
AppId={{E424937B-B180-412C-9629-23F4007D4A56}
#else
AppId={{B1E08EA9-55C7-41A1-B550-5879DAD179E4}
#endif
AppName=Lovox
AppVersion={#AppVersion}
SetupIconFile=..\assets\lovox.ico
UninstallDisplayIcon={app}\app\Lovox.exe
DefaultDirName={localappdata}\LocalVoice
#ifdef InstallerQA
DefaultGroupName=LocalVoice Installer QA
#else
DefaultGroupName=LocalVoice
#endif
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#BuildRoot}
#ifdef InstallerQA
OutputBaseFilename=LocalVoice-Setup-QA-x64
#else
OutputBaseFilename=LocalVoice-Setup-x64
#endif
Compression=lzma2
SolidCompression=yes
UninstallDisplayName=Lovox
[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
[Messages]
FinishedLabel=Lovox установлен. Приложение работает самостоятельно; расширение можно подключить дополнительно по инструкции.
[Files]
Source: "{#BuildRoot}\portable\app\*"; DestDir: "{app}\app"; Excludes: "native-host.json"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#BuildRoot}\portable\updater\*"; DestDir: "{app}\updater"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#BuildRoot}\portable\licenses\*"; DestDir: "{app}\licenses"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\extension\dist\*"; DestDir: "{app}\extension"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#BuildRoot}\LocalVoice-Extension.zip"; DestDir: "{app}"; Flags: ignoreversion
Source: "guide\*"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"
Source: "..\README_EN.md"; DestDir: "{app}"
Source: "..\DEVELOPMENT_STATUS.md"; DestDir: "{app}"
Source: "..\NEXT_SESSION.md"; DestDir: "{app}"
Source: "..\LICENSE"; DestDir: "{app}"
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"
Source: "..\docs\*"; DestDir: "{app}\docs"; Excludes: "*.json,desktop-*.png"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{group}\Lovox"; Filename: "{app}\app\Lovox.exe"; AppUserModelID: "nnfoxeeee.Lovox"
#ifndef InstallerQA
Name: "{autodesktop}\Lovox"; Filename: "{app}\app\Lovox.exe"; AppUserModelID: "nnfoxeeee.Lovox"
#endif
Name: "{group}\Подключить расширение LocalVoice"; Filename: "{app}\install-extension.html"
[Run]
#ifndef InstallerQA
Filename: "{app}\app\LocalVoice.Register.exe"; Parameters: "--root ""{app}\app"""; Flags: runhidden waituntilterminated
#endif
Filename: "{app}\app\Lovox.exe"; Description: "Запустить Lovox"; Flags: postinstall nowait skipifsilent
Filename: "{app}\install-extension.html"; Flags: shellexec nowait skipifsilent
#ifndef InstallerQA
[UninstallRun]
Filename: "{app}\app\LocalVoice.Register.exe"; Parameters: "--remove --root ""{app}\app"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveLocalVoiceHost"
#endif
[UninstallDelete]
Type: files; Name: "{app}\app\native-host.json"
