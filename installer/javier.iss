#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#ifndef MyAppName
  #define MyAppName "J.A.V.I.E.R."
#endif
#ifndef MyAppExeName
  #define MyAppExeName "JAVIER.exe"
#endif
#ifndef MyOutputBase
  #define MyOutputBase "JAVIER-Setup"
#endif
#ifndef MySourceDir
  #define MySourceDir "..\dist\JAVIER"
#endif
#ifndef MyDefaultDir
  #define MyDefaultDir "{autopf}\JAVIER"
#endif
#ifndef MyStartupName
  #define MyStartupName "JAVIER-App"
#endif
#ifndef MyAppGuid
  #define MyAppGuid "8E4C7D29-5B3A-4F1E-9A62-3D8F1C0E7B54"
#endif
#ifndef MyOtherAppGuid
  #define MyOtherAppGuid "A3F19C42-7E8B-4D91-B503-9C4D2E6F1A88"
#endif

#define MyAppPublisher "El-Ronin"
#define MyAppURL "https://github.com/El-Ronin/Javier-Proyect"

[Setup]
AppId={{{#MyAppGuid}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={#MyDefaultDir}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=..\dist\release
OutputBaseFilename={#MyOutputBase}
SetupIconFile=..\assets\javier.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startupicon"; Description: "Iniciar {#MyAppName} automáticamente con Windows"; GroupDescription: "Opciones de inicio:"

[Files]
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\config\settings.example.json"; DestDir: "{userappdata}\JAVIER\config"; DestName: "settings.json"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{userstartup}\{#MyStartupName}"; Filename: "{app}\{#MyAppExeName}"; Parameters: "--background"; WorkingDir: "{app}"; Tasks: startupicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Iniciar {#MyAppName} ahora"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#MyAppExeName}"; Parameters: "--updated --background"; Flags: nowait; Check: WizardSilent

[UninstallRun]
Filename: "taskkill.exe"; Parameters: "/F /IM {#MyAppExeName}"; Flags: runhidden; RunOnceId: "StopJavier"

[Code]
function InitializeSetup(): Boolean;
var
  OtherUninstallKey: String;
  Choice: Integer;
begin
  Result := True;
  if not WizardSilent() then
  begin
    OtherUninstallKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{' + '{#MyOtherAppGuid}' + '}_is1';
    if RegKeyExists(HKEY_CURRENT_USER, OtherUninstallKey) or RegKeyExists(HKEY_LOCAL_MACHINE, OtherUninstallKey) then
    begin
      Choice := MsgBox(
        'Se detectó otra edición de J.A.V.I.E.R. ya instalada en este equipo.' + #13#10 + #13#10 +
        'Ambas ediciones comparten la configuración en %APPDATA%\JAVIER\ y el inicio automático de Windows apuntará a esta nueva instalación.' + #13#10 + #13#10 +
        '¿Deseas continuar con la instalación de {#MyAppName}?',
        mbConfirmation,
        MB_YESNO
      );
      if Choice <> IDYES then
        Result := False;
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  if WizardSilent() then
  begin
    Sleep(2000);
    Exec('taskkill.exe', '/F /IM JAVIER.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Exec('taskkill.exe', '/F /IM JAVIER-AI.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(500);
  end;
  Result := '';
end;
