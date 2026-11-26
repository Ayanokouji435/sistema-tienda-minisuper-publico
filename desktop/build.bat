@echo off
setlocal
cd /d "%~dp0.."

if not exist "frontend\dist\index.html" (
  echo Compilando el frontend...
  pushd frontend
  call npm run build
  popd
)

echo Empaquetando aplicacion de escritorio...

.venv\Scripts\pyinstaller.exe --noconfirm --clean --onedir --noconsole ^
  --name "MiniSuper" ^
  --paths . ^
  --add-data "poe_final_2.2.py;." ^
  --add-data "THIRD_PARTY_NOTICES.md;." ^
  --add-data "icono.svg;." ^
  --add-data "frontend\dist;frontend\dist" ^
  --hidden-import=backend.app ^
  --hidden-import=webview.platforms.winforms ^
  --hidden-import=pyodbc --hidden-import=bcrypt --hidden-import=dotenv ^
  --hidden-import=openpyxl --hidden-import=jwt ^
  --hidden-import=PyQt5.QtCore --hidden-import=PyQt5.QtGui --hidden-import=PyQt5.QtWidgets ^
  --hidden-import=PyQt5.QtPrintSupport --hidden-import=PyQt5.QtSvg ^
  --collect-all webview --collect-all pythonnet --collect-all clr_loader ^
  --collect-all uvicorn ^
  desktop\main.py

if errorlevel 1 (
  echo ERROR: no se pudo empaquetar.
  exit /b 1
)

if not exist "dist\MiniSuper\THIRD_PARTY_NOTICES.md" (
  echo ERROR: falta dist\MiniSuper\THIRD_PARTY_NOTICES.md en el empaquetado.
  exit /b 1
)

echo.
echo LISTO: dist\MiniSuper\MiniSuper.exe
echo Se puede copiar la carpeta dist\MiniSuper completa a otra maquina.
