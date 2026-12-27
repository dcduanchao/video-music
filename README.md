# 伴奏分离工具（网页版 + exe）

直接上传音频、粘贴视频链接或上传视频文件，自动分离人声与伴奏，原唱音量用滑杆调
（0% 纯伴奏 ~ 100% 原唱），可下载 MP3，视频还可导出混音 MP4。自动检测 NVIDIA GPU：
有 GPU 用 GPU 执行，没有用 CPU，也可在页面上手动选。

## 网页版

Linux：

```bash
chmod +x start.sh
./start.sh
# 浏览器打开 http://127.0.0.1:8790
```

Windows：双击 `start.bat`（需先装 Python 3.10+ 并勾 Add to PATH；
ffmpeg 没有会自动下载便携版）。

启动脚本会检查 NVIDIA 驱动和显卡，实测 PyTorch 和 ONNX 的 CUDA 运算。
如果缺少 GPU 运行库，会在项目的 `.venv` 中安装并复测，首次下载可能需要几 GB。
没有可用 GPU 时使用 CPU，建议选 MDX。模型首次使用时下载到 `models/`。

只检查和补装依赖时，先关闭旧服务，再运行 `start.bat --check` 或 `./start.sh --check`。
启动时看到 `PyTorch CUDA: OK` 和 `ONNX CUDA: OK` 表示两个模型的 GPU 自检均通过。
分离时页面会显示执行设备、已用时间和已完成的分段数。刷新同一标签页可以找回任务。

环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `HOST` | start 脚本里 `0.0.0.0` | `127.0.0.1` 只本机；`0.0.0.0` 局域网/公网可访问 |
| `PORT` | `8790` | 端口 |
| `APP_PASSWORD` | 空 | 设了之后打开页面要输密码，公网部署务必设 |

## exe 版（Windows）

两种打包方式，二选一：

### 瘦身版（推荐）：exe 只有几 MB，首次运行下载组件

```bat
build_slim_exe.bat
```

产物 `dist\伴奏分离工具.exe`。双击运行后自动：
检测 GPU → 下载便携 Python → pip 安装 torch/audio-separator
（GPU 机器装 GPU 版，CPU 机器装 CPU 版）→ 下载 ffmpeg → 打开网页。
之后每次运行直接启动，不再下载。组件装在 exe 同目录的
`runtime/`、`tools/`、`models/` 里，删掉这几个文件夹即卸载干净。
强制重装组件：`伴奏分离工具.exe --reinstall`。

代价：首次运行需要联网，下载几百 MB（CPU 版）到几 GB（GPU 版），
装完占用磁盘约 2-4GB。

### 全量版：所有组件打进 exe，离线可用

```bat
build_exe.bat        :: 自动检测 GPU
build_exe.bat cpu    :: 强制 CPU 版
build_exe.bat gpu    :: 强制 GPU 版
```

产物同样在 `dist\`，体积 1-2GB，但拷到没网的机器也能直接用
（模型仍是首次分离时下载，除非提前把 `models/` 放到 exe 同目录）。

也可以把本项目推到 GitHub，用 Actions 的
`Build Windows exe (slim)` 工作流云端编译瘦身版 exe 下载。

## 使用说明

### 直接处理音频

1. 点击「上传音频」，选择 MP3、WAV、FLAC 或 M4A 等音频文件。也可以在视频入口直接选择音频，页面会自动切换。
2. 调整「原唱音量」。默认保留 25%，设为 0% 可生成纯伴奏。点击「开始分离并降低原唱」，无需解析视频。
3. 完成后可试听混音和纯伴奏，下载混音版、纯伴奏或单独的人声 MP3。要改比例，使用结果区的滑杆，点击「按新比例混音」即可复用已分离的音轨。

### 处理视频

1. 第一步：粘贴链接（抖音分享文案整段粘贴也行）或上传视频文件，
   点「确定 · 解析并下载原视频」；
2. 解析完可以预览、下载原视频，或使用预览下方的「视频截取」；
3. 第二步：拖动滑杆设原唱音量，选执行设备（默认自动）和模型，
   点「开始分离」（用已下载的原视频，不重复下载）；
4. 完成后可试听、下载混音版/纯伴奏/人声 mp3；
5. 想改原唱比例不用重新分离，拖动结果区的滑杆，点「按新比例混音」更新 MP3，或直接点「导出混音视频」下载 MP4。

### 导出完整混音视频

分离完成后，把「调整原唱音量」拖到需要的比例，点击「导出混音视频」。例如选 `25%`，伴奏音量保持不变，分离出的人声按原音量的四分之一混入。选 `0%` 只保留伴奏，选 `100%` 保留分离出的人声原音量。

导出时使用完整原视频的画面，用混音替换原声，不受「视频截取」起止时间影响。常见的 H.264、HEVC 视频直接复制画面，其他不兼容的编码会转为 H.264。导出不会覆盖原视频或已生成的 MP3，可以多次调整比例并下载。

### 慢放和逐帧查看

解析视频后，在播放器下方选择 `0.1×`、`0.25×`、`0.5×`、`0.75×` 或 `1×`，点击播放器的播放按钮即可预览。预览速度也适用于「预览片段」，下载和导出的视频保持原速。

读取视频帧后，可以拖动帧滑杆，或用「上一帧」「下一帧」逐帧查看。键盘上的 `,` 后退一帧，`.` 前进一帧。逐帧操作会自动暂停，旁边显示当前帧序号、总帧数和该帧的起始秒数。长视频读取帧时间可能需要稍等，期间可以先慢放。

### 截取一段视频

在「视频截取」里填写起止秒数，支持小数。比如开始填 `30`、结束填 `40`，即可截取 10 秒。也可以逐帧定位后点击「从当前帧开始」和「到当前帧结束（含）」。结束时间会自动填到下一帧的起点，以保留选中的最后一帧。

点击「预览片段」可从起点播放到终点。确认后点击「截取并下载 MP4」。片段保留原视频的声音，无声视频也可以截取。导出会重新编码画面，精度受原视频帧率限制。截取不需要先分离伴奏，也不会更改原视频或影响后续整段分离。

## 网站视频提取是怎么实现的（extractor.py）

不依赖第三方解析站，自己直连平台。多级降级，任一成功即用：

1. **短链解析**：`v.douyin.com/xxxx` 跟随重定向，从最终地址抠出作品 ID（aweme_id）；
2. **匿名游客凭证**：向 `ttwid.bytedance.com/ttwid/union/register/` 申请 ttwid，
   任何访客都能拿，不需要登录账号；
3. **分享页 SSR 提取**：带 ttwid + 手机 UA 请求
   `iesdouyin.com/share/video/{id}/`，页面 HTML 里嵌了
   `window._ROUTER_DATA` JSON，深度搜索找到 `video.play_addr.url_list`
   就是视频直链（`playwm` 换 `play` 去水印），同时拿到标题/作者/时长/封面；
4. **详情接口兜底**：带 ttwid 调 `douyin.com/aweme/v1/web/aweme/detail/`，
   从 `aweme_detail` 里取同样的字段（多清晰度在 `video.bit_rate` 里挑最高码率）；
5. **yt-dlp 兜底**：覆盖 B站/YouTube 等上千个站点；
6. **通用网页**：`og:video` / `<video src>` 元数据提取；
7. 再不行就上传文件，核心分离功能不受影响。

单独测试提取器：`python extractor.py "https://v.douyin.com/xxxx/"`

实测（2026-12-25）：用上面第 3 步直接提取并下载了测试视频
（720×1556、23.5MB、2分04秒），全程没用第三方解析站。
注意平台风控会变，SSR 偶尔超时已做重试；若某天全线失效，
常见升级路线是给详情接口加 a_bogus 签名，或用无头浏览器拦截页面自己的
`/aweme/v1/` 请求 JSON。

模型：MDX（默认，快）/ RoFormer（质量更好，更慢更吃资源）。

## 需要登录的视频（X敏感内容 / IG私密 / YouTube年龄限制）

匿名提取下不了时，给 yt-dlp 提供登录态，二选一：

1. 浏览器登录对应站点，用 cookies 导出扩展（如 Get cookies.txt LOCALLY）
   导出 `cookies.txt`，放到程序目录（和 `start.bat` 同级）；
2. 或启动前设环境变量 `COOKIES_FROM_BROWSER=chrome`，
   直接读本机 Chrome 的 cookies（Chrome 需先关闭，否则文件被锁）。

cookies 等同登录凭证，不要发给别人、不要提交到 Git 仓库
（`.gitignore` 已忽略 `cookies.txt`）。

## 解析方式页签

第一步有三个页签：

- **自动**（默认）：本地提取优先（抖音/Instagram 自研路线 + yt-dlp），
  获取不到时自动调用 Vidoglo 解析兜底；
- **Vidoglo 页签**：直接调用 vidoglo.com 解析（65 个平台，
  X 敏感内容等登录墙视频也能下，依赖第三方服务可用性）；
- **仅本地**：不调用第三方，只用本地提取和 yt-dlp。

## 分离模型手动下载

首次分离会自动下载模型。网络慢/下不动时，手动下载后放进程序目录的
`models/` 文件夹（和 `start.bat` / `start.sh` 同级，没有就新建），
再点开始分离就不会重复下载。

### MDX（默认，快，64MB）

- 文件名：`UVR-MDX-NET-Voc_FT.onnx`
- 地址：https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR-MDX-NET-Voc_FT.onnx

### RoFormer（质量更好，639MB，需两个文件）

- 文件名：`model_bs_roformer_ep_317_sdr_12.9755.ckpt`
- 地址：https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/model_bs_roformer_ep_317_sdr_12.9755.ckpt
- 配置文件：`model_bs_roformer_ep_317_sdr_12.9755.yaml`
- 地址：https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/model_bs_roformer_ep_317_sdr_12.9755.yaml

放置后目录结构：

```
vocal-separator-app/
├── start.bat
├── app.py
└── models/
    ├── UVR-MDX-NET-Voc_FT.onnx
    ├── model_bs_roformer_ep_317_sdr_12.9755.ckpt
    └── model_bs_roformer_ep_317_sdr_12.9755.yaml
```
