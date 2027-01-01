#define Version "1.0.6"
#ifndef CarpetaApp
  #define CarpetaApp "..\dist\MiniSuper"
#endif

[Setup]
#ifdef FirmaMiniSuper
SignTool=MiniSuper
SignedUninstaller=yes
#endif
SetupIconFile=tienda.ico
AppMutex=Local\MiniSuper.Instalado
AppId=MiniSuper.Desktop
AppName=Sistema Tienda MiniSuper
AppVersion={#Version}
VersionInfoVersion={#Version}.0
VersionInfoProductVersion={#Version}.0
VersionInfoProductTextVersion={#Version}
DefaultDirName={localappdata}\Programs\Sistema Tienda MiniSuper
DefaultGroupName=Sistema Tienda MiniSuper
DisableProgramGroupPage=yes
DisableDirPage=yes
DisableReadyPage=no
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
Source: "{#CarpetaApp}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\manual\Manual_Usuario_MiniSuper.pdf"; DestDir: "{app}"; Flags: ignoreversion

[InstallDelete]
Type: files; Name: "{userdesktop}\Mini Super.lnk"
Type: files; Name: "{userprograms}\Mini Super.lnk"
Type: files; Name: "{app}\_internal\icono.svg"
Type: files; Name: "{app}\_internal\frontend\dist\icono.svg"
Type: files; Name: "{app}\_internal\frontend\dist\2.png"
Type: files; Name: "{app}\_internal\frontend\dist\favicon.svg"

[Icons]
Name: "{userdesktop}\Sistema Tienda MiniSuper"; Filename: "{app}\MiniSuper.exe"; WorkingDir: "{app}"; AppUserModelID: "MiniSuper.Desktop"
Name: "{userprograms}\Sistema Tienda MiniSuper"; Filename: "{app}\MiniSuper.exe"; WorkingDir: "{app}"; AppUserModelID: "MiniSuper.Desktop"

[Run]
Filename: "{app}\MiniSuper.exe"; WorkingDir: "{app}"; Description: "Abrir Sistema Tienda MiniSuper"; Flags: nowait postinstall skipifsilent; Check: TiendaLista

[Messages]
ReadyLabel1=Todo listo para preparar tu caja
ReadyLabel2a=Pulsa Instalar para descargar los componentes necesarios y preparar MiniSuper. Mantén la conexión a internet y acepta los permisos de Windows cuando se soliciten.
FinishedLabel=Tu tienda está lista. Pulsa Finalizar para abrir la caja e inicia sesión con tu usuario y contraseña.

[Code]
var
  Verificada, Pendiente: Boolean;

#include "requisitos.iss"

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo,
  MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := 'MiniSuper instalará los componentes que falten de Microsoft y Docker Desktop. ' +
    'Es posible que Windows pida reiniciar la computadora.' + NewLine + NewLine +
    'Si es una tienda nueva, ten a mano su nombre y elige un usuario y una contraseña para el dueño. ' +
    'Los logos y los empleados son opcionales.' + NewLine + NewLine +
    'Si ya usas MiniSuper, se conservarán tus cuentas y datos.' + NewLine + NewLine +
    'Al instalar aceptas las condiciones de los componentes de Microsoft necesarios para la caja.';
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = wpReady) and (ExpandConstant('{param:REANUDAR|0}') = '1');
end;

function TiendaLista: Boolean;
begin
  Result := Verificada;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Codigo: Integer;
  Ejecutado: Boolean;
begin
  if (CurStep <> ssPostInstall) or WizardSilent then Exit;
  repeat
    WizardForm.StatusLabel.Caption := 'Preparando y comprobando tu tienda…';
    WizardForm.FilenameLabel.Caption := 'Si se abre el asistente, completa los datos de tu tienda.';
    Ejecutado := Exec(ExpandConstant('{app}\MiniSuper.exe'), '--configurar',
      ExpandConstant('{app}'), SW_SHOWNORMAL, ewWaitUntilTerminated, Codigo);
    Verificada := Ejecutado and (Codigo = 0);
    Pendiente := Ejecutado and (Codigo = 2);
    if Verificada or Pendiente then Exit;
    Log(Format('Error al comprobar MiniSuper (%d)', [Codigo]));
  until MsgBox('La caja no pudo iniciar. Cierra otras ventanas de MiniSuper y revisa los avisos de Docker Desktop. ' +
    'Pulsa Reintentar para comprobarla otra vez o Cancelar para terminar más tarde.',
    mbError, MB_RETRYCANCEL) <> IDRETRY;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and not Verificada then begin
    WizardForm.FinishedHeadingLabel.Caption := 'Queda un paso pendiente';
    if Pendiente then
      WizardForm.FinishedLabel.Caption := 'Abre Sistema Tienda MiniSuper desde el Escritorio para terminar de registrar tu tienda y tu cuenta.'
    else
      WizardForm.FinishedLabel.Caption := 'Se copiaron los archivos, pero la caja no pasó la comprobación. Abre Sistema Tienda MiniSuper desde el Escritorio para volver a intentarlo.';
  end;
end;
