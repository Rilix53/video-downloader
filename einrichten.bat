@echo off
setlocal
title Video-Downloader einrichten
cd /d "%~dp0"

echo.
echo  Video-Downloader einrichten
echo  ===========================
echo  Das dauert ein paar Minuten. Bitte dieses Fenster offen lassen.
echo.

if not exist "requirements.txt" goto :not_extracted
if not exist "app\main.py" goto :not_extracted
set "HERE=%~dp0"
if not "%HERE:~100,1%"=="" goto :path_too_long

echo [1/4] Python suchen ...
call :find_python
if defined PY goto :python_ok
call :need_winget || goto :failed
echo       Python fehlt und wird installiert ...
call winget install --id Python.Python.3.12 -e --source winget --scope user --silent --accept-package-agreements --accept-source-agreements
call :find_python
if not defined PY (
    echo.
    echo  Python konnte nicht installiert werden.
    goto :failed
)
:python_ok
echo       OK

echo [2/4] yt-dlp und ffmpeg suchen ...
set "MISSING="
for /f "delims=" %%P in ('call "%PY%" -m app.tools') do set "MISSING=1"
if not defined MISSING goto :update_ytdlp
call :need_winget || goto :failed
rem yt-dlp bringt ffmpeg und Deno als Abhaengigkeit mit, daher vor jedem Paket neu nachsehen.
for %%P in (yt-dlp.yt-dlp yt-dlp.FFmpeg DenoLand.Deno) do call :install_if_missing %%P
set "MISSING="
for /f "delims=" %%P in ('call "%PY%" -m app.tools') do (
    echo       Konnte nicht installiert werden: %%P
    set "MISSING=1"
)
if defined MISSING goto :failed
goto :tools_ok
:update_ytdlp
rem Veraltetes yt-dlp ist der haeufigste Grund, warum Downloads ploetzlich scheitern.
where winget >nul 2>nul && call winget upgrade --id yt-dlp.yt-dlp -e --source winget --silent --accept-package-agreements --accept-source-agreements >nul 2>nul
:tools_ok
echo       OK

echo [3/4] Arbeitsumgebung anlegen ...
".venv\Scripts\python.exe" -c "import pip" >nul 2>nul
if not errorlevel 1 goto :venv_ok
"%PY%" -m venv --clear .venv
if errorlevel 1 goto :failed
:venv_ok
echo       OK

echo [4/4] Programmteile herunterladen ...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -c "import uvicorn, starlette.applications"
if errorlevel 1 goto :blocked
rem Vorhanden heisst nicht startbar: Windows kann yt-dlp oder ffmpeg blockieren.
".venv\Scripts\python.exe" -m app.tools --check
if errorlevel 1 goto :blocked
echo       OK

echo.
echo  Fertig! Ab jetzt nur noch "Video-Downloader starten" doppelklicken.
echo.
pause
exit /b 0


:find_python
rem Prueft jeden Kandidaten durch Ausfuehren: "python" kann auch nur der Platzhalter vom Microsoft Store sein.
set "PY="
for %%V in (3.12 3.13 3.14 3.11 3.10) do if not defined PY (
    for /f "delims=" %%E in ('py -%%V -c "import sys; print(sys.executable)" 2^>nul') do call :try_python "%%E"
)
for /f "delims=" %%E in ('where python 2^>nul') do if not defined PY call :try_python "%%E"
for %%D in (312 313 314 311 310) do (
    if not defined PY call :try_python "%LOCALAPPDATA%\Programs\Python\Python%%D\python.exe"
    if not defined PY call :try_python "%ProgramFiles%\Python%%D\python.exe"
)
exit /b 0

:try_python
if not exist "%~1" exit /b 0
"%~1" -c "import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b 0

:install_if_missing
set "WANTED="
for /f "delims=" %%M in ('call "%PY%" -m app.tools') do if "%%M"=="%~1" set "WANTED=1"
if not defined WANTED exit /b 0
echo       %~1 fehlt und wird installiert ...
call winget install --id %~1 -e --source winget --silent --accept-package-agreements --accept-source-agreements
exit /b 0

:need_winget
where winget >nul 2>nul
if not errorlevel 1 exit /b 0
echo.
echo  Auf diesem PC fehlt der Windows-Paketmanager "winget".
echo  Installiere im Microsoft Store die App "App-Installer" und starte diese Datei dann noch einmal.
exit /b 1

:not_extracted
echo  Die Programmdateien fehlen neben dieser Datei.
echo  Wurde die ZIP-Datei entpackt? Rechtsklick auf die ZIP-Datei, dann "Alle extrahieren".
goto :stop

:path_too_long
echo  Der Ordner liegt zu tief verschachtelt, damit kommt Windows nicht zurecht.
echo  Verschiebe ihn an einen kurzen Ort, zum Beispiel nach C:\Video-Downloader
goto :stop

:blocked
echo.
echo  Alles ist installiert, aber Windows laesst einen Teil nicht starten.
echo  Der Name und der Grund stehen direkt hier oben.
echo  Oft blockiert die intelligente App-Steuerung oder der Virenschutz die Datei.
echo  Bitte ein Foto von diesem Fenster machen und weitergeben.
goto :stop

:failed
echo.
echo  Die Einrichtung ist nicht fertig geworden.
echo  Internetverbindung kontrollieren und diese Datei noch einmal starten.
echo  Klappt es wieder nicht: ein Foto von diesem Fenster machen und weitergeben.
:stop
echo.
pause
exit /b 1
