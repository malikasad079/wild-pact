@echo off
rem Wild Pact long video on this PC (Task Scheduler). Everything happens in run_long.py. Log: logs\long.log
rem Keep the next line as ONE line: git may update this file while it runs.
cd /d "%~dp0.." && (if exist .venv\Scripts\python.exe (.venv\Scripts\python.exe scripts\run_long.py) else (py -3 scripts\run_long.py)) & exit /b
