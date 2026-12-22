@echo off
chcp 65001 >nul
setlocal EnableExtensions

cd /d "%~dp0\.."

if "%~1"=="" goto :launch_gui

rem Si se pasan argumentos (--check, --cli, --cmd, etc.), usar consola visible
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" src\main.py %*
    exit /b %ERRORLEVEL%
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python src\main.py %*
    exit /b %ERRORLEVEL%
)

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 src\main.py %*
    exit /b %ERRORLEVEL%
)

echo [ERROR] No se encontro Python. Ejecuta primero scripts\instalar_y_ejecutar.bat
pause
exit /b 1

:launch_gui
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" src\main.py
    exit /b 0
)

if exist "%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe" src\main.py
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" src\main.py
    exit /b %ERRORLEVEL%
)

where pythonw >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" pythonw src\main.py
    exit /b 0
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python src\main.py
    exit /b %ERRORLEVEL%
)

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 src\main.py
    exit /b %ERRORLEVEL%
)

echo [ERROR] No se encontro Python. Ejecuta primero scripts\instalar_y_ejecutar.bat
pause
exit /b 1
