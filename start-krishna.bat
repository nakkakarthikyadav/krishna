@echo off
title Krishna - Voice Assistant
cd /d "%~dp0"

if not exist ".env" (
  echo.
  echo No .env file found. I will copy .env.example to .env.
  copy ".env.example" ".env" >nul
  echo Open .env in Notepad, paste your GEMINI_API_KEY, save it, then run start-krishna.bat again.
  notepad ".env"
  pause
  exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
  py voice.py
  goto :done
)

where python >nul 2>nul
if %errorlevel%==0 (
  python voice.py
  goto :done
)

echo Python was not found. Install Python 3 from https://www.python.org/downloads/windows/
pause
exit /b 1

:done
pause
