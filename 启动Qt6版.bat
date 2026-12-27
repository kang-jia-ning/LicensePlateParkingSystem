@echo off
cd /d "%~dp0"
for /f "delims=" %%b in ('git rev-parse --abbrev-ref HEAD 2^>nul') do set BR=%%b
if not "%BR%"=="feature/qt6" (
    git checkout feature/qt6
    if errorlevel 1 (
        echo [提示] 自动切换到 feature/qt6 分支失败，请先处理本地未提交冲突文件后重试。
        pause
        exit /b 1
    )
)
start "" "%~dp0venv_qt6\Scripts\python.exe" "%~dp0login_main.py"