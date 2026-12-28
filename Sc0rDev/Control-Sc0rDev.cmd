@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "sc0rPython=%~dp0..\.venv\Scripts\python.exe"
set "sc0rRepo=%~dp0..\Sc0rStudios"
if not exist "%sc0rRepo%\.git" set "sc0rRepo=%~dp0.."
if not exist "%sc0rPython%" (
  echo Studio's Python environment is missing.
  popd
  exit /b 1
)
if /I "%~1"=="start" goto start
if /I "%~1"=="autonomous" goto autonomous
if /I "%~1"=="pause" goto pause
if /I "%~1"=="resume" goto resume
if /I "%~1"=="status" goto status
echo Usage: Control-Sc0rDev.cmd start ^| autonomous ^| pause ^| resume ^| status
popd
exit /b 2
:start
if not exist sc0rdev.local.json (
  echo Configure the approved local Docker image in sc0rdev.local.json first.
  popd
  exit /b 1
)
"%sc0rPython%" -m sc0rdev --config sc0rdev.local.json sandbox-check
if errorlevel 1 (
  popd
  exit /b 1
)
"%sc0rPython%" -m sc0rdev --config sc0rdev.local.json queue run --repo "%sc0rRepo%" --limit 1 --watch --standing
popd & exit /b %ERRORLEVEL%
:autonomous
if not exist sc0rdev.local.json (
  echo The private Sc0rDev configuration is required.
  popd
  exit /b 1
)
"%sc0rPython%" -m sc0rdev --config sc0rdev.local.json autonomous start --repo "%sc0rRepo%" --watch
popd & exit /b %ERRORLEVEL%
:pause
"%sc0rPython%" -m sc0rdev queue pause
popd & exit /b %ERRORLEVEL%
:resume
"%sc0rPython%" -m sc0rdev queue resume
popd & exit /b %ERRORLEVEL%
:status
"%sc0rPython%" -m sc0rdev queue status
popd & exit /b %ERRORLEVEL%
