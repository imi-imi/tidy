@echo off
title Build tidy.exe
cd /d "%~dp0"

echo.
echo  === Building tidy.exe ===
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo  Python was not found.
    echo  Install it from https://www.python.org/downloads/
    echo  and tick "Add python.exe to PATH" during install, then run this again.
    echo.
    pause
    exit /b 1
)

if not exist "tidy.py" (
    echo  tidy.py must be in the same folder as this .bat file.
    echo.
    pause
    exit /b 1
)

echo  [1/3] Installing the exe builder (PyInstaller)...
python -m pip install --upgrade --quiet pyinstaller
if errorlevel 1 (
    echo  Couldn't install PyInstaller. Check your internet connection.
    pause
    exit /b 1
)

echo  [2/3] Building the exe (this takes about a minute)...
python tools\make_version_info.py >nul
python -m PyInstaller --onefile --windowed --clean --noconfirm --name "tidy" --icon "assets\tidy.ico" --version-file version_info.txt tidy.py >build_log.txt 2>&1
if errorlevel 1 (
    echo  Build failed. Send build_log.txt to Claude.
    pause
    exit /b 1
)

echo  [3/3] Cleaning up...
copy /y "dist\tidy.exe" "tidy.exe" >nul
rmdir /s /q build >nul 2>nul
rmdir /s /q dist >nul 2>nul
del /q tidy.spec >nul 2>nul
del /q build_log.txt >nul 2>nul

echo.
echo  Done!  tidy.exe is in this folder:
echo  %~dp0
echo.
explorer /select,"%~dp0tidy.exe"
pause
