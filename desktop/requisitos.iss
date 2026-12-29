{ Componentes de Windows. Las descargas de respaldo usan el catálogo de WinGet. }
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\RunOnce';
  RunName = 'MiniSuperContinuarInstalacion';
  VC = 1;
  ODBC = 2;
  Web = 3;
  Docker = 4;

var
  Descarga: TDownloadWizardPage;

procedure InitializeWizard;
begin
  Descarga := CreateDownloadPage('Preparando tu computadora',
    'Espera mientras se descargan los componentes que faltan.', nil);
  Descarga.ShowBaseNameInsteadOfUrl := True;
end;

function DetectWebView(Root: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root,
    'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}',
    'pv', Version) and (Version <> '') and (Version <> '0.0.0.0');
end;

function Instalado(Componente: Integer): Boolean;
var
  Valor: Cardinal;
  Driver: String;
begin
  Result := False;
  case Componente of
    VC: Result := RegQueryDWordValue(HKLM64,
      'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64', 'Installed', Valor) and (Valor = 1);
    ODBC: Result := RegQueryStringValue(HKLM64, 'SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers',
      'ODBC Driver 18 for SQL Server', Driver) and (Driver <> '');
    Web: Result := DetectWebView(HKLM32) or DetectWebView(HKCU);
    Docker: Result := FileExists(ExpandConstant('{pf64}\Docker\Docker\Docker Desktop.exe')) or
      FileExists(ExpandConstant('{localappdata}\Programs\DockerDesktop\Docker Desktop.exe'));
  end;
end;

procedure Estado(const Texto: String);
begin
  WizardForm.PreparingLabel.Caption := Texto;
  WizardForm.PreparingLabel.Update;
  Log(Texto);
end;

function Reiniciar(var NeedsRestart: Boolean): String;
var
  Comando: String;
begin
  NeedsRestart := True;
  Comando := '"' + ExpandConstant('{srcexe}') + '" /REANUDAR=1';
  if (Length(Comando) <= 260) and RegWriteStringValue(HKCU, RunKey, RunName, Comando) then
    Result := 'Reinicia Windows e inicia sesión con esta misma cuenta. MiniSuper continuará automáticamente. Conserva el instalador en su carpeta.'
  else
    Result := 'Reinicia Windows y vuelve a abrir el instalador de MiniSuper para continuar.';
end;

function PrepararWindows(var NeedsRestart: Boolean): String;
var
  Wsl, Parametros: String;
  Codigo: Integer;
begin
  Result := '';
  Estado('Comprobando Windows…');
  Wsl := ExpandConstant('{sys}\wsl.exe');
  if not FileExists(Wsl) then begin
    Result := 'Windows necesita una actualización. Instala las actualizaciones de Windows y vuelve a abrir MiniSuper.';
    Exit;
  end;
  if Exec(Wsl, '--status', '', SW_HIDE, ewWaitUntilTerminated, Codigo) and (Codigo = 0) then begin
    if Exec(Wsl, '--version', '', SW_HIDE, ewWaitUntilTerminated, Codigo) and (Codigo = 0) then Exit;
    Parametros := '--update';
  end else
    Parametros := '--install --no-distribution';

  if ExpandConstant('{param:REANUDAR|0}') = '1' then begin
    Result := 'Windows no terminó de habilitar la virtualización. Comprueba que el equipo la admita y esté activada antes de volver a instalar.';
    Exit;
  end;
  Estado('Preparando Windows. Autoriza el cambio si Windows te lo solicita…');
  if not ShellExec('runas', Wsl, Parametros, '', SW_HIDE, ewWaitUntilTerminated, Codigo)
    or ((Codigo <> 0) and (Codigo <> 3010)) then begin
    Log(Format('WSL terminó con código %d', [Codigo]));
    Result := 'No se pudo preparar Windows. Comprueba internet y acepta la solicitud de permiso de Windows al reintentar.';
    Exit;
  end;
  if (Codigo = 3010) or (Parametros = '--install --no-distribution') then
    Result := Reiniciar(NeedsRestart);
end;

function Descargar(const Nombre, Archivo, URL, Huella: String): Boolean;
begin
  Descarga.Clear;
  Descarga.Add(URL, Archivo, Huella);
  Descarga.Show;
  try
    try
      Descarga.Download;
      Result := True;
    except
      Log(Nombre + ': ' + GetExceptionMessage);
      Result := False;
    end;
  finally
    Descarga.Hide;
  end;
end;

function Instalar(Componente: Integer; const Id, Nombre, URL, Huella, Parametros: String;
  var NeedsRestart: Boolean): String;
var
  Archivo, Ruta, Argumentos, Winget: String;
  Codigo: Integer;
  Lanzado: Boolean;
begin
  Result := '';
  if Instalado(Componente) then Exit;
  Estado('Preparando ' + Nombre + '…');
  if Componente = ODBC then Archivo := 'msodbcsql.msi'
  else Archivo := Id + '.exe';
  if Descargar(Nombre, Archivo, URL, Huella) then begin
    Estado('Instalando ' + Nombre + '. Autoriza el cambio si Windows te lo solicita…');
    Ruta := ExpandConstant('{tmp}\') + Archivo;
    Argumentos := Parametros;
    if Componente = ODBC then begin
      Argumentos := '/i "' + Ruta + '" ' + Parametros;
      Ruta := ExpandConstant('{sys}\msiexec.exe');
    end;
    if Componente = Web then
      Lanzado := Exec(Ruta, Argumentos, '', SW_HIDE, ewWaitUntilTerminated, Codigo)
    else
      Lanzado := ShellExec('runas', Ruta, Argumentos, '', SW_HIDE, ewWaitUntilTerminated, Codigo);
  end else begin
    if Descarga.AbortedByUser then begin
      Result := 'La descarga se canceló. Puedes volver a intentarlo cuando quieras.';
      Exit;
    end;
    { Si el proveedor retiró el enlace, WinGet valida su propia copia. }
    Estado('Buscando otra descarga de ' + Nombre + ' en Windows…');
    Winget := ExpandConstant('{localappdata}\Microsoft\WindowsApps\winget.exe');
    Argumentos := 'install --exact --source winget --id ' + Id +
      ' --silent --accept-package-agreements --accept-source-agreements --disable-interactivity';
    if Componente = Docker then Argumentos := Argumentos + ' --override "' + Parametros + '"';
    Lanzado := Exec(Winget, Argumentos, '', SW_HIDE, ewWaitUntilTerminated, Codigo);
  end;
  Log(Format('%s terminó con código %d', [Nombre, Codigo]));
  if Lanzado and ((Codigo = 3010) or (Codigo = 1641)) then
    Result := Reiniciar(NeedsRestart)
  else if not Instalado(Componente) then
    Result := 'No se pudo instalar ' + Nombre + '. Comprueba internet y acepta los permisos de Windows al reintentar.';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := PrepararWindows(NeedsRestart);
  if Result <> '' then Exit;
  Result := Instalar(VC, 'Microsoft.VCRedist.2015+.x64', 'Visual C++',
    'https://download.visualstudio.microsoft.com/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9/VC_redist.x64.exe',
    '9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9',
    '/install /quiet /norestart', NeedsRestart);
  if Result <> '' then Exit;
  Result := Instalar(ODBC, 'Microsoft.msodbcsql.18', 'Microsoft ODBC 18',
    'https://download.microsoft.com/download/d624e1c6-293b-4d6f-91b8-6e515a5d6a77/amd64/1033/msodbcsql.msi',
    '21EF69E4B942F18ACED55FA7C3A8D7263004E113A96690BAC7509645E1B1A310',
    '/quiet /norestart IACCEPTMSODBCSQLLICENSETERMS=YES', NeedsRestart);
  if Result <> '' then Exit;
  Result := Instalar(Web, 'Microsoft.EdgeWebView2Runtime', 'Microsoft WebView2',
    'https://msedge.sf.dl.delivery.mp.microsoft.com/filestreamingservice/files/d12b912b-206f-4527-a4ae-0133f69b69e6/MicrosoftEdgeWebView2RuntimeInstallerX64.exe',
    '6CC7C2C8B4B220AAC1D593AA80B1BEC425933CFC5C57F2A0156409FC13580E01',
    '/silent /install', NeedsRestart);
  if Result <> '' then Exit;
  Result := Instalar(Docker, 'Docker.DockerDesktop', 'Docker Desktop',
    'https://desktop.docker.com/win/main/amd64/249122/Docker%20Desktop%20Installer.exe',
    'F4466956220AFA71A3FAABA6EE37B695DBA9EC5E26F8E59081556F107DD9F81A',
    'install --quiet --backend=wsl-2', NeedsRestart);
  if Result = '' then RegDeleteValue(HKCU, RunKey, RunName);
end;
