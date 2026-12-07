#define AppVersion "0.2.3"
#define AppName "WeChatTextExport"

[Setup]
AppId={{5B47D90E-929A-4EAB-81E0-E285AC725599}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\WeChatTextExport\versions\{#AppVersion}
UsePreviousAppDir=no
UsePreviousTasks=yes
UninstallFilesDir={localappdata}\WeChatTextExport\uninstall
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=release\v{#AppVersion}
OutputBaseFilename=WeChatTextExport-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
Uninstallable=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no

[Tasks]
Name: "sync"; Description: "启用两台自有电脑之间的可选 TXT 同步（包含 Syncthing）"; Flags: unchecked

[Files]
Source: "stop_task_before_copy.ps1"; Flags: dontcopy noencryption
Source: "sync_task.ps1"; Flags: dontcopy noencryption
Source: "dist\WeChatTextExport\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "install_task.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "sync_task.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall_cleanup.ps1"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "finish_cleanup.ps1"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "build\syncthing\syncthing.exe"; DestDir: "{localappdata}\WeChatTextExport\syncthing\bin"; Tasks: sync; Flags: ignoreversion
Source: "build\syncthing\LICENSE.txt"; DestDir: "{localappdata}\WeChatTextExport\syncthing\bin"; Tasks: sync; Flags: ignoreversion

[Icons]
Name: "{userprograms}\WeChatTextExport\配置同步"; Filename: "{app}\WeChatTextExport.exe"; Parameters: "sync-config"; Tasks: sync

[Run]
Filename: "{app}\WeChatTextExport.exe"; Parameters: "sync-config"; Description: "配置两台电脑的同步"; Flags: postinstall skipifsilent; Check: NeedsSyncSetup

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  CommandLine: String;
begin
  Result := '';
  ExtractTemporaryFile('stop_task_before_copy.ps1');
  ExtractTemporaryFile('sync_task.ps1');
  CommandLine := '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\stop_task_before_copy.ps1') + '" -TargetExe "' + ExpandConstant('{app}\WeChatTextExport.exe') + '"';
  if (not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), CommandLine, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
    Result := 'The existing background task could not be stopped. Close it and try installation again.';
  if Result = '' then
  begin
    CommandLine := '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\sync_task.ps1') + '" -Action Stop';
    if (not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), CommandLine, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      Result := 'The bundled sync task could not be stopped. Close it and try installation again.';
  end;
end;

function NeedsSyncSetup: Boolean;
begin
  Result := WizardIsTaskSelected('sync') and
    (not FileExists(ExpandConstant('{localappdata}\WeChatTextExport\sync.json')));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  CommandLine: String;
begin
  if CurStep = ssPostInstall then
  begin
    CommandLine := '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\install_task.ps1') + '" -Program "' + ExpandConstant('{app}\WeChatTextExport.exe') + '"';
    if (not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), CommandLine, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      RaiseException('Could not start the background task. See install.log in LocalAppData\WeChatTextExport.');
    CommandLine := '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\sync_task.ps1') + '" -Action ';
    if WizardIsTaskSelected('sync') and
      FileExists(ExpandConstant('{localappdata}\WeChatTextExport\sync.json')) then
      CommandLine := CommandLine + 'Install'
    else
      CommandLine := CommandLine + 'Remove';
    if (not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), CommandLine, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      Log('Bundled sync task is pending repair; local export remains installed.');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
  CommandLine: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    CommandLine := '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\uninstall_cleanup.ps1') + '" -Program "' + ExpandConstant('{app}\WeChatTextExport.exe') + '"';
    if (not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), CommandLine, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      RaiseException('Background tasks could not be stopped; uninstall was cancelled.');
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    CommandLine := '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\finish_cleanup.ps1') + '" -LocalRoot "' + ExpandConstant('{localappdata}\WeChatTextExport') + '"';
    Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), CommandLine, '', SW_HIDE, ewNoWait, ResultCode);
  end;
end;
