#define Version "1.0.2"

[Setup]
AppId=MiniSuper.Desktop
AppName=Mini Super
AppVersion={#Version}
VersionInfoVersion={#Version}.0
VersionInfoProductVersion={#Version}.0
VersionInfoProductTextVersion={#Version}
DefaultDirName={localappdata}\Programs\Mini Super
DefaultGroupName=Mini Super
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
MinVersion=10.0.19045
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\instalador
OutputBaseFilename=MiniSuper-Instalador
UninstallDisplayIcon={app}\MiniSuper.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "..\dist\MiniSuper\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\manual\Manual_Usuario_MiniSuper.pdf"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userdesktop}\Mini Super"; Filename: "{app}\MiniSuper.exe"; WorkingDir: "{app}"; AppUserModelID: "MiniSuper.Desktop"
Name: "{userprograms}\Mini Super"; Filename: "{app}\MiniSuper.exe"; WorkingDir: "{app}"; AppUserModelID: "MiniSuper.Desktop"

[Run]
Filename: "{app}\MiniSuper.exe"; Parameters: "--configurar"; WorkingDir: "{app}"; StatusMsg: "Configura tu tienda y crea la cuenta del dueño en la ventana de Mini Super."; Flags: waituntilterminated skipifsilent; Check: FaltaConfigurar
Filename: "{app}\MiniSuper.exe"; WorkingDir: "{app}"; Description: "Abrir Mini Super"; Flags: nowait postinstall skipifsilent

[Messages]
FinishedLabel=Mini Super ya está instalado. Si dejaste pendiente la configuración, podrás continuar al abrirlo desde el Escritorio o Inicio. El dueño puede cambiar el nombre y los logotipos desde Identidad de la tienda.

[Code]
function FaltaConfigurar: Boolean;
begin
  Result := not FileExists(ExpandConstant('{localappdata}\MiniSuper\Datos\configurado-0005'));
end;

function DetectWebView(Root: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root,
    'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
    'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

function InstallPackage(const Id, Name: String; var NeedsRestart: Boolean): String;
var
  Winget: String;
  Code: Integer;
begin
  Result := '';
  WizardForm.PreparingLabel.Caption := 'Instalando ' + Name + '…';
  WizardForm.PreparingLabel.Update;
  Winget := ExpandConstant('{localappdata}\Microsoft\WindowsApps\winget.exe');
  if not Exec(Winget, 'install --exact --source winget --id ' + Id +
    ' --accept-package-agreements --accept-source-agreements --disable-interactivity',
    '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then
    Result := 'No se encontró WinGet. Actualiza Instalador de aplicaciones desde Microsoft Store y vuelve a ejecutar el instalador.'
  else if Code = 3010 then
  begin
    NeedsRestart := True;
    Result := 'Reinicia Windows para terminar de instalar ' + Name + ' y después ejecuta de nuevo el instalador.';
  end
  else if Code <> 0 then
    Result := 'No se pudo instalar ' + Name + ' (código ' + IntToStr(Code) +
      '). Instálalo desde su sitio oficial y vuelve a ejecutar el instalador.';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Wsl: String;
  Code: Integer;
  Driver: String;
begin
  Result := '';
  if not RegQueryStringValue(HKLM64, 'SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers',
    'ODBC Driver 18 for SQL Server', Driver) then
    Result := InstallPackage('Microsoft.msodbcsql.18', 'Microsoft ODBC Driver 18', NeedsRestart);
  if Result <> '' then Exit;

  if not (DetectWebView(HKLM32) or DetectWebView(HKCU)) then
    Result := InstallPackage('Microsoft.EdgeWebView2Runtime', 'Microsoft Edge WebView2', NeedsRestart);
  if Result <> '' then Exit;

  Wsl := ExpandConstant('{sys}\wsl.exe');
  if not Exec(Wsl, '--status', '', SW_HIDE, ewWaitUntilTerminated, Code) then
  begin
    Result := 'Windows no pudo ejecutar WSL. Comprueba Windows Update y vuelve a intentarlo.';
    Exit;
  end;
  if Code <> 0 then
  begin
    WizardForm.PreparingLabel.Caption := 'Configurando WSL 2…';
    WizardForm.PreparingLabel.Update;
    if not ShellExec('runas', Wsl, '--install --no-distribution', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code)
       or ((Code <> 0) and (Code <> 3010)) then
      Result := 'No se pudo activar WSL 2. Actívalo y vuelve a ejecutar el instalador.'
    else
    begin
      NeedsRestart := True;
      Result := 'Reinicia Windows para terminar de activar WSL 2 y ejecuta de nuevo el instalador.';
    end;
    Exit;
  end;

  if not (FileExists(ExpandConstant('{pf64}\Docker\Docker\Docker Desktop.exe')) or
          FileExists(ExpandConstant('{localappdata}\Programs\DockerDesktop\Docker Desktop.exe'))) then
    Result := InstallPackage('Docker.DockerDesktop', 'Docker Desktop', NeedsRestart);
end;
