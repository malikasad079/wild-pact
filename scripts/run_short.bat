@echo off
rem Wild Pact daily Shorts on this PC (Task Scheduler). Everything happens in run_short.py. Log: logs\short.log
rem Keep the next line as ONE line: git may update this file while it runs.
cd /d "%~dp0.." && (if exist .venv\Scripts\python.exe (.venv\Scripts\python.exe scripts\run_short.py) else (py -3 scripts\run_short.py)) & exit /b
