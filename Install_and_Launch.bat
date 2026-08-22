@echo off
title Goals - Setup
echo Installing required packages (one time only)...
python -m pip install pystray pillow keyboard --quiet --disable-pip-version-check
echo.
echo Launching Goals...
echo (Look for the icon in your system tray - bottom right near the clock)
echo.
cd /d "%~dp0"
REM Redirect temp dir to D: since C: may be full
if not exist "%~dp0.tmp" mkdir "%~dp0.tmp"
set TEMP=%~dp0.tmp
set TMP=%~dp0.tmp
start "" pythonw todo_widget.pyw
