@echo off
rem Wild Pact reviews at 23:00 (Task Scheduler). Everything happens in run_review.py. Log: logs\review.log
rem Keep the next line as ONE line: git may update this file while it runs.
cd /d "%~dp0.." && (if exist .venv\Scripts\python.exe (.venv\Scripts\python.exe scripts\run_review.py) else (py -3 scripts\run_review.py)) & exit /b
