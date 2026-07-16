@echo off
rem Windows launcher - double-click to start the COIScope desktop app.
rem First run: installs the package into a local virtual environment.
cd /d "%~dp0"
if not exist ".venv" (
  echo Setting up COIScope, first run only...
  python -m venv .venv || (echo Python 3 is required - install from python.org and tick "Add to PATH" & pause & exit /b 1)
  .venv\Scripts\pip install --quiet --upgrade pip
  .venv\Scripts\pip install --quiet -e ".[xls,app]"
)
.venv\Scripts\coiscope gui
pause
