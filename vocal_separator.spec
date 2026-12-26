# PyInstaller 打包配置：pyinstaller vocal_separator.spec
import os
from PyInstaller.utils.hooks import collect_all

datas = [("static", "static")]
binaries = []
hiddenimports = []

# 把分离相关大包整体收进来，避免运行时缺模块/数据文件
for pkg in ["audio_separator", "onnxruntime", "librosa", "yt_dlp",
            "soundfile", "resampy", "audioread", "pydub"]:
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as e:
        print(f"collect_all {pkg} skipped: {e}")

# 便携 ffmpeg 打进 exe（build_exe.bat 会先下载到 tools/ffmpeg）
for tool in ("ffmpeg.exe", "ffprobe.exe"):
    exe_path = os.path.join("tools", "ffmpeg", "bin", tool)
    if os.path.exists(exe_path):
        binaries.append((exe_path, "."))

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="伴奏分离工具",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX 压缩大包容易出问题，关掉
    console=True,       # 保留控制台窗口看日志/设备检测结果
    disable_windowed_traceback=False,
)
