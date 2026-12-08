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
py -3 -m pip install -q -r requirements.txt
py -3 scripts\pc_setup.py %*
echo.
echo Done. Long videos render here on Saturday and Monday evenings. You can close this window.
pause
