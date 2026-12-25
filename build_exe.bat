@echo off
chcp 65001 >nul
rem Windows 打包 exe（在 Windows 上运行本脚本）
rem 用法：build_exe.bat          自动检测 GPU
rem       build_exe.bat cpu      强制打 CPU 版（体积小，通用）
rem       build_exe.bat gpu      强制打 GPU 版（体积大，分离快）
cd /d %~dp0

set MODE=%1
if "%MODE%"=="" (
  where nvidia-smi >nul 2>nul
  if errorlevel 1 (set MODE=cpu) else (set MODE=gpu)
)
echo 打包模式：%MODE%

if not exist .venv-build python -m venv .venv-build
set PY=.venv-build\Scripts\python.exe
%PY% -m pip install -q --upgrade pip
%PY% -m pip install -q -r requirements.txt pyinstaller

if "%MODE%"=="gpu" (
  %PY% -m pip install -q "audio-separator[gpu]"
) else (
  %PY% -m pip install -q torch --index-url https://download.pytorch.org/whl/cpu
  %PY% -m pip install -q "audio-separator[cpu]"
)

rem 便携 ffmpeg 一起打进 exe
if not exist tools\ffmpeg\bin\ffmpeg.exe (
  echo 下载便携版 ffmpeg...
  powershell -Command "Invoke-WebRequest -Uri https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip -OutFile ffmpeg.zip; Expand-Archive ffmpeg.zip -DestinationPath tools -Force; Get-ChildItem tools -Directory | Where-Object Name -like 'ffmpeg-*' | Rename-Item -NewName ffmpeg; Remove-Item ffmpeg.zip"
)

%PY% -m PyInstaller vocal_separator.spec --noconfirm
echo.
echo 打包完成：dist\伴奏分离工具.exe（双击运行，自动开浏览器）
pause
