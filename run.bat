@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\ValkClipper\ValkClipper.exe" (
    start "" "%~dp0dist\ValkClipper\ValkClipper.exe"
    exit /b 0
)
echo Запуск ValkClipper из исходников...
.venv\Scripts\pythonw.exe main.py
