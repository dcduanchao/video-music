#!/usr/bin/env python3
"""伴奏分离工具：网页版 + exe 共用后端。

流程：粘贴链接/上传文件 -> 抽音频 -> audio-separator 分离人声/伴奏
     -> 按原唱音量比例混音 -> 下载 MP3 或完整混音视频 MP4。
设备：自动检测 NVIDIA GPU（torch.cuda + onnxruntime CUDA provider），
     有 GPU 用 GPU，没有用 CPU；也可在页面上手动选。
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from pathlib import Path

# ---------- 路径（兼容 PyInstaller 打包后的 exe） ----------
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    RESOURCE_DIR = Path(__file__).resolve().parent
    # 瘦身版启动器会设 APP_HOME，让 data/models 放在 exe 同目录而不是 app/ 里
    BASE_DIR = Path(os.environ.get("APP_HOME", RESOURCE_DIR))

DATA_DIR = BASE_DIR / "data"
JOBS_DIR = DATA_DIR / "jobs"
MODELS_DIR = BASE_DIR / "models"
STATIC_DIR = RESOURCE_DIR / "static"
PORT = int(os.environ.get("PORT", "8790"))
HOST = os.environ.get("HOST", "127.0.0.1")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")

MODELS = {
    "mdx": "UVR-MDX-NET-Voc_FT.onnx",          # 快，儿歌/流行够用
    "roformer": "model_bs_roformer_ep_317_sdr_12.9755.ckpt",  # 质量更好，更慢
}


def ffmpeg_bin() -> str:
    """优先用打包/脚本下载的便携 ffmpeg，其次系统 PATH。"""
    candidates = [
        BASE_DIR / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
        BASE_DIR / "tools" / "ffmpeg" / "bin" / "ffmpeg",
        RESOURCE_DIR / "ffmpeg.exe",
        RESOURCE_DIR / "ffmpeg",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return shutil.which("ffmpeg") or "ffmpeg"


# ---------- 设备检测 ----------
_device_cache = None


def check_onnx_cuda():
    """验证 MDX 能实际执行 CUDA 推理。仅枚举 provider 无法发现缺少的 DLL。"""
    import numpy as np
    import onnxruntime as ort
    from onnx import TensorProto, helper

    if "CUDAExecutionProvider" not in ort.get_available_providers():
        raise RuntimeError("ONNX Runtime 未安装 GPU 版")
    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls()
    def matrix(name):
        return helper.make_tensor_value_info(name, TensorProto.FLOAT, [2, 2])
    graph = helper.make_graph([helper.make_node("MatMul", ["x", "x"], ["y"])],
                              "cuda_test", [matrix("x")], [matrix("y")])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=8)
    options = ort.SessionOptions()
    options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    session = ort.InferenceSession(model.SerializeToString(), sess_options=options,
                                   providers=["CUDAExecutionProvider"])
    if "CUDAExecutionProvider" not in session.get_providers():
        raise RuntimeError("ONNX 无法加载 CUDA 或 cuDNN")
    session.run(None, {"x": np.eye(2, dtype=np.float32)})


def resolve_device(info, device, model):
    if device == "cpu" or not info["torch_cuda"]:
        return "cpu"
    return "gpu" if model == "roformer" or info["onnx_cuda"] else "cpu"


def device_info() -> dict:
    global _device_cache
    if _device_cache is not None:
        return _device_cache
    info = {
        "cpu_cores": os.cpu_count(),
        "ffmpeg": bool(shutil.which(ffmpeg_bin()) or Path(ffmpeg_bin()).exists()),
        "gpu_name": None,
        "torch_cuda": False,
        "onnx_cuda": False,
        "chosen": "cpu",
    }
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10,
        )
        if out.returncode == 0 and out.stdout.strip():
            info["gpu_name"] = out.stdout.strip().splitlines()[0].strip()
    except Exception:
        pass
    try:
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError(f"PyTorch {torch.__version__} 无法使用 CUDA")
        x = torch.eye(2, device="cuda")
        (x @ x).cpu()
        info["torch_cuda"] = True
        if not info["gpu_name"]:
            info["gpu_name"] = torch.cuda.get_device_name(0)
    except Exception as exc:
        info["torch_error"] = str(exc)
    if info["torch_cuda"]:
        try:
            check_onnx_cuda()
            info["onnx_cuda"] = True
        except Exception as exc:
            info["onnx_error"] = str(exc)
    info["chosen"] = resolve_device(info, "auto", "mdx")
    _device_cache = info
    return info


# ---------- 任务状态 ----------
def job_dir(job_id: str) -> Path:
    return JOBS_DIR / job_id


def write_status(jdir: Path, **kw):
    status_file = jdir / "status.json"
    cur = {}
    if status_file.exists():
        try:
            cur = json.loads(status_file.read_text(encoding="utf-8"))
        except Exception:
            cur = {}
    cur.update(kw)
    cur["updated_at"] = time.time()
    tmp = status_file.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    for attempt in range(5):
        try:
            tmp.replace(status_file)
            break
        except PermissionError:  # Windows 上读状态时文件可能短暂占用
            if attempt == 4:
                raise
            time.sleep(0.02)


def read_status(jdir: Path) -> dict:
    f = jdir / "status.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"state": "unknown"}


def job_status(jdir: Path) -> dict:
    st = read_status(jdir)
    if st.get("state") not in ("running", "queued"):
        return st
    st["elapsed"] = max(0, int(time.time() - st.get("started_at", st["updated_at"])))
    if st.get("stage") != "separating":
        return st
    # audio-separator 把 tqdm 进度写到 stderr。只读本轮推理的末尾，避免显示上次的进度。
    try:
        with (jdir / "worker.log").open("rb") as log:
            end = log.seek(0, os.SEEK_END)
            log.seek(max(st.get("log_start", 0), end - 8192))
            chunks = re.findall(rb"\|\s*(\d+)/(\d+)\s*\[", log.read())
        if chunks:
            st["completed"], st["total"] = map(int, chunks[-1])
    except OSError:
        pass
    return st


# ---------- 下载 / 抽音频 / 分离 / 混音 ----------
URL_RE = re.compile(r"https?://[^\s，。；、\"'<>]+")
MEDIA_EXT = (".mp4", ".mp3", ".m4a", ".wav", ".flac", ".mov", ".webm", ".aac", ".ogg")


def fetch_source(jdir: Path, source: dict, extractor_mode: str = "auto") -> Path:
    """返回本地媒体文件路径。extractor_mode: auto=本地优先失败调Vidoglo，
    vidoglo=直接用Vidoglo解析，local=只用本地提取+yt-dlp。"""
    if source["type"] == "upload":
        return jdir / source["filename"]
    text = source.get("url", "")
    m = URL_RE.search(text)
    if not m:
        raise RuntimeError("没在输入里找到链接")
    url = m.group(0)
    write_status(jdir, stage="downloading", message=f"正在下载：{url[:80]}")
    # 直链媒体文件直接下
    if url.lower().split("?")[0].endswith(MEDIA_EXT):
        import requests
        ext = Path(url.lower().split("?")[0]).suffix or ".mp4"
        dest = jdir / f"source{ext}"
        with requests.get(url, stream=True, timeout=60,
                          headers={"User-Agent": "Mozilla/5.0"}) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1024 * 256):
                    f.write(chunk)
        return dest
    import extractor

    def download_info(info: dict) -> Path | None:
        (jdir / "source_info.json").write_text(
            json.dumps(info, ensure_ascii=False), encoding="utf-8")
        media_url = info.get("video_url") or info.get("music_url")
        if not media_url:
            return None
        write_status(jdir, stage="downloading",
                     message=f"已提取直链（{info.get('via','')}）：{str(info.get('title',''))[:40]}，下载中")
        import requests
        dest = jdir / "source.mp4"
        if "twimg.com" in media_url or "x.com" in url or "twitter.com" in url:
            referer, ua = "https://x.com/", extractor.DESKTOP_UA
        elif "instagram" in url or "cdninstagram" in media_url:
            referer, ua = "https://www.instagram.com/", extractor.MOBILE_UA
        else:
            referer, ua = "https://www.douyin.com/", extractor.MOBILE_UA
        with requests.get(media_url, stream=True, timeout=180,
                          headers={"User-Agent": ua,
                                   "Referer": referer}) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1024 * 256):
                    f.write(chunk)
        return dest if dest.stat().st_size > 10000 else None

    def try_vidoglo() -> Path | None:
        write_status(jdir, stage="downloading",
                     message="本地获取不到，调用 Vidoglo 解析中…")
        return download_info(extractor.extract_vidoglo(text))

    if extractor_mode == "vidoglo":
        dest = try_vidoglo()
        if dest:
            return dest
        raise RuntimeError("Vidoglo 解析没拿到可下载的视频")
    # 自研提取器优先：抖音多级降级、Instagram embed、通用网页元数据
    try:
        dest = download_info(extractor.extract(url))
        if dest:
            return dest
    except Exception as e:
        write_status(jdir, stage="downloading",
                     message=f"直连提取没成功（{e}），改用 yt-dlp 兜底")
    # 平台链接（B站/YouTube等）走 yt-dlp
    dest_tpl = str(jdir / "source.%(ext)s")
    # 登录态：X敏感内容/IG私密/YouTube年龄限制等需要 cookies。
    # 把浏览器导出的 cookies.txt 放到程序目录，或设 COOKIES_FILE 环境变量；
    # 也可设 COOKIES_FROM_BROWSER=chrome 直接读浏览器 cookies。
    cookies_args = []
    cookies_file = os.environ.get("COOKIES_FILE") or str(BASE_DIR / "cookies.txt")
    if Path(cookies_file).exists():
        cookies_args = ["--cookies", cookies_file]
    elif os.environ.get("COOKIES_FROM_BROWSER"):
        cookies_args = ["--cookies-from-browser",
                        os.environ["COOKIES_FROM_BROWSER"]]
    # 要原视频（不只是音频）：最佳视频+最佳音频合并成 mp4
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist",
           "-f", "bv*+ba/b", "--merge-output-format", "mp4",
           *cookies_args, "-o", dest_tpl, url]
    if getattr(sys, "frozen", False):
        # exe 里没有 yt_dlp 模块入口时用内置库调用
        try:
            import yt_dlp
            with yt_dlp.YoutubeDL({"format": "bv*+ba/b",
                                   "merge_output_format": "mp4",
                                   "outtmpl": dest_tpl,
                                   "noplaylist": True, "quiet": True}) as ydl:
                ydl.download([url])
        except Exception as e:
            ytdlp_error = str(e)
        else:
            ytdlp_error = None
    else:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        ytdlp_error = None if r.returncode == 0 else (r.stderr or r.stdout)[-500:]
    files = [p for p in jdir.glob("source.*")
             if p.suffix != ".json" and p.stat().st_size > 10000]
    if files and not ytdlp_error:
        return files[0]
    if extractor_mode == "auto":
        try:
            dest = try_vidoglo()
            if dest:
                return dest
        except Exception as e:
            raise RuntimeError(download_fail_hint(
                f"yt-dlp: {ytdlp_error}；Vidoglo: {e}"))
    raise RuntimeError(download_fail_hint(ytdlp_error or "yt-dlp 没有产出文件"))


def download_fail_hint(detail: str) -> str:
    hint = ("链接下载失败。可以先用解析工具下载视频/音频文件，再上传到这里分离："
            "https://wind-video.ccwu.cc/ 或 https://www.vidoglo.com/guide/douyin-video-download")
    if "unavailable" in detail or "login" in detail.lower() or "cookies" in detail.lower():
        hint = ("这个视频匿名下不了（X敏感内容/私密账号/年龄限制等需要登录态）。"
                "在浏览器登录对应站点，用 cookies 导出扩展导出 cookies.txt，"
                "放到程序目录（和 start.bat 同级）后重试；"
                "或先手动下载视频文件，再上传到这里分离。")
    return f"{hint}\n详情：{detail}"


def extract_audio(jdir: Path, media: Path) -> Path:
    write_status(jdir, stage="extracting", message="正在抽取音频")
    dest = jdir / "input.wav"
    r = subprocess.run(
        [ffmpeg_bin(), "-y", "-v", "error", "-i", str(media),
         "-vn", "-ac", "2", "-ar", "44100", str(dest)],
        capture_output=True, text=True, timeout=600,
    )
    if r.returncode != 0 or not dest.exists():
        raise RuntimeError(f"抽音频失败（ffmpeg）：{r.stderr[-500:]}")
    return dest


def separate(jdir: Path, wav: Path, model_key: str) -> tuple[Path, Path]:
    filename = MODELS.get(model_key, MODELS["mdx"])
    write_status(jdir, stage="loading", message="正在加载分离组件")
    from audio_separator.separator import Separator
    stems_dir = jdir / "stems"
    stems_dir.mkdir(exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    sep = Separator(model_file_dir=str(MODELS_DIR), output_dir=str(stems_dir),
                    output_format="WAV")
    message = "正在加载模型" if (MODELS_DIR / filename).exists() else "首次使用，正在下载并加载模型"
    write_status(jdir, stage="loading", message=message)
    sep.load_model(model_filename=filename)
    log = jdir / "worker.log"
    write_status(jdir, stage="separating", message="正在分离人声和伴奏",
                 log_start=log.stat().st_size if log.exists() else 0)
    outputs = sep.separate(str(wav))
    inst = voc = None
    for name in outputs:
        p = stems_dir / Path(name).name
        if "Instrumental" in p.name:
            inst = p
        elif "Vocals" in p.name:
            voc = p
    if not inst or not voc:
        raise RuntimeError(f"分离产出不完整：{outputs}")
    return inst, voc


def mix_filter(vocal_percent: float, *, pad: bool = False) -> str:
    """MP3 和视频共用相同的伴奏、人声增益及限幅设置。"""
    ratio = max(0.0, min(100.0, vocal_percent)) / 100.0
    tail = ",apad" if pad else ""
    return (f"[1:a]volume={ratio}[v];[0:a][v]amix=inputs=2:normalize=0,"
            f"alimiter=limit=0.95{tail}[out]")


def mix(jdir: Path, inst: Path, voc: Path, vocal_percent: float) -> Path:
    """伴奏 + 按比例压低的原唱 -> mp3。vocal_percent: 0=纯伴奏, 100=原唱原音量。"""
    dest = jdir / "mix.mp3"
    r = subprocess.run(
        [ffmpeg_bin(), "-y", "-v", "error", "-i", str(inst), "-i", str(voc),
         "-filter_complex", mix_filter(vocal_percent),
         "-map", "[out]", "-codec:a", "libmp3lame", "-b:a", "192k", str(dest)],
        capture_output=True, text=True, timeout=300,
    )
    if r.returncode != 0:
        raise RuntimeError(f"混音失败：{r.stderr[-500:]}")
    return dest


def to_mp3(src: Path, dest: Path):
    subprocess.run([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src),
                    "-codec:a", "libmp3lame", "-b:a", "192k", str(dest)],
                   check=True, timeout=300)


def ffprobe_bin() -> str:
    ffmpeg = Path(ffmpeg_bin())
    sibling = ffmpeg.with_name("ffprobe" + ffmpeg.suffix)
    return str(sibling) if sibling.is_file() else "ffprobe"


def probe_media(media: Path) -> dict:
    """ffprobe 拿时长/分辨率，失败不阻断。"""
    info = {"source_file": media.name, "source_size": media.stat().st_size}
    try:
        r = subprocess.run(
            [ffprobe_bin(), "-v", "error", "-select_streams", "V:0", "-show_entries",
             "format=duration:stream=codec_type,codec_name,width,height,duration",
             "-of", "json", str(media)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=60)
        data = json.loads(r.stdout or "{}")
        info["duration"] = float((data.get("format") or {}).get("duration") or 0)
        for s in data.get("streams") or []:
            if s.get("codec_type") == "video":
                info["width"], info["height"] = s.get("width"), s.get("height")
                info["video_codec"] = s.get("codec_name")
                if s.get("duration") not in (None, "N/A"):
                    info["duration"] = float(s["duration"]) or info["duration"]
    except Exception:
        pass
    return info


def frame_times(media: Path) -> list[float]:
    """按显示顺序读取真实帧时间，减去容器起始时间以匹配播放器时间轴。"""
    result = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-select_streams", "V:0",
         "-show_entries", "frame=best_effort_timestamp_time:format=start_time",
         "-of", "csv=p=1", str(media)],
        capture_output=True, encoding="utf-8", errors="replace", timeout=600,
    )
    if result.returncode:
        raise RuntimeError("读取视频帧失败，请检查视频文件。")
    origin = 0.0
    times = []
    for line in result.stdout.splitlines():
        # 部分编码还会输出帧的附加信息，只取第一个时间字段。
        kind, _, fields = line.partition(",")
        stamp = fields.partition(",")[0]
        if kind not in ("frame", "format") or stamp in ("", "N/A"):
            continue
        if kind == "format":
            origin = float(stamp)
        else:
            times.append(float(stamp))
    if not times:
        raise ValueError("没有可定位的视频帧。")
    return sorted({max(0.0, round(t - origin, 6)) for t in times})


def separated_tracks(jdir: Path) -> tuple[Path, Path]:
    """使用最后一次分离生成的配对音轨，兼容未记录音轨文件名的旧任务。"""
    status = read_status(jdir)
    if status.get("state") != "done":
        raise ValueError("请先完成人声和伴奏分离。")
    folder = jdir / "stems"
    names = status.get("stem_files")
    if names:
        inst, voc = (folder / Path(name).name for name in names)
        if inst.is_file() and voc.is_file():
            return inst, voc
    else:
        tracks = sorted(folder.glob("*Instrumental*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
        for inst in tracks:
            voc = inst.with_name(inst.name.replace("Instrumental", "Vocals", 1))
            if voc.is_file():
                return inst, voc
    raise ValueError("缺少分离音轨，请重新分离。")


def mix_video(media: Path, inst: Path, voc: Path, vocal_percent: float) -> Path:
    """仅保留原视频画面，将两条无损音轨按指定比例混成一条 AAC 音轨。"""
    if not 0 <= vocal_percent <= 100:
        raise ValueError("原唱音量必须在 0% 到 100% 之间。")
    info = probe_media(media)
    if not info.get("width"):
        raise ValueError("源文件没有视频画面，请选择视频任务。")
    if info.get("video_codec") in {"h264", "hevc", "av1", "vp9", "mpeg4"}:
        video_args = ["-c:v", "copy"]
    else:
        video_args = ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264",
                      "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
    dest = media.parent / f"mix-video-{uuid.uuid4().hex}.mp4"
    try:
        # apad 和 -shortest 配合，以原视频画面结束时间为准，避免音轨稍短时丢失尾帧。
        result = subprocess.run(
            [ffmpeg_bin(), "-nostdin", "-v", "error", "-i", str(inst), "-i", str(voc),
             "-i", str(media), "-filter_complex", mix_filter(vocal_percent, pad=True),
             "-map", "2:V:0", "-map", "[out]", *video_args, "-c:a", "aac", "-b:a", "192k",
             "-shortest", "-movflags", "+faststart", str(dest)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=1800,
        )
        if result.returncode or not dest.is_file() or not dest.stat().st_size:
            raise RuntimeError("混音视频导出失败：" + result.stderr[-400:])
        return dest
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def clip_video(media: Path, start: float, end: float) -> Path:
    """精确定位到指定区间，重新编码以免从上一个关键帧开始。"""
    if not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end:
        raise ValueError("开始时间不能小于 0，结束时间必须晚于开始时间。")
    info = probe_media(media)
    if not info.get("width"):
        raise ValueError("未检测到视频画面，请检查视频文件和 ffprobe。")
    duration = info.get("duration")
    if duration and (start >= duration or end > duration + 0.001):
        raise ValueError(f"截取范围超出视频时长（{duration:.3f} 秒）。")
    dest = media.parent / f"clip-{uuid.uuid4().hex}.mp4"
    try:
        result = subprocess.run(
            [ffmpeg_bin(), "-nostdin", "-v", "error", "-ss", f"{start:.6f}",
             "-i", str(media), "-t", f"{end - start:.6f}",
             "-map", "0:V:0", "-map", "0:a:0?", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest)],
            capture_output=True, encoding="utf-8", errors="replace", timeout=1800,
        )
        if result.returncode:
            raise RuntimeError("视频截取失败：" + result.stderr[-400:])
        if not dest.exists() or not probe_media(dest).get("width"):
            raise ValueError("所选区间没有可导出的画面，请调整起止时间。")
        return dest
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def find_source_file(jdir: Path) -> Path | None:
    for pat in ["source.*", "upload_*"]:
        for p in sorted(jdir.glob(pat)):
            if p.suffix not in (".json",) and p.is_file():
                return p
    return None


def run_worker(jdir: Path):
    """子进程入口：mode=parse 只下载原视频；mode=separate 用已下载的源分离；
    mode=full 一步到位。设备选择通过 CUDA_VISIBLE_DEVICES 控制。"""
    try:
        job = json.loads((jdir / "job.json").read_text(encoding="utf-8"))
        mode = job.get("mode", "full")
        write_status(jdir, state="running", stage="starting", message="开始处理",
                     started_at=time.time(), mode=mode, model=job.get("model", "mdx"),
                     device=job.get("device_resolved"))
        if mode == "separate":
            media = find_source_file(jdir)
            if not media:
                raise RuntimeError("源文件不存在，请先解析下载原视频")
        else:
            media = fetch_source(jdir, job["source"],
                             job.get("extractor_mode", "auto"))
        meta = probe_media(media)
        info_file = jdir / "source_info.json"
        if info_file.exists():
            try:
                saved = json.loads(info_file.read_text(encoding="utf-8"))
                for k in ["title", "author", "cover_url", "via"]:
                    if saved.get(k):
                        meta[k] = saved[k]
                if saved.get("duration") and not meta.get("duration"):
                    meta["duration"] = saved["duration"]
            except Exception:
                pass
        if mode == "parse":
            write_status(jdir, state="parsed", stage="parsed",
                         message="原视频已下载，可以下载原视频或继续分离", **meta)
            return
        wav = extract_audio(jdir, media)
        inst, voc = separate(jdir, wav, job.get("model", "mdx"))
        write_status(jdir, stage="mixing", message="正在混音")
        mix(jdir, inst, voc, job.get("vocal_percent", 25))
        to_mp3(inst, jdir / "instrumental.mp3")
        to_mp3(voc, jdir / "vocals.mp3")
        write_status(jdir, state="done", stage="done", message="完成",
                     stem_files=[inst.name, voc.name],
                     vocal_percent=job.get("vocal_percent", 25), **meta)
    except KeyboardInterrupt:
        write_status(jdir, state="error", stage="error", message="任务已中断，请重新尝试")
    except Exception as e:
        write_status(jdir, state="error", stage="error", message=str(e) or type(e).__name__)


def spawn_worker(jdir: Path, device: str):
    env = dict(os.environ)
    if device == "cpu":
        env["CUDA_VISIBLE_DEVICES"] = "-1"   # 强制 CPU
    else:
        env.pop("CUDA_VISIBLE_DEVICES", None)
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--worker", str(jdir)]
    else:
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", str(jdir)]
    try:
        with (jdir / "worker.log").open("ab") as log:
            process = subprocess.Popen(cmd, env=env, stdout=log, stderr=log)
    except OSError as exc:
        write_status(jdir, state="error", stage="error", message=f"任务启动失败：{exc}")
        raise

    def watch_worker():
        code = process.wait()
        if code and read_status(jdir).get("state") in ("queued", "running"):
            write_status(jdir, state="error", stage="error",
                         message=f"处理进程已退出（{code}），请重试或查看 worker.log")

    threading.Thread(target=watch_worker, daemon=True).start()


# ---------- Web 服务 ----------
def create_app():
    from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
    from fastapi.responses import FileResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles
    from starlette.background import BackgroundTask

    app = FastAPI(title="伴奏分离工具")

    def check_password(pw: str | None):
        if APP_PASSWORD and pw != APP_PASSWORD:
            raise HTTPException(401, "需要访问密码")

    @app.get("/api/device")
    def api_device(x_app_password: str | None = Header(None)):
        check_password(x_app_password)
        return device_info()

    @app.post("/api/jobs")
    async def api_create_job(
        url: str = Form(""),
        vocal_percent: float = Form(25),
        device: str = Form("auto"),
        model: str = Form("mdx"),
        file: UploadFile | None = File(None),
        x_app_password: str | None = Header(None),
    ):
        check_password(x_app_password)
        if not url.strip() and (file is None or not file.filename):
            raise HTTPException(400, "请粘贴链接或上传文件")
        info = device_info()
        resolved = resolve_device(info, device, model)
        job_id = uuid.uuid4().hex[:12]
        jdir = job_dir(job_id)
        jdir.mkdir(parents=True, exist_ok=True)
        if file is not None and file.filename:
            safe = re.sub(r"[^\w.\-]", "_", Path(file.filename).name)
            dest = jdir / f"upload_{safe}"
            with open(dest, "wb") as f:
                shutil.copyfileobj(file.file, f)
            source = {"type": "upload", "filename": dest.name}
        else:
            source = {"type": "url", "url": url.strip()}
        job = {"source": source, "vocal_percent": vocal_percent,
               "device": device, "device_resolved": resolved, "model": model}
        (jdir / "job.json").write_text(json.dumps(job, ensure_ascii=False),
                                       encoding="utf-8")
        write_status(jdir, state="queued", stage="queued", mode="full", started_at=time.time(), message="排队中",
                     device=resolved)
        spawn_worker(jdir, resolved)
        return {"job_id": job_id, "device": resolved}

    @app.post("/api/parse")
    async def api_parse(
        url: str = Form(""),
        extractor_mode: str = Form("auto"),
        file: UploadFile | None = File(None),
        x_app_password: str | None = Header(None),
    ):
        """第一步：解析地址并把原视频下载到服务器，之后可下载原视频/继续分离。"""
        check_password(x_app_password)
        if not url.strip() and (file is None or not file.filename):
            raise HTTPException(400, "请粘贴链接或上传文件")
        job_id = uuid.uuid4().hex[:12]
        jdir = job_dir(job_id)
        jdir.mkdir(parents=True, exist_ok=True)
        if file is not None and file.filename:
            safe = re.sub(r"[^\w.\-]", "_", Path(file.filename).name)
            dest = jdir / f"upload_{safe}"
            with open(dest, "wb") as f:
                shutil.copyfileobj(file.file, f)
            source = {"type": "upload", "filename": dest.name}
        else:
            source = {"type": "url", "url": url.strip()}
        job = {"mode": "parse", "source": source,
               "extractor_mode": extractor_mode}
        (jdir / "job.json").write_text(json.dumps(job, ensure_ascii=False),
                                       encoding="utf-8")
        write_status(jdir, state="queued", stage="queued", mode="parse", started_at=time.time(), message="解析中")
        spawn_worker(jdir, "cpu")
        return {"job_id": job_id}

    def parsed_video(job_id: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{12}", job_id):
            raise HTTPException(404, "任务不存在")
        jdir = job_dir(job_id)
        if not read_status(jdir).get("source_file"):
            raise HTTPException(400, "请先完成视频解析。")
        media = find_source_file(jdir)
        if not media:
            raise HTTPException(404, "原视频不存在，请重新上传或解析。")
        return media

    @app.get("/api/jobs/{job_id}/frames")
    def api_frames(job_id: str, x_app_password: str | None = Header(None)):
        check_password(x_app_password)
        media = parsed_video(job_id)
        try:
            return JSONResponse(frame_times(media))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(504, "读取视频帧超时，仍可按秒截取。") from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(500, "读取视频帧失败，请检查视频和 ffprobe。") from exc

    @app.post("/api/jobs/{job_id}/clip")
    def api_clip(job_id: str, start: float = Form(...), end: float = Form(...),
                 x_app_password: str | None = Header(None)):
        check_password(x_app_password)
        media = parsed_video(job_id)
        try:
            path = clip_video(media, start, end)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(504, "视频截取超时，请缩短截取范围后重试。") from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(500, str(exc)) from exc
        return FileResponse(path, media_type="video/mp4",
                            filename=f"clip-{job_id}-{start:g}-{end:g}s.mp4",
                            background=BackgroundTask(path.unlink, missing_ok=True))

    @app.post("/api/jobs/{job_id}/separate")
    def api_separate(job_id: str, vocal_percent: float = Form(25),
                     device: str = Form("auto"), model: str = Form("mdx"),
                     x_app_password: str | None = Header(None)):
        """第二步：用已下载的原视频继续分离，不重复下载。"""
        check_password(x_app_password)
        jdir = job_dir(job_id)
        if not jdir.exists() or not find_source_file(jdir):
            raise HTTPException(400, "原视频还没下载好，请先解析")
        info = device_info()
        resolved = resolve_device(info, device, model)
        job = {"mode": "separate", "vocal_percent": vocal_percent,
               "device": device, "device_resolved": resolved, "model": model}
        (jdir / "job.json").write_text(json.dumps(job, ensure_ascii=False),
                                       encoding="utf-8")
        write_status(jdir, state="queued", stage="queued", message="排队中",
                     mode="separate", started_at=time.time(), model=model,
                     device=resolved)
        spawn_worker(jdir, resolved)
        return {"job_id": job_id, "device": resolved}

    @app.get("/api/jobs/{job_id}")
    def api_job(job_id: str, x_app_password: str | None = Header(None)):
        check_password(x_app_password)
        jdir = job_dir(job_id)
        if not jdir.exists():
            raise HTTPException(404, "任务不存在")
        st = job_status(jdir)
        st["job_id"] = job_id
        return st

    @app.post("/api/jobs/{job_id}/mix-video")
    def api_mix_video(job_id: str, vocal_percent: float = Form(...),
                      x_app_password: str | None = Header(None)):
        check_password(x_app_password)
        if not re.fullmatch(r"[a-f0-9]{12}", job_id):
            raise HTTPException(404, "任务不存在")
        jdir = job_dir(job_id)
        media = find_source_file(jdir)
        if not media:
            raise HTTPException(404, "原视频不存在，请重新上传或解析。")
        try:
            inst, voc = separated_tracks(jdir)
            path = mix_video(media, inst, voc, vocal_percent)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(504, "混音视频导出超时，请重试。") from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(500, str(exc)) from exc
        return FileResponse(path, media_type="video/mp4",
                            filename=f"mix-{job_id}-vocal-{vocal_percent:g}pct.mp4",
                            background=BackgroundTask(path.unlink, missing_ok=True))

    @app.post("/api/jobs/{job_id}/remix")
    def api_remix(job_id: str, vocal_percent: float = Form(...),
                  x_app_password: str | None = Header(None)):
        check_password(x_app_password)
        jdir = job_dir(job_id)
        try:
            inst, voc = separated_tracks(jdir)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        mix(jdir, inst, voc, vocal_percent)
        write_status(jdir, vocal_percent=vocal_percent)
        return {"ok": True, "vocal_percent": vocal_percent}

    @app.get("/api/jobs/{job_id}/download/{kind}")
    def api_download(job_id: str, kind: str,
                     x_app_password: str | None = Header(None)):
        check_password(x_app_password)
        if kind == "original":
            path = find_source_file(job_dir(job_id))
            if not path:
                raise HTTPException(404, "原视频还没下载好")
            return FileResponse(path, filename=f"original-{job_id}{path.suffix}")
        names = {"mix": "mix.mp3", "instrumental": "instrumental.mp3",
                 "vocals": "vocals.mp3"}
        if kind not in names:
            raise HTTPException(404, "文件不存在")
        path = job_dir(job_id) / names[kind]
        if not path.exists():
            raise HTTPException(404, "文件还没生成")
        return FileResponse(path, media_type="audio/mpeg",
                            filename=f"{kind}-{job_id}.mp3")

    if STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
    return app


def ensure_small_deps():
    """直接 python app.py 运行时，小依赖缺了自动装（大件 torch/audio-separator
    仍建议走 start.bat/start.sh，它会按 GPU/CPU 选版本）。"""
    import importlib.util
    missing = [m for m in ["fastapi", "uvicorn", "multipart", "requests"]
               if importlib.util.find_spec(m) is None]
    if missing:
        req = RESOURCE_DIR / "requirements.txt"
        print(f"缺依赖 {missing}，自动安装中…")
        r = subprocess.run([sys.executable, "-m", "pip", "install",
                            "-r", str(req)])
        if r.returncode != 0:
            print("自动安装失败，请手动运行：pip install -r requirements.txt")
            print("或直接双击 start.bat（Windows）/ ./start.sh（Linux）启动")
            sys.exit(1)
        os.execv(sys.executable, [sys.executable] + sys.argv)
    if importlib.util.find_spec("audio_separator") is None:
        print("提醒：还没装分离组件 audio-separator，页面能打开但分离会报错。")
        print("请用 start.bat（Windows）或 ./start.sh（Linux）启动，它会自动装。")


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        run_worker(Path(sys.argv[2]))
        return
    ensure_small_deps()
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    info = device_info()
    print(f"设备检测：GPU={info['gpu_name'] or '无'} 选用={info['chosen'].upper()} "
          f"CPU核心={info['cpu_cores']} ffmpeg={'有' if info['ffmpeg'] else '缺失!'}")
    print(f"本机访问 http://127.0.0.1:{PORT}")
    if HOST == "0.0.0.0":
        import socket
        try:
            ips = sorted({a[4][0] for a in socket.getaddrinfo(
                socket.gethostname(), None, socket.AF_INET)})
        except Exception:
            ips = []
        for ip in ips:
            if not ip.startswith("127."):
                print(f"局域网访问 http://{ip}:{PORT}")
        if not APP_PASSWORD:
            print("提醒：局域网可访问且未设密码，同一网络的人都能用；"
                  "设 APP_PASSWORD 环境变量可加访问密码")
    if os.environ.get("OPEN_BROWSER", "1") == "1":
        threading.Timer(1.5, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    import uvicorn
    uvicorn.run(create_app(), host=HOST, port=PORT)


if __name__ == "__main__":
    main()
