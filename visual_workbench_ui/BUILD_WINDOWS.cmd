@echo off
chcp 65001 >nul
title Visual Workbench - Windows Build
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\build_windows.ps1"
if errorlevel 1 (
    echo Build failed. See the error above.
    pause
    exit /b 1
)
echo Build and self-test complete. See the output path above.
pause
