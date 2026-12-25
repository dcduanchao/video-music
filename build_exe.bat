@echo off
rem Build full exe (all components bundled). Usage: build_exe.bat [cpu|gpu]
cd /d %~dp0
set MODE=%1
if "%MODE%"=="" (
  where nvidia-smi >nul 2>nul
  if errorlevel 1 (set MODE=cpu) else (set MODE=gpu)
)
echo Build mode: %MODE%
if not exist .venv-build python -m venv .venv-build
set PY=.venv-build\Scripts\python.exe
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt pyinstaller
if "%MODE%"=="gpu" (
  %PY% -m pip install "audio-separator[gpu]"
) else (
  %PY% -m pip install torch --index-url https://download.pytorch.org/whl/cpu
  %PY% -m pip install "audio-separator[cpu]"
)
if not exist tools\ffmpeg\bin\ffmpeg.exe (
  echo Downloading portable ffmpeg...
  powershell -Command "Invoke-WebRequest -Uri https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip -OutFile ffmpeg.zip; Expand-Archive ffmpeg.zip -DestinationPath tools -Force; Get-ChildItem tools -Directory | Where-Object Name -like 'ffmpeg-*' | Rename-Item -NewName ffmpeg; Remove-Item ffmpeg.zip"
)
%PY% -m PyInstaller vocal_separator.spec --noconfirm
echo.
echo Done: dist folder contains the exe. Double-click to run.
pause
