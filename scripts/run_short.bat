@echo off
rem Wild Pact daily Short rendered on this PC (only used in PC mode). Log: logs\short.log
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
if exist logs\short.log powershell -NoProfile -Command "$l=Get-Content logs\short.log -Tail 3000; Set-Content logs\short.log $l"
echo ===== %date% %time% ===== >> logs\short.log
git pull -q >> logs\short.log 2>&1
for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
%PY% -m src.pipeline --short >> logs\short.log 2>&1
%PY% -m src.pipeline --funny >> logs\short.log 2>&1
git add data studio >> logs\short.log 2>&1
git commit -qm "data: short %date%" >> logs\short.log 2>&1
git push -q >> logs\short.log 2>&1
