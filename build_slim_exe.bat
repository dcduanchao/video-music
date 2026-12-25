@echo off
rem Build slim exe (few MB, components download on first run)
cd /d %~dp0
if not exist .venv-build python -m venv .venv-build
set PY=.venv-build\Scripts\python.exe
%PY% -m pip install --upgrade pip pyinstaller
%PY% -m PyInstaller vocal_separator_slim.spec --noconfirm
echo.
echo Done: dist folder contains the exe. First run downloads components (needs internet).
pause
