@echo off
rem Wild Pact daily Short rendered on this PC (only used in PC mode). Log: logs\short.log
cd /d "%~dp0.."
if not exist logs mkdir logs
echo ===== %date% %time% ===== >> logs\short.log
git pull -q >> logs\short.log 2>&1
for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
py -3 -m src.pipeline --short >> logs\short.log 2>&1
git add data >> logs\short.log 2>&1
git commit -qm "data: short %date%" >> logs\short.log 2>&1
git push -q >> logs\short.log 2>&1
