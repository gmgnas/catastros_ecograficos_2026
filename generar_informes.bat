@echo off
chcp 65001 > nul
cd /d "%~dp0"

set PYTHONPATH=.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No se encontro el entorno virtual en .venv\Scripts\python.exe
    pause
    exit /b 1
)

echo Generando informes HTML y PDF...
".venv\Scripts\python.exe" -m src.reporting.generate_reports

if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Ocurrio un problema al generar los informes. Revisa logs\reportes.log
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo [OK] Informes generados correctamente en la carpeta reports\
pause