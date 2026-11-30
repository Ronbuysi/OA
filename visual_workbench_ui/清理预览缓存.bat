@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0"

if not exist "%ROOT%.venv\Scripts\python.exe" (
  echo.
  echo [ERROR] Cannot find .venv\Scripts\python.exe
  echo         Put this file in the project root folder.
  echo.
  pause
  exit /b 1
)

if not exist "%ROOT%tools\clean_preview_cache.py" (
  echo.
  echo [ERROR] Cannot find tools\clean_preview_cache.py
  echo.
  pause
  exit /b 1
)

echo Cleaning preview cache...
echo.
"%ROOT%.venv\Scripts\python.exe" "%ROOT%tools\clean_preview_cache.py" --yes

echo.
pause
