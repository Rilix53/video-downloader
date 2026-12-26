@echo off
setlocal
title Video-Downloader
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto :not_ready
".venv\Scripts\python.exe" -c "import uvicorn, fastapi" >nul 2>nul
if errorlevel 1 goto :not_ready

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

:not_ready
echo.
echo  Der Video-Downloader ist noch nicht eingerichtet.
echo  Bitte zuerst "einrichten" doppelklicken.
echo.
pause
exit /b 1
