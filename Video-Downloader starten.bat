@echo off
setlocal
title Video-Downloader
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto :not_ready
".venv\Scripts\python.exe" -c "import uvicorn, starlette.applications"
if errorlevel 1 goto :blocked

echo.
rem Startet den Server und oeffnet den Standardbrowser, sobald die Seite antwortet.
".venv\Scripts\python.exe" -m app
if errorlevel 1 (
    echo.
    echo  Der Video-Downloader wurde mit einem Fehler beendet.
    pause
    exit /b 1
)
timeout /t 3 >nul 2>nul
exit /b 0

:blocked
echo.
echo  Ein Programmteil fehlt oder Windows kann ihn nicht laden.
echo  Der Grund steht in der letzten Zeile direkt hier oben.
echo  Bitte einmal "einrichten" doppelklicken. Hilft das nicht:
echo  ein Foto von diesem Fenster machen und weitergeben.
echo.
pause
exit /b 1

:not_ready
echo.
echo  Der Video-Downloader ist noch nicht eingerichtet.
echo  Bitte zuerst "einrichten" doppelklicken.
echo.
pause
exit /b 1
