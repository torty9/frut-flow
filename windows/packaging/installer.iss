; Inno Setup script for früt Flow for Windows.
; Built by packaging/build.py:  ISCC /DAppVersion=x.y.z /DSourceDir=<dist\frutflow> /DOutputDir=<dist>
;
; Per-user install (no administrator prompt): the app lands in
; %LOCALAPPDATA%\Programs\frutflow. Dictation data (~\.flowdictate) and the
; downloaded models (%LOCALAPPDATA%\frutflow\models) live outside the app
; folder, so updating keeps them; uninstalling asks before deleting them.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\frutflow"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{6E2B6C1F-6A9C-4B0E-9F1D-7F2A3C5B8E41}
AppName=früt Flow
AppVersion={#AppVersion}
AppVerName=früt Flow {#AppVersion}
AppPublisher=früt
AppPublisherURL=https://github.com/torty9/frut-flow
AppSupportURL=https://github.com/torty9/frut-flow/issues
DefaultDirName={autopf}\frutflow
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputDir}
OutputBaseFilename=frutflow-setup-{#AppVersion}
SetupIconFile=..\data\frutflow.ico
UninstallDisplayIcon={app}\frutflow.exe
UninstallDisplayName=früt Flow
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "autostart"; Description: "Start früt Flow when I sign in to Windows"
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\früt Flow"; Filename: "{app}\frutflow.exe"; Comment: "Local, private voice dictation"
Name: "{autodesktop}\früt Flow"; Filename: "{app}\frutflow.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "früt Flow"; ValueData: """{app}\frutflow.exe"" --autostart"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\frutflow.exe"; Description: "Start früt Flow now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM frutflow.exe"; Flags: runhidden; RunOnceId: "StopApp"

[Code]
procedure StopRunningApp();
var
  Code: Integer;
begin
  { Not /T: the browser with the download page can be the app's child, and this
    installer the browser's. llama-server ends with the app by itself. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM frutflow.exe', '', SW_HIDE,
       ewWaitUntilTerminated, Code);
  Sleep(500);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopRunningApp();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Models, Data: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Models := ExpandConstant('{localappdata}\frutflow');
    Data := ExpandConstant('{%USERPROFILE}\.flowdictate');
    { SuppressibleMsgBox, not MsgBox: /SUPPRESSMSGBOXES only silences the
      former, and a plain MsgBox left a silent uninstall waiting forever on a
      question nobody can see. Silent answer: No, keep the files. }
    if DirExists(Models) then
      if SuppressibleMsgBox('Also delete the downloaded speech and cleanup models (about 1.8 GB)?',
                mbConfirmation, MB_YESNO, IDNO) = IDYES then
        DelTree(Models, True, True, True);
    if DirExists(Data) then
      if SuppressibleMsgBox('Also delete your früt Flow settings, history and learned words?' + #13#10 +
                '(Keep them if you plan to install früt Flow again.)',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
        DelTree(Data, True, True, True);
  end;
end;
