@echo off
title Spacebasic Login (one time)
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  py spacebasic.py --login
  goto :done
)

where python >nul 2>nul
if %errorlevel%==0 (
  python spacebasic.py --login
  goto :done
)

echo Python was not found. Install Python 3 from https://www.python.org/downloads/windows/
pause
exit /b 1

:done
pause
