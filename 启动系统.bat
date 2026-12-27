@echo off
chcp 936 >nul
cd /d "%~dp0"
title 车牌识别管理系统启动器

REM 按当前 Git 分支自动选择匹配的虚拟环境（不自动切换分支，保护用户未提交修改）
set "BRANCH="
for /f "delims=" %%i in ('git rev-parse --abbrev-ref HEAD 2^>nul') do set "BRANCH=%%i"

if /i "%BRANCH%"=="master" (
    REM master 为 PyQt5 稳定分支，优先使用 venv 环境
    if exist "venv\Scripts\pythonw.exe" (
        start "" "venv\Scripts\pythonw.exe" "login_main.py"
        exit /b 0
    )
    if exist "venv\Scripts\python.exe" (
        start "" "venv\Scripts\python.exe" "login_main.py"
        exit /b 0
    )
)

REM feature/qt6 等 Qt6 分支（或非 git 解压包）：优先使用 venv_qt6（PyQt6 + QFluentWidgets）
if exist "venv_qt6\Scripts\pythonw.exe" (
    start "" "venv_qt6\Scripts\pythonw.exe" "login_main.py"
    exit /b 0
)
if exist "venv_qt6\Scripts\python.exe" (
    start "" "venv_qt6\Scripts\python.exe" "login_main.py"
    exit /b 0
)
if exist "venv\Scripts\pythonw.exe" (
    start "" "venv\Scripts\pythonw.exe" "login_main.py"
    exit /b 0
)

REM 最终回退：系统 PATH 中的 pythonw
start "" pythonw "login_main.py"
