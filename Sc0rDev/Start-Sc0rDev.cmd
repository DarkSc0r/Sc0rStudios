@echo off
setlocal
cd /d "%~dp0"
if exist "..\.venv\Scripts\python.exe" (
  "..\.venv\Scripts\python.exe" -m sc0rdev %*
) else (
  python -m sc0rdev %*
)
