@echo off
chcp 65001 >nul
setlocal EnableExtensions

cd /d "%~dp0\.."

echo ============================================================
echo   Asistente de Voz Personal - Instalacion y Ejecucion
echo ============================================================
echo.

set "PYTHON_CMD="
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PYTHON_CMD=python"
) else (
    where py >nul 2>&1
    if %ERRORLEVEL%==0 (
        set "PYTHON_CMD=py -3"
    )
)

if "%PYTHON_CMD%"=="" (
    echo [ERROR] No se encontro Python 3 en el sistema.
    echo Instala Python 3.10 o superior desde https://www.python.org/downloads/
    echo Asegurate de marcar "Add Python to PATH" durante la instalacion.
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [*] Creando entorno virtual en .venv ...
    %PYTHON_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] No se pudo crear el entorno virtual .venv.
        pause
        exit /b 1
    )
) else (
    echo [*] Entorno virtual .venv detectado.
)

echo [*] Actualizando pip e instalando dependencias de voz...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r requirements\requirements.txt
if errorlevel 1 (
    echo.
    echo [AVISO] Algunas dependencias opcionales de voz no pudieron instalarse.
    echo El asistente seguira funcionando por texto y voz offline de Windows.
    echo.
)

echo [*] Iniciando el asistente de escritorio...
".venv\Scripts\python.exe" src\main.py %*
if errorlevel 1 (
    echo.
    echo [ERROR] El asistente se cerro con un codigo de error (%ERRORLEVEL%).
    pause
    exit /b %ERRORLEVEL%
)

endlocal
