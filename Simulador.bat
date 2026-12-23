@echo off
rem Launcher for Windows. All launch logic lives in src/launch.py.
cd /d "%~dp0"
chcp 65001 >nul
where uv >nul 2>nul
if not errorlevel 1 goto have_uv
if exist "%USERPROFILE%\.local\bin\uv.exe" set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if errorlevel 1 goto no_uv
:have_uv
set "UV_PROJECT_ENVIRONMENT=.venv-simulador"
uv run --frozen simulador %*
if errorlevel 1 goto failed
exit /b 0
:no_uv
echo.
echo Falta una herramienta del programa (uv). Pide ayuda a quien te lo instaló.
echo.
pause
exit /b 1
:failed
echo.
echo El programa no pudo arrancar. Pide ayuda a quien te lo instaló.
echo.
pause
exit /b 1
