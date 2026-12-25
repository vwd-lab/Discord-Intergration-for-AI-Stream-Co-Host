@echo off
setlocal
cd /d "%~dp0"
title Discord bridge - install

REM =========================================================================
REM One-time setup: makes a private Python environment (.venv) in this folder
REM and installs this kit's packages into it. The kit's .bat files use .venv
REM automatically. Safe to run again: it only adds or updates packages.
REM
REM Using this kit inside the Radeon AI Stream Co-Host? Then run the
REM Co-Host's install.bat instead: this kit runs inside the bot, so its
REM packages belong in the bot's own Python, and that script offers it.
REM =========================================================================

set "VPY=%~dp0.venv\Scripts\python.exe"
if not exist "%VPY%" (
    echo [install] Creating a Python environment in .venv ...
    python -m venv "%~dp0.venv"
    if errorlevel 1 goto :nopython
)
echo [install] Installing this kit's packages ...
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 goto :failed

echo.
echo [install] Done. Next: double-click setup_discord_gui.bat.
pause
exit /b 0

:nopython
echo.
echo [install] Could not create .venv. If it says 'python' is not recognized,
echo           install Python 3 from python.org and tick "Add python.exe to PATH".
pause
exit /b 1

:failed
echo.
echo [install] Installing the packages failed - see the messages above
echo           (no internet connection, or a package needs a newer Python).
pause
exit /b 1
