"""启动时在当前虚拟环境中检查分离组件，安装后用新进程复测 DLL。"""
import os
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path


def cuda_index():
    if os.environ.get("CUDA_VISIBLE_DEVICES") in ("", "-1"):
        return None
    try:
        smi = subprocess.check_output(["nvidia-smi"], timeout=10, text=True, errors="replace")
        caps = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"],
            timeout=10, text=True, errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"CUDA (?:UMD )?Version:\s*(\d+)\.(\d+)", smi)
    if not match:
        return None
    driver = tuple(map(int, match.groups()))
    # CUDA 13 不再支持 Turing 之前的显卡。
    cap = re.search(r"\d+\.\d+", caps)
    for version in [(13, 2), (13, 0), (12, 8), (12, 6), (12, 4), (12, 1), (11, 8)]:
        if version[0] >= 13 and (not cap or float(cap.group()) < 7.5):
            continue
        if version <= driver:
            return f"cu{version[0]}{version[1]}"
    return None


def installed(package):
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def install(*packages):
    subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                    "--timeout", "90", *packages], check=True)


def probe():
    # 安装前不能让父进程加载 torch 的 DLL，否则 Windows 无法替换它们。
    return subprocess.run([sys.executable, str(Path(__file__).resolve()), "--probe"]).returncode


def check():
    from app import device_info
    info = device_info()
    print("NVIDIA:", info["gpu_name"] or "unavailable", flush=True)
    print("PyTorch CUDA:", info.get("torch_error", "OK"), flush=True)
    if not info["torch_cuda"]:
        return 1
    print("ONNX CUDA:", info.get("onnx_error", "OK"), flush=True)
    return 0 if info["onnx_cuda"] else 2


def setup():
    index = cuda_index()
    if index:
        status = probe()
        if status not in (0, 2):
            print(f"正在安装 GPU 版 PyTorch 和运行库（{index}），首次下载可能需要几 GB…", flush=True)
            try:
                install("--upgrade", "torch", "torchvision", "--index-url",
                        f"https://download.pytorch.org/whl/{index}")
            except subprocess.CalledProcessError:
                print("GPU 组件安装失败，将检查现有环境。请检查网络和驱动，关闭旧服务后重试。")
        if not installed("audio-separator") or not installed("onnxruntime-gpu") or installed("onnxruntime"):
            # 两个包共用同一目录，确认 GPU 包可下载后再清理 CPU 包。
            ort = "onnxruntime-gpu" if index.startswith("cu13") else "onnxruntime-gpu<1.24"
            install("audio-separator[gpu]", ort)
            if installed("onnxruntime"):
                subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "onnxruntime"], check=True)
                install("--force-reinstall", "--no-deps", ort)
            status = -1
        if status != 0:
            status = probe()
            if status == 2:
                print("ONNX CUDA 自检失败，正在补齐 ONNX 运行库…", flush=True)
                try:
                    install("onnxruntime-gpu[cuda,cudnn]==" + installed("onnxruntime-gpu"))
                    status = probe()
                except subprocess.CalledProcessError:
                    print("未能安装 ONNX GPU 运行库，请检查网络和驱动。")
            if status:
                print("MDX 将使用 CPU。" if status == 2 else "GPU 自检未通过，分离将使用 CPU。")
    else:
        print("没有检测到支持的 NVIDIA 环境，检查 CPU 组件。", flush=True)
        if not installed("torch"):
            install("torch", "torchvision", "--index-url", "https://download.pytorch.org/whl/cpu")
        if not installed("audio-separator") or not (installed("onnxruntime") or installed("onnxruntime-gpu")):
            install("audio-separator[cpu]" if not installed("onnxruntime-gpu") else "audio-separator")
    subprocess.run([sys.executable, "-c", "import torch, onnxruntime, audio_separator.separator"], check=True)


if __name__ == "__main__":
    if "--probe" in sys.argv:
        sys.exit(check())
    setup()
