@echo off
setlocal
set "ROOT=%~dp0.."
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  where ISCC.exe >nul 2>nul
  if errorlevel 1 (
    echo No se encontro Inno Setup 6.
    echo Instala Inno Setup 6 y vuelve a ejecutar este archivo.
    exit /b 1
  )
  set "ISCC=ISCC.exe"
)
set "APP_EXE=%ROOT%\dist\Jarvis.exe"
if exist "%ROOT%\build\staged\Jarvis.pending" set "APP_EXE=%ROOT%\build\staged\Jarvis.pending"
if not exist "%APP_EXE%" (
  echo No se encontro "%APP_EXE%".
  echo Ejecuta primero scripts\crear_exe.bat para compilar Jarvis.exe.
  exit /b 1
)
"%ISCC%" /DAppExeSource="%APP_EXE%" "%ROOT%\packaging\Jarvis.iss"
if errorlevel 1 exit /b %errorlevel%
echo Instalador creado en dist\Jarvis-Setup.exe
