@echo off
rem ONE-TIME SETUP (about 3 minutes). Double-click this file in D:\Projects\Animal Helping.
rem Needs: Python (py), Git and GitHub CLI (gh) already signed in - the same tools your other channels use.
cd /d "%~dp0"
if not exist wild-pact\.git (
  gh repo clone malikasad079/wild-pact wild-pact || git clone https://github.com/malikasad079/wild-pact wild-pact
) else (
  cd wild-pact & git pull -q & cd ..
)
cd wild-pact
if not exist .cache\tmp mkdir .cache\tmp
set "TEMP=%CD%\.cache\tmp"
set "TMP=%CD%\.cache\tmp"
set "PIP_CACHE_DIR=%CD%\.cache\pip"
set "HF_HOME=%CD%\.cache\huggingface"
rem Python packages go into .venv inside this folder (on D:), not into the Python install on C:
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -q --no-cache-dir -r requirements.txt
.venv\Scripts\python.exe scripts\pc_setup.py %*
echo.
echo Done. Long videos render here on Saturday and Monday evenings. You can close this window.
pause
