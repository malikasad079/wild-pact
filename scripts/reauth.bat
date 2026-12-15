@echo off
rem Run if uploads stop with "invalid_grant" (Google login expired). Pick the WILD PACT channel.
cd /d "%~dp0.."
rem use the project's own Python environment in .venv (on D:), not the one on C:
set "PY=py -3"
if exist .venv\Scripts\python.exe set "PY=.venv\Scripts\python.exe"
del credentials\token.json 2>nul
%PY% scripts\pc_setup.py
pause
