#!/usr/bin/env python3
"""瘦身版启动器（打成小 exe 用）：本体只有几 MB，首次运行才下载组件。

首次运行自动完成：
  1. 检测 NVIDIA GPU -> 决定装 GPU 版还是 CPU 版
  2. 下载便携 Python（Windows）到 runtime/，pip 安装依赖
     （torch / audio-separator 等大件都在这一步下载，不打进 exe）
  3. 下载便携 ffmpeg 到 tools/
  4. 启动网页服务并打开浏览器
之后每次运行直接启动，不再下载。模型文件也是首次分离时才下载（约64MB）。
加 --reinstall 参数可强制重装组件。
"""
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

PYTHON_VERSION = "3.12.8"
PYTHON_EMBED_URL = (
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/"
    f"python-{PYTHON_VERSION}-embed-amd64.zip"
)
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    RESOURCE_DIR = BASE_DIR

APP_DIR = BASE_DIR / "app"
RUNTIME_DIR = BASE_DIR / "runtime"
IS_WINDOWS = sys.platform.startswith("win")


def log(msg):
    print(f"[伴奏分离] {msg}", flush=True)


def has_gpu() -> bool:
    try:
        r = subprocess.run(["nvidia-smi"], capture_output=True, timeout=10)
        return r.returncode == 0
    except Exception:
        return False


def download(url: str, dest: Path):
    log(f"下载 {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)


def ensure_app_files():
    """把 exe 里带的 app.py / static / requirements.txt 释放到 app/ 目录。"""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    for name in ["app.py", "extractor.py", "requirements.txt"]:
        src = RESOURCE_DIR / name
        if src.exists():
            shutil.copy2(src, APP_DIR / name)
    src_static = RESOURCE_DIR / "static"
    if src_static.exists():
        shutil.copytree(src_static, APP_DIR / "static", dirs_exist_ok=True)


def ensure_python() -> Path:
    """返回可用的 python 解释器路径（Windows 下载便携版，Linux 用 venv）。"""
    if IS_WINDOWS:
        py = RUNTIME_DIR / "python" / "python.exe"
        if py.exists():
            return py
        zip_path = RUNTIME_DIR / "python-embed.zip"
        download(PYTHON_EMBED_URL, zip_path)
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(RUNTIME_DIR / "python")
        zip_path.unlink(missing_ok=True)
        # 便携版默认不启用 site-packages，打开它 pip 才能装包
        for pth in (RUNTIME_DIR / "python").glob("python*._pth"):
            text = pth.read_text(encoding="utf-8")
            pth.write_text(text.replace("#import site", "import site"),
                           encoding="utf-8")
        get_pip = RUNTIME_DIR / "get-pip.py"
        download(GET_PIP_URL, get_pip)
        subprocess.run([str(py), str(get_pip), "--no-warn-script-location"],
                       check=True)
        return py
    else:
        py = RUNTIME_DIR / "venv" / "bin" / "python"
        if not py.exists():
            subprocess.run([sys.executable, "-m", "venv", str(RUNTIME_DIR / "venv")],
                           check=True)
        return py


def ensure_ffmpeg():
    if shutil.which("ffmpeg"):
        return
    dest = BASE_DIR / "tools" / "ffmpeg" / "bin" / (
        "ffmpeg.exe" if IS_WINDOWS else "ffmpeg")
    if dest.exists():
        return
    if not IS_WINDOWS:
        log("缺 ffmpeg，请先安装：sudo apt install ffmpeg")
        return
    zip_path = BASE_DIR / "tools" / "ffmpeg.zip"
    download(FFMPEG_URL, zip_path)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(BASE_DIR / "tools")
    zip_path.unlink(missing_ok=True)
    for d in (BASE_DIR / "tools").glob("ffmpeg-*"):
        d.rename(BASE_DIR / "tools" / "ffmpeg")


def ensure_packages(py: Path, gpu: bool, force: bool):
    marker = RUNTIME_DIR / f".installed-{'gpu' if gpu else 'cpu'}"
    if marker.exists() and not force:
        return
    log(f"首次运行，安装组件（{'GPU' if gpu else 'CPU'} 版，要下载几百MB到几GB，请耐心等）…")
    pip = [str(py), "-m", "pip", "install", "--no-warn-script-location"]
    subprocess.run(pip + ["--upgrade", "pip"], check=True)
    subprocess.run(pip + ["-r", str(APP_DIR / "requirements.txt")], check=True)
    if gpu:
        subprocess.run(pip + ["audio-separator[gpu]"], check=True)
    else:
        subprocess.run(pip + ["torch", "--index-url",
                              "https://download.pytorch.org/whl/cpu"], check=True)
        subprocess.run(pip + ["audio-separator[cpu]"], check=True)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok", encoding="utf-8")
    log("组件安装完成")


def main():
    force = "--reinstall" in sys.argv
    ensure_app_files()
    gpu = has_gpu()
    log(f"设备检测：{'有 NVIDIA GPU，用 GPU 执行' if gpu else '无 NVIDIA GPU，用 CPU 执行'}")
    py = ensure_python()
    ensure_ffmpeg()
    ensure_packages(py, gpu, force)
    env = dict(os.environ)
    ffmpeg_dir = BASE_DIR / "tools" / "ffmpeg" / "bin"
    if ffmpeg_dir.exists():
        env["PATH"] = str(ffmpeg_dir) + os.pathsep + env.get("PATH", "")
    env.setdefault("HOST", "127.0.0.1")
    env["APP_HOME"] = str(BASE_DIR)
    log("启动网页服务…")
    # app 的 data/models 放在 exe 同目录，方便查看和清理
    subprocess.run([str(py), str(APP_DIR / "app.py")], cwd=str(BASE_DIR), env=env)


if __name__ == "__main__":
    main()
