@echo off
rem Wild Pact long video: pull latest, write + render on this PC, upload scheduled for Sun/Tue 15:00 UTC,
rem then delete the local video. Log: logs\long.log
cd /d "%~dp0.."
rem use the project's own Python environment in .venv (on D:), not the one on C:
set "PY=py -3"
if exist .venv\Scripts\python.exe set "PY=.venv\Scripts\python.exe"
if not exist logs mkdir logs
rem Keep temp files and caches in this folder, never on C:
if not exist .cache\tmp mkdir .cache\tmp
set "TEMP=%CD%\.cache\tmp"
set "TMP=%CD%\.cache\tmp"
set "PIP_CACHE_DIR=%CD%\.cache\pip"
set "HF_HOME=%CD%\.cache\huggingface"
rem keep the log small: only the last 3000 lines
if exist logs\long.log powershell -NoProfile -Command "$l=Get-Content logs\long.log -Tail 3000; Set-Content logs\long.log $l"
echo ===== %date% %time% ===== >> logs\long.log
git pull -q >> logs\long.log 2>&1
for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
%PY% -m src.pipeline --long >> logs\long.log 2>&1
git add data >> logs\long.log 2>&1
git commit -qm "data: long video %date%" >> logs\long.log 2>&1
git push -q >> logs\long.log 2>&1
