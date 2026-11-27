@echo off
rem Windows: double-click to start Research Tracker.
cd /d "%~dp0"
set PYTHONDONTWRITEBYTECODE=1
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 run.py
) else (
  python run.py
)
if errorlevel 1 (
  echo.
  echo Something went wrong. If Python is missing, install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during installation.
  pause
)
