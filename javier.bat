@echo off
setlocal
chcp 65001 >nul

set "BASE_DIR=%~dp0"
set "PYTHON_EXE=%BASE_DIR%venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

if not "%~1"=="" (
    "%PYTHON_EXE%" "%BASE_DIR%service.py" %*
    exit /b %ERRORLEVEL%
)

:MENU
cls
"%PYTHON_EXE%" "%BASE_DIR%service.py" status
echo.
echo  Opciones de control:
echo    [1] Iniciar en segundo plano
echo    [2] Reiniciar servidor
echo    [3] Detener servidor
echo    [4] Ver ultimos logs (logs\javier.log)
echo    [5] Abrir panel web en el navegador
echo    [6] Activar inicio automatico con Windows
echo    [7] Desactivar inicio automatico con Windows
echo    [0] Salir
echo.
set /p "OPCION=Selecciona una opcion [0-7]: "

if "%OPCION%"=="1" (
    echo.
    "%PYTHON_EXE%" "%BASE_DIR%service.py" start
    pause
    goto MENU
)
if "%OPCION%"=="2" (
    echo.
    "%PYTHON_EXE%" "%BASE_DIR%service.py" restart
    pause
    goto MENU
)
if "%OPCION%"=="3" (
    echo.
    "%PYTHON_EXE%" "%BASE_DIR%service.py" stop
    pause
    goto MENU
)
if "%OPCION%"=="4" (
    echo.
    "%PYTHON_EXE%" "%BASE_DIR%service.py" logs
    echo.
    pause
    goto MENU
)
if "%OPCION%"=="5" (
    "%PYTHON_EXE%" "%BASE_DIR%service.py" open
    goto MENU
)
if "%OPCION%"=="6" (
    echo.
    "%PYTHON_EXE%" "%BASE_DIR%service.py" install-startup
    pause
    goto MENU
)
if "%OPCION%"=="7" (
    echo.
    "%PYTHON_EXE%" "%BASE_DIR%service.py" uninstall-startup
    pause
    goto MENU
)
if "%OPCION%"=="0" exit /b 0
goto MENU
