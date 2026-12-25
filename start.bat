@echo off
chcp 65001 >nul
rem Windows 一键启动：自动检测 GPU，装对应版本，起网页服务
cd /d %~dp0

where python >nul 2>nul
if errorlevel 1 (
  echo 没找到 Python，请先装 Python 3.10+ 并勾选 Add to PATH：https://www.python.org/downloads/
  pause & exit /b 1
)

rem ffmpeg：没有就自动下载便携版到 tools\ffmpeg
where ffmpeg >nul 2>nul
if errorlevel 1 (
  if not exist tools\ffmpeg\bin\ffmpeg.exe (
    echo 下载便携版 ffmpeg...
    powershell -Command "Invoke-WebRequest -Uri https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip -OutFile ffmpeg.zip; Expand-Archive ffmpeg.zip -DestinationPath tools -Force; Get-ChildItem tools -Directory | Where-Object Name -like 'ffmpeg-*' | Rename-Item -NewName ffmpeg; Remove-Item ffmpeg.zip"
  )
  set PATH=%~dp0tools\ffmpeg\bin;%PATH%
)

rem 虚拟环境坏了就重建
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe -m pip --version >nul 2>nul
  if errorlevel 1 (
    echo 虚拟环境损坏，删除重建...
    rmdir /s /q .venv
  )
)
if not exist .venv python -m venv .venv
set PY=.venv\Scripts\python.exe
echo 使用 Python：
%PY% -c "import sys; print(sys.executable)"

call :pip_install --upgrade pip
call :pip_install -r requirements.txt

where nvidia-smi >nul 2>nul
if errorlevel 1 (
  echo 没检测到 NVIDIA GPU，装 CPU 版
  call :pip_install torch --index-url https://download.pytorch.org/whl/cpu
  call :pip_install "audio-separator[cpu]"
) else (
  echo 检测到 NVIDIA GPU，装 GPU 版
  call :pip_install "audio-separator[gpu]"
)

rem 启动前自检，缺啥当场报清楚
%PY% -c "import fastapi, uvicorn, multipart, requests, audio_separator; print('依赖自检通过')"
if errorlevel 1 (
  echo 依赖没装全，请看上面 pip 的报错（多半是网络），换个网络或开代理后重新双击本脚本。
  pause & exit /b 1
)

rem HOST=0.0.0.0 局域网可访问；只想本机用改 127.0.0.1。公网暴露请设 APP_PASSWORD
if "%HOST%"=="" set HOST=0.0.0.0
if "%PORT%"=="" set PORT=8790
echo 启动中，浏览器打开 http://127.0.0.1:%PORT%
%PY% app.py
pause
exit /b 0

:pip_install
%PY% -m pip install %*
if not errorlevel 1 exit /b 0
echo 官方源安装失败，换清华镜像重试：%*
%PY% -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple %*
if not errorlevel 1 exit /b 0
echo 安装失败：%*
echo 请检查网络后重新双击 start.bat（已装好的不会重装）。
pause
exit 1
