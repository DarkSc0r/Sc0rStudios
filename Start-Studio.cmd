@echo off
setlocal
cd /d "%~dp0"
set "STUDIO_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%STUDIO_PY%" set "STUDIO_PY=%LOCALAPPDATA%\Programs\Python\Python315\python.exe"
if not exist "%STUDIO_PY%" (
  echo Python was not found. Install Python and run Setup-Studio.ps1 once.
  pause
  exit /b 2
)
"%STUDIO_PY%" -m studio.launch
if errorlevel 1 pause
