@echo off
title 车牌识别与停车场管理系统
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo [错误] 未找到虚拟环境 venv\Scripts\python.exe
    echo 请先执行：python -m venv venv 然后安装 requirements.txt
    pause
    exit /b 1
)

echo 正在启动车牌识别与停车场管理系统...
"venv\Scripts\python.exe" "main.py"
if errorlevel 1 (
    echo.
    echo 程序异常退出，错误信息见上方提示。
    pause
)