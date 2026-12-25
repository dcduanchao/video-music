@echo off
setlocal EnableDelayedExpansion
rem Vocal separator - Windows one-click start (auto CPU/GPU detection)
cd /d "%~dp0"

if exist "%USERPROFILE%\ffmpeg\bin\ffmpeg.exe" set "PATH=%USERPROFILE%\ffmpeg\bin;!PATH!"
where ffmpeg >nul 2>nul
if errorlevel 1 (
  if not exist tools\ffmpeg\bin\ffmpeg.exe (
    echo Downloading portable ffmpeg...
    powershell -Command "Invoke-WebRequest -Uri https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip -OutFile ffmpeg.zip; Expand-Archive ffmpeg.zip -DestinationPath tools -Force; Get-ChildItem tools -Directory | Where-Object Name -like 'ffmpeg-*' | Rename-Item -NewName ffmpeg; Remove-Item ffmpeg.zip"
  )
  set "PATH=%~dp0tools\ffmpeg\bin;!PATH!"
)

set PY=.venv\Scripts\python.exe
rem WindowsApps can provide a python.exe shortcut even when Python is not on PATH.
%PY% -m pip --version >nul 2>nul
if errorlevel 1 (
  echo Creating or repairing the project environment...
  py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
  if not errorlevel 1 (
    py -3 -m venv .venv
  ) else (
    python -m venv .venv
  )
  %PY% -m pip --version >nul 2>nul
  if errorlevel 1 (
    echo Cannot create .venv. Close the old service and check Python 3.10+ and pip.
    if /i not "%~1"=="--check" pause
    exit /b 1
  )
)
echo Using Python:
%PY% -c "import sys; print(sys.executable)"

call :pip_install -r requirements.txt

%PY% setup_runtime.py
if errorlevel 1 (
  echo Runtime check failed. Close any old server, check errors above and retry.
  if /i not "%~1"=="--check" pause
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
