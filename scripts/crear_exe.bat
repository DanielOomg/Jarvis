@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
if not exist ".venv\Scripts\python.exe" (
  echo No existe .venv. Ejecuta primero scripts\instalar_y_ejecutar.bat
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install pyinstaller
if errorlevel 1 pause & exit /b 1
".venv\Scripts\python.exe" scripts\crear_exe.py %*
pause
