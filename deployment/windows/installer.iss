[Setup]
AppId=MessageExtractionPipeline.NativeWindows
AppName=Message Extraction Pipeline
AppVersion={#AppVersion}
DefaultDirName={autopf}\MessageExtractionPipeline Setup
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupMutex=MessageExtractionPipeline.NativeWindows
UninstallDisplayName=Message Extraction Pipeline
OutputBaseFilename=MessageExtractionPipeline-{#AppVersion}-x64
WizardStyle=modern
Compression=lzma2
SolidCompression=yes

[Files]
Source: "{#Stage}\payload.zip"; Flags: dontcopy
Source: "{#Stage}\python-runtime.zip"; Flags: dontcopy
Source: "{#Stage}\payload\deployment\windows\setup.ps1"; Flags: dontcopy
Source: "{#Stage}\payload\deployment\windows\unregister.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\payload\deployment\windows\lifecycle.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\payload\deployment\windows\tasks.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\payload\deployment\windows\status.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\payload\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\caddy\LICENSE"; DestDir: "{app}"; DestName: "Caddy-LICENSE.txt"; Flags: ignoreversion

[Icons]
Name: "{commonprograms}\Message Extraction Pipeline"; Filename: "http://127.0.0.1:8000/"

[UninstallDelete]
Type: files; Name: "{app}\diagnostics\setup.log"
Type: dirifempty; Name: "{app}\diagnostics"

[Code]
var
  ConfigPage: TInputDirWizardPage;
  ProxyPage: TInputOptionWizardPage;
  ExistingConfig: Boolean;

procedure InitializeWizard;
begin
  ExistingConfig := FileExists(ExpandConstant('{commonappdata}\MessageExtractionPipeline\.env')) and
    (FileExists(ExpandConstant('{commonappdata}\MessageExtractionPipeline\data\catalog.xlsx')) or
     FileExists(ExpandConstant('{commonappdata}\MessageExtractionPipeline\data\catalog\current')));
  ConfigPage := CreateInputDirPage(wpWelcome, 'Private configuration', 'Choose the prepared setup folder',
    'This folder contains .env and the selected module catalog. Keep it private.', False, '');
  ConfigPage.Add('Setup folder');
  ConfigPage.Values[0] := ExpandConstant('{param:CONFIGDIR|}');
  ProxyPage := CreateInputOptionPage(ConfigPage.ID, 'Incoming webhooks', 'Choose how requests reach this PC',
    'Enable HTTPS only for a dedicated host with a prepared public DNS name.',
    False, False);
  ProxyPage.Add('Enable Caddy HTTPS for configured WhatsApp webhooks');
  ProxyPage.Values[0] := ExpandConstant('{param:HTTPS|0}') = '1';
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := ExistingConfig and ((PageID = ConfigPage.ID) or (PageID = ProxyPage.ID));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Args, ConfigDir: String;
  ExitCode: Integer;
begin
  Result := '';
  ConfigDir := ConfigPage.Values[0];
  if not ExistingConfig then
  begin
    if (Pos('"', ConfigDir) > 0) or not FileExists(AddBackslash(ConfigDir) + '.env') or
       (not FileExists(AddBackslash(ConfigDir) + 'data\catalog.xlsx') and
        not FileExists(AddBackslash(ConfigDir) + 'data\catalog\current')) then
    begin
      Result := 'Choose the private folder containing .env and the selected module catalog.';
      exit;
    end;
  end;

  ExtractTemporaryFile('payload.zip');
  ExtractTemporaryFile('python-runtime.zip');
  ExtractTemporaryFile('setup.ps1');
  Args := ExpandConstant('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{tmp}\setup.ps1" ' +
    '-Payload "{tmp}\payload.zip" -PythonPackage "{tmp}\python-runtime.zip"');
  if not ExistingConfig then
    Args := Args + ' -ConfigDirectory "' + AddBackslash(ConfigDir) + '."';
  if not ExistingConfig and ProxyPage.Values[0] then
    Args := Args + ' -EnableCaddy';
  WizardForm.StatusLabel.Caption := 'Preparing Python and checking that the application starts...';
  ExitCode := -1;
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), Args, '', SW_HIDE,
    ewWaitUntilTerminated, ExitCode) or (ExitCode <> 0) then
    Result := ExpandConstant('Setup could not start the application. Review {app}\diagnostics\setup.log as administrator, then run Setup again.');
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  ExitCode: Integer;
begin
  if Step = usUninstall then
  begin
    ExitCode := -1;
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      ExpandConstant('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{app}\unregister.ps1" -RemoveProgram'),
      '', SW_HIDE, ewWaitUntilTerminated, ExitCode) or (ExitCode <> 0) then
      RaiseException('The pipeline could not be stopped. Check the scheduled tasks and try again.');
  end;
end;
