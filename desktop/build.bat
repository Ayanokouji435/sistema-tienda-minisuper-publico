@echo off
setlocal
cd /d "%~dp0.."

".venv\Scripts\python.exe" -m scripts.compilar_windows %*
exit /b %errorlevel%
