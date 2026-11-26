@echo off
setlocal
cd /d "%~dp0.."

echo [1/3] Compilando la interfaz...
pushd frontend
call npm ci
if errorlevel 1 exit /b 1
call npm run build
if errorlevel 1 exit /b 1
popd

echo [2/3] Empaquetando MiniSuper.exe...
".venv\Scripts\python.exe" -m PyInstaller --noconfirm MiniSuper.spec
if errorlevel 1 exit /b 1

echo [3/3] Generando MiniSuper-Instalador.exe...
set "COMPILER=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%COMPILER%" set "COMPILER=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%COMPILER%" set "COMPILER=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%COMPILER%" set "COMPILER=ISCC.exe"
"%COMPILER%" desktop\installer.iss
if errorlevel 1 exit /b 1
echo Instalador: %CD%\dist\instalador\MiniSuper-Instalador.exe
