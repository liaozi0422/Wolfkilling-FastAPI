@echo off
rem Single-line wrapper. Real logic lives in start.ps1 to avoid PowerShell 5.x
rem bat-parsing issues (variable expansion, token splitting, ! delayed-expansion).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
pause
