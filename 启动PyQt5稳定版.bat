@echo off
cd /d "%~dp0"
git checkout master
if errorlevel 1 (
    echo [提示] 切回 master 分支失败，请先处理本地未提交冲突文件后重试。
    pause
    exit /b 1
)
start "" "%~dp0venv\Scripts\python.exe" "%~dp0login_main.py"