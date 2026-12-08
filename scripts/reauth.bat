@echo off
rem Run if uploads stop with "invalid_grant" (Google login expired). Pick the WILD PACT channel.
cd /d "%~dp0.."
del credentials\token.json 2>nul
py -3 scripts\pc_setup.py
pause
