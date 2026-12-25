# 瘦身版 exe：只打包启动器 + 网页代码，torch/模型/ffmpeg 首次运行时下载
a = Analysis(
    ["bootstrap.py"],
    pathex=[],
    binaries=[],
    datas=[("app.py", "."), ("extractor.py", "."), ("requirements.txt", "."), ("static", "static")],
    hiddenimports=[],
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
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
)
