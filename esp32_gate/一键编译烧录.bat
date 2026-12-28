@echo off
chcp 936 >nul
setlocal
title ESP32 Gate - Compile and Upload

set "ARDUINO_CLI=D:\software_\Arduino IDE\resources\app\lib\backend\resources\arduino-cli.exe"
set "SKETCH_DIR=%~dp0firmware\esp32_gate"
set "FQBN=esp32:esp32:esp32"

if not exist "%ARDUINO_CLI%" (
    echo [ERROR] Cannot find arduino-cli: "%ARDUINO_CLI%"
    pause
    exit /b 1
)

echo [1/3] Compiling firmware...
"%ARDUINO_CLI%" compile --fqbn %FQBN% "%SKETCH_DIR%"
if errorlevel 1 (
    echo [ERROR] Compile failed!
    pause
    exit /b 1
)

set "PORT=%~1"
if "%PORT%"=="" (
    echo [2/3] Detecting CH340 USB serial ports...
    for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "$p = Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -match '\(COM\d+\)' -and $_.Name -notmatch 'А¶СА|Bluetooth' } | ForEach-Object { if ($_.Name -match '\(COM(\d+)\)') { $Matches[0].Trim('(',')') } }; $p" 2^>nul`) do (
        if "%PORT%"=="" set "PORT=%%P"
    )
)

if "%PORT%"=="" (
    echo [WARN] No CH340 port auto-detected.
    echo Please check Device Manager for the USB-SERIAL CH340 port.
    set /p PORT="Enter COM port manually (e.g. COM5), or press Enter to cancel: "
)
if "%PORT%"=="" (
    echo Cancelled.
    pause
    exit /b 1
)

echo [3/3] Uploading to %PORT% ...
"%ARDUINO_CLI%" upload --fqbn %FQBN% --port %PORT% "%SKETCH_DIR%"
if errorlevel 1 (
    echo.
    echo [TIP] Upload failed. Hold down the BOOT button on your ESP32 board,
    echo       then run this script again, and release BOOT after Writing starts.
    pause
    exit /b 1
)

echo.
echo [OK] Upload succeeded! OLED should now show "PARKING GATE / READY".
pause
