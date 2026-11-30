@echo off
chcp 65001 >nul
title 电商视觉工作台 - 启动检查
cd /d "%~dp0"
echo.
echo ========================================
echo   电商视觉工作台 Windows 构建入口
echo ========================================
echo.
echo 正在检查 Windows 环境：
where powershell
where py
where python
echo.
echo 即将开始构建；窗口会保持打开并显示错误。
echo.
call "%~dp0BUILD_WINDOWS.cmd"
echo.
echo 构建入口已结束。请查看上方输出。
pause
