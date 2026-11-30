@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"

call :select_python ".venv\Scripts\python.exe" ".venv\Scripts\pythonw.exe"
if not errorlevel 1 goto launch
call :select_python "py" "pyw" "-3.14"
if not errorlevel 1 goto launch
call :select_python "py" "pyw" "-3"
if not errorlevel 1 goto launch
call :select_python "python" "pythonw"
if not errorlevel 1 goto launch

echo 未找到可运行工作台的 Python 环境。请安装 Python 3.12 或更高版本及项目依赖。
echo 可在本目录运行 python -m pip install .
pause
exit /b 1

:select_python
set "console=%~1"
set "gui=%~2"
set "version_arg=%~3"
if not exist "%gui%" (
    where "%gui%" >nul 2>&1
    if errorlevel 1 exit /b 1
)
"%console%" %version_arg% -c "import sys; from PySide6.QtWidgets import QApplication; sys.exit(sys.version_info[:2] < (3, 12))" >nul 2>&1
exit /b %errorlevel%

:launch
if /i "%~1"=="--self-test" goto self_test
start "" "%gui%" %version_arg% -m visual_workbench
exit /b %errorlevel%

:self_test
"%console%" %version_arg% -m visual_workbench --self-test
exit /b %errorlevel%
