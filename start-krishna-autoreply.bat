@echo off
title Krishna Auto-Reply Bot (WhatsApp + Instagram)
cd /d "%~dp0"

if not exist ".env" (
  echo No .env file found. I will copy .env.example to .env.
  copy ".env.example" ".env" >nul
  echo Open .env in Notepad, fill in the Meta values, save it, then run start-krishna-autoreply.bat again.
  notepad ".env"
  pause
  exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
  py autoreply.py
  goto :done
)

where python >nul 2>nul
if %errorlevel%==0 (
  python autoreply.py
  goto :done
)

echo Python was not found. Install Python 3 from https://www.python.org/downloads/windows/
pause
exit /b 1

:done
pause
