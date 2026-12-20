@echo off
rem Wild Pact Studio on this PC: drag a script .txt onto this file (or: make_video.bat my_script.txt [--long] [--upload])
rem The finished video lands in output\shorts\ or output\long\. Format: see studio\inbox\*.txt
cd /d "%~dp0.."
set "PY=py -3"
if exist .venv\Scripts\python.exe set "PY=.venv\Scripts\python.exe"
if not exist .cache\tmp mkdir .cache\tmp
set "TEMP=%CD%\.cache\tmp"
set "TMP=%CD%\.cache\tmp"
if exist .env for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
if "%~1"=="" (
  echo Drag a script file onto make_video.bat
  pause
  exit /b 1
)
%PY% -m src.studio %*
explorer output
pause
