# 部署到 Hugging Face Spaces

## 步骤

1. 注册/登录 https://huggingface.co
2. 打开 https://huggingface.co/new-space
   - Space name：`video-music`（随意）
   - License：MIT
   - SDK 选 **Docker**，模板选 Blank
   - 硬件选 **CPU basic**（免费，2 核 / 16GB）
   - 可见性：Public（免费版只能公开）或 Private（需付费订阅）
3. 把本项目文件上传到 Space 仓库（网页 Upload files，或 git push）：
   `Dockerfile`、`app.py`、`extractor.py`、`requirements.txt`、`static/index.html`
4. 把 Space 仓库的 `README.md` 改成下面内容（HF 靠它识别配置）：

```markdown
---
title: Video Music
emoji: 🎵
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# 视频提取 · 伴奏分离

输入链接解析下载原视频，再分离伴奏、降低原唱。
```

5. 等构建完成（首次构建装 torch，要十几分钟），
   打开 `https://huggingface.co/spaces/<你的用户名>/video-music` 即可使用。

## 注意

- 免费 CPU 分离一首 2 分钟的歌约 5~10 分钟，比本地慢；
  GPU 硬件要付费（T4 约 $0.40/小时）。
- Space 的文件系统是临时的：重启后下载的原视频和分离结果会清掉，
  模型也要重新下载（约 64MB，自动）。
- 公开 Space 谁都能用、都能看到页面；不想公开就选 Private（付费），
  或在 Space 的 Settings → Variables 里设 `APP_PASSWORD` 加访问密码。
- Vidoglo 页签在 HF 上也能用（服务器出网没问题）。
