@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Suorita ensin Install.cmd
  pause
  exit /b 1
)
.venv\Scripts\python.exe contributor.pyw
if errorlevel 1 pause
