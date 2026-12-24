@echo off
title Krishna - Start at login
set "VBS=%~dp0start-krishna.vbs"
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v Krishna /t REG_SZ /d "wscript.exe \"%VBS%\"" /f
echo.
echo Krishna will open its window and the chat page by itself when you log in to Windows.
echo After that, just say: "Krishna, open WhatsApp" - no need to open anything.
pause
