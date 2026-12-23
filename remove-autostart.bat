@echo off
title Krishna - Stop starting at login
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v Krishna /f
echo Krishna will no longer start by itself at login.
pause
