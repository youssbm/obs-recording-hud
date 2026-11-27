@echo off
rem One-click installer for Windows. Double-click this file.
setlocal
cd /d "%~dp0"
echo.
echo  OBS Recording HUD - installer
echo  ------------------------------
echo  Please CLOSE OBS completely first (right-click its tray icon - Exit).
echo.
pause
where python >nul 2>nul
if errorlevel 1 (
    echo Python 3 was not found.
    echo Install it from https://www.python.org/downloads/  and tick "Add python.exe to PATH", then run this again.
    pause
    exit /b 1
)
python install.py --register
echo.
echo  Last step in OBS: Tools ^> WebSocket Server Settings ^> tick "Enable WebSocket server".
echo  Then start OBS - the pill appears at the top of your screen. Press F9 to hide/show it.
echo.
pause
