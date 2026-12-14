; Windows installer. Expects the build in packaging\stage:
;   stage\tacira.exe, stage\engine\ (PyInstaller folder), stage\models\parakeet\
; Build: iscc /DAppVersion=0.2.0 packaging\tacira.iss  ->  packaging\out\Tacira-Setup-<version>.exe

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{37B65651-3EC6-4135-8A3C-AD7D7BD7EFCD}
AppName=Tacira
AppVersion={#AppVersion}
AppVerName=Tacira {#AppVersion}
AppPublisher=Tom Stieh
AppPublisherURL=https://github.com/Raindancer118/tacira
DefaultDirName={autopf}\Tacira
DefaultGroupName=Tacira
DisableProgramGroupPage=yes
; installs without admin rights; an admin can still choose "for all users"
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=out
OutputBaseFilename=Tacira-Setup-{#AppVersion}
SetupIconFile=..\client\icons\icon.ico
UninstallDisplayIcon={app}\tacira.exe
LicenseFile=..\LICENSE.md
; the model barely compresses, fast keeps CI builds short
Compression=lzma2/fast
SolidCompression=no
WizardStyle=modern
CloseApplications=force

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Tacira beim Anmelden starten"; GroupDescription: "Start:"; Flags: unchecked

[Files]
Source: "stage\tacira.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "stage\engine\*"; DestDir: "{app}\engine"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "stage\models\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD-PARTY.md"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
; an engine from an older version must not keep stale libraries around
Type: filesandordirs; Name: "{app}\engine"

[Icons]
Name: "{autoprograms}\Tacira"; Filename: "{app}\tacira.exe"
Name: "{autodesktop}\Tacira"; Filename: "{app}\tacira.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Tacira"; ValueData: """{app}\tacira.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\tacira.exe"; Description: "{cm:LaunchProgram,Tacira}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /T /IM tacira.exe"; Flags: runhidden; RunOnceId: "StopTacira"
Filename: "{sys}\taskkill.exe"; Parameters: "/F /T /IM tacira-engine.exe"; Flags: runhidden; RunOnceId: "StopEngine"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { a running engine locks its DLLs; dictations and settings live in %APPDATA% and stay }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM tacira.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM tacira-engine.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
