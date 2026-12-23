@echo off
title Spacebasic Lunch Booking
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
  py spacebasic.py --run
  goto :done
)

where python >nul 2>nul
if %errorlevel%==0 (
  python spacebasic.py --run
  goto :done
)

echo Python was not found. Install Python 3 from https://www.python.org/downloads/windows/
pause
exit /b 1

:done
pause
