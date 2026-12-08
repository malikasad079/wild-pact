@echo off
rem Wild Pact long video: pull latest, write + render on this PC, upload scheduled for Sun/Tue 15:00 UTC,
rem then delete the local video. Log: logs\long.log
cd /d "%~dp0.."
if not exist logs mkdir logs
echo ===== %date% %time% ===== >> logs\long.log
git pull -q >> logs\long.log 2>&1
for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"
py -3 -m src.pipeline --long >> logs\long.log 2>&1
git add data >> logs\long.log 2>&1
git commit -qm "data: long video %date%" >> logs\long.log 2>&1
git push -q >> logs\long.log 2>&1
