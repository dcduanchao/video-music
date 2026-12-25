@echo off
chcp 65001 >nul
rem 打包瘦身版 exe（只有几 MB，首次运行自动下载 torch/ffmpeg/模型）
rem 在 Windows 上运行；不需要预装任何分离组件
cd /d %~dp0
if not exist .venv-build python -m venv .venv-build
set PY=.venv-build\Scripts\python.exe
%PY% -m pip install -q --upgrade pip pyinstaller
%PY% -m PyInstaller vocal_separator_slim.spec --noconfirm
echo.
echo 打包完成：dist\伴奏分离工具.exe
echo 把这个 exe 发给别人即可，对方双击后首次运行会自动下载组件（需联网）。
pause
