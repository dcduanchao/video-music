@echo off
setlocal EnableDelayedExpansion
rem Vocal separator - Windows one-click start (auto CPU/GPU detection)
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install Python 3.10+ with "Add to PATH": https://www.python.org/downloads/
  pause
  exit /b 1
)

if exist "%USERPROFILE%\ffmpeg\bin\ffmpeg.exe" set "PATH=%USERPROFILE%\ffmpeg\bin;!PATH!"
where ffmpeg >nul 2>nul
if errorlevel 1 (
  if not exist tools\ffmpeg\bin\ffmpeg.exe (
    echo Downloading portable ffmpeg...
    powershell -Command "Invoke-WebRequest -Uri https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip -OutFile ffmpeg.zip; Expand-Archive ffmpeg.zip -DestinationPath tools -Force; Get-ChildItem tools -Directory | Where-Object Name -like 'ffmpeg-*' | Rename-Item -NewName ffmpeg; Remove-Item ffmpeg.zip"
  )
  set "PATH=%~dp0tools\ffmpeg\bin;!PATH!"
)

if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe -m pip --version >nul 2>nul
  if errorlevel 1 (
    echo Broken venv, recreating...
    rmdir /s /q .venv
  )
)
if not exist .venv python -m venv .venv
set PY=.venv\Scripts\python.exe
echo Using Python:
%PY% -c "import sys; print(sys.executable)"

call :pip_install -r requirements.txt

%PY% setup_runtime.py
if errorlevel 1 (
  echo Runtime check failed. Close any old server, check errors above and retry.
  pause
  exit /b 1
)
if /i "%~1"=="--check" exit /b 0

if "%HOST%"=="" set HOST=0.0.0.0
if "%PORT%"=="" set PORT=8790
echo Starting, open http://127.0.0.1:%PORT% in your browser
%PY% app.py
pause
exit /b 0

:pip_install
%PY% -m pip install %*
if not errorlevel 1 exit /b 0
echo Official index failed, retrying with Tsinghua mirror: %*
%PY% -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple %*
if not errorlevel 1 exit /b 0
echo Install failed: %*
echo Check your network and run start.bat again.
pause
exit 1
