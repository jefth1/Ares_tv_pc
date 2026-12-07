@echo off
setlocal
set "ARES_MSYS=%SystemDrive%\msys64\ucrt64\bin"
if exist "%ARES_MSYS%\python.exe" (
  set "PATH=%ARES_MSYS%;%PATH%"
  "%ARES_MSYS%\python.exe" "%~dp0reproductor.py"
) else (
  python "%~dp0reproductor.py"
)
if errorlevel 1 pause
