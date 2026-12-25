#!/usr/bin/env bash
# Linux 一键启动：自动检测 GPU，装对应版本，起网页服务
set -e
cd "$(dirname "$0")"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "缺 ffmpeg，请先安装：sudo apt install ffmpeg  (或对应发行版包管理器)"
  exit 1
fi

# 虚拟环境坏了就重建
if [ -x .venv/bin/python ] && ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
  echo "虚拟环境损坏，删除重建..."
  rm -rf .venv
fi
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
PY=.venv/bin/python
echo "使用 Python：$($PY -c 'import sys; print(sys.executable)')"

pip_install() {
  if ! $PY -m pip install "$@"; then
    echo "官方源安装失败，换清华镜像重试：$*"
    $PY -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple "$@"
  fi
}

pip_install --upgrade pip
pip_install -r requirements.txt

if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
  echo "检测到 NVIDIA GPU：$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)，装 GPU 版"
  pip_install "audio-separator[gpu]"
else
  echo "没检测到 NVIDIA GPU，装 CPU 版（torch 用 CPU 源，体积小很多）"
  pip_install torch --index-url https://download.pytorch.org/whl/cpu
  pip_install "audio-separator[cpu]"
fi

$PY -c "import fastapi, uvicorn, multipart, requests, audio_separator; print('依赖自检通过')"

# HOST=0.0.0.0 表示局域网/公网可访问；只想本机用改成 127.0.0.1
# 公网暴露时务必设密码：export APP_PASSWORD=你的密码
export HOST="${HOST:-0.0.0.0}"
export PORT="${PORT:-8790}"
echo "启动中，浏览器打开 http://127.0.0.1:${PORT}"
exec $PY app.py
