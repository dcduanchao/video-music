# Hugging Face Spaces (Docker) 部署用；本地 docker build 也能跑
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# CPU 版 torch + 分离组件（HF 免费 Space 是 CPU）
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir "audio-separator[cpu]"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py extractor.py ./
COPY static ./static

# HF Spaces 以 uid 1000 运行，数据/模型写 /tmp
ENV HOST=0.0.0.0 \
    PORT=7860 \
    OPEN_BROWSER=0 \
    APP_HOME=/tmp/vocal-app
RUN mkdir -p /tmp/vocal-app && chmod -R 777 /tmp/vocal-app
USER 1000

EXPOSE 7860
CMD ["python", "app.py"]
