#!/usr/bin/env python3
"""网站视频提取：把分享链接变成可下载的媒体直链。

抖音走多级降级（任一成功即返回）：
  1. 短链重定向 -> aweme_id
  2. 申请匿名 ttwid 游客凭证（无需登录账号）
  3. iesdouyin 分享页 SSR 数据 window._ROUTER_DATA 里找 play_addr
  4. aweme detail 官方接口（带 ttwid）
  5. yt-dlp 兜底（也覆盖 B站/YouTube 等上千个站点）
通用网页：og:video / <video src> 元数据提取。

单独测试：python extractor.py "https://v.douyin.com/xxxx/"
"""
import json
import re
import sys

import requests

MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
             "Mobile/15E148 Safari/604.1")
DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
URL_RE = re.compile(r"https?://[^\s，。；、\"'<>]+")


def extract_url(text: str) -> str | None:
    m = URL_RE.search(text or "")
    return m.group(0) if m else None


def is_douyin(url: str) -> bool:
    return bool(re.search(r"(v\.douyin\.com|douyin\.com/(video|note)/|iesdouyin\.com)", url))


# ---------- 抖音 ----------
def resolve_aweme_id(session: requests.Session, url: str) -> str | None:
    m = re.search(r"/(?:video|note)/(\d+)", url)
    if m:
        return m.group(1)
    r = session.get(url, headers={"User-Agent": MOBILE_UA},
                    allow_redirects=True, timeout=20)
    m = re.search(r"/(?:video|note)/(\d+)", r.url)
    if m:
        return m.group(1)
    m = re.search(r"modal_id=(\d+)", r.url)
    return m.group(1) if m else None


def mint_ttwid(session: requests.Session) -> str | None:
    """匿名游客凭证：任何访客都能申请，不需要账号。"""
    try:
        r = session.post(
            "https://ttwid.bytedance.com/ttwid/union/register/",
            json={"region": "cn", "aid": 1768, "needFid": False,
                  "service": "www.iesdouyin.com",
                  "migrate_info": {"ticket": "", "source": "node"},
                  "cbUrlProtocol": "https", "union": True},
            headers={"User-Agent": MOBILE_UA}, timeout=20)
        return r.cookies.get("ttwid") or session.cookies.get("ttwid")
    except Exception:
        return None


def _find_media(node, depth=0):
    """DFS 找带 video.play_addr 或 music.play_url 的节点。"""
    if depth > 25 or not isinstance(node, (dict, list)):
        return None
    if isinstance(node, dict):
        video = node.get("video") or {}
        if isinstance(video, dict) and (video.get("play_addr") or {}).get("url_list"):
            return node
        for v in node.values():
            hit = _find_media(v, depth + 1)
            if hit:
                return hit
    else:
        for v in node:
            hit = _find_media(v, depth + 1)
            if hit:
                return hit
    return None


def _item_to_result(item: dict) -> dict | None:
    video = item.get("video") or {}
    urls = (video.get("play_addr") or {}).get("url_list") or []
    # 多清晰度时 bit_rate 里有各档 play_addr，挑码率最高的
    best_url, best_br = None, -1
    for tier in video.get("bit_rate") or []:
        t_urls = ((tier.get("play_addr") or {}).get("url_list")) or []
        if t_urls and (tier.get("bit_rate") or 0) > best_br:
            best_br, best_url = tier.get("bit_rate") or 0, t_urls[0]
    url = best_url or (urls[0] if urls else None)
    if not url:
        return None
    url = url.replace("playwm", "play")  # 去水印档位
    music = item.get("music") or {}
    music_urls = (music.get("play_url") or {}).get("url_list") or []
    return {
        "title": item.get("desc") or "",
        "author": (item.get("author") or {}).get("nickname") or "",
        "duration": (video.get("duration") or 0) / 1000,
        "video_url": url,
        "music_url": music_urls[0] if music_urls else None,
        "cover_url": (((video.get("cover") or {}).get("url_list")) or [None])[0],
    }


def douyin_via_share_ssr(session, aweme_id: str) -> dict | None:
    r = session.get(f"https://www.iesdouyin.com/share/video/{aweme_id}/",
                    headers={"User-Agent": MOBILE_UA}, timeout=20)
    if r.status_code != 200:
        return None
    m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*;?\s*</script>",
                  r.text, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except Exception:
        return None
    item = _find_media(data)
    return _item_to_result(item) if item else None


def douyin_via_detail_api(session, aweme_id: str) -> dict | None:
    r = session.get(
        "https://www.douyin.com/aweme/v1/web/aweme/detail/",
        params={"device_platform": "webapp", "aid": 6383,
                "channel": "channel_pc_web", "aweme_id": aweme_id},
        headers={"User-Agent": DESKTOP_UA,
                 "Referer": f"https://www.douyin.com/video/{aweme_id}"},
        timeout=20)
    if r.status_code != 200:
        return None
    try:
        detail = r.json().get("aweme_detail")
    except Exception:
        return None
    return _item_to_result(detail) if detail else None


def extract_douyin(url: str) -> dict:
    session = requests.Session()
    aweme_id = resolve_aweme_id(session, url)
    if not aweme_id:
        raise RuntimeError("没能从链接里解析出作品 ID")
    mint_ttwid(session)  # 游客凭证进 session cookie，后续请求自动带
    errors = []
    # SSR 偶尔超时/风控，重试一轮再放弃
    for attempt in range(2):
        for name, fn in [("分享页SSR", douyin_via_share_ssr),
                         ("详情接口", douyin_via_detail_api)]:
            try:
                result = fn(session, aweme_id)
                if result and result.get("video_url"):
                    result["aweme_id"] = aweme_id
                    result["via"] = name
                    return result
                errors.append(f"{name}: 无数据")
            except Exception as e:
                errors.append(f"{name}: {e}")
    raise RuntimeError("抖音直连提取失败（" + "；".join(errors) + "）")


# ---------- Instagram ----------
def extract_instagram(url: str) -> dict:
    """IG 匿名提取：embed 页里嵌着 video_url（多层转义），解开就是 CDN 直链。
    yt-dlp 对 IG 经常要求登录，这个免登录路线优先。"""
    m = re.search(r"instagram\.com/(?:reel|reels|p|tv)/([\w-]+)", url)
    if not m:
        raise RuntimeError("没能从链接里解析出 Instagram 作品 ID")
    code = m.group(1)
    import html as html_mod
    r = requests.get(f"https://www.instagram.com/reel/{code}/embed/captioned/",
                     headers={"User-Agent": MOBILE_UA}, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Instagram embed 页 HTTP {r.status_code}")
    mp4s = re.findall(r"https:[^\"' ]+\.mp4[^\"' ]*", r.text)
    if not mp4s:
        raise RuntimeError("Instagram embed 页没找到视频直链（可能是私密账号或图文帖）")
    video_url = (mp4s[0].replace("\\", "")
                 .replace("u00253D", "%3D").replace("u0026", "&"))
    video_url = html_mod.unescape(video_url)
    author = re.search(r'\\"username\\":\\"([^\\"]+)', r.text)
    cover = re.search(r'\\"display_url\\":\\"(https:[^\\"]+)', r.text)
    return {
        "title": f"Instagram Reel {code}",
        "author": author.group(1) if author else "",
        "duration": None,
        "video_url": video_url,
        "music_url": None,
        "cover_url": (cover.group(1).replace("\\", "") if cover else None),
        "via": "Instagram embed",
    }


# ---------- 通用网页 ----------
def extract_generic(url: str) -> dict | None:
    """og:video / twitter:player:stream / <video src> 元数据。"""
    try:
        r = requests.get(url, headers={"User-Agent": DESKTOP_UA}, timeout=20)
        html = r.text
    except Exception:
        return None
    for pat in [r'property="og:video(?::url)?"\s+content="([^"]+)"',
                r'name="twitter:player:stream"\s+content="([^"]+)"',
                r'<video[^>]+src="([^"]+)"',
                r'<source[^>]+src="([^"]+\.(?:mp4|webm|m3u8)[^"]*)"']:
        m = re.search(pat, html)
        if m:
            from urllib.parse import urljoin
            title = re.search(r'property="og:title"\s+content="([^"]+)"', html)
            return {"title": title.group(1) if title else "",
                    "video_url": urljoin(url, m.group(1).replace("&amp;", "&")),
                    "via": "网页元数据"}
    return None



def _vidoglo_parse_request(text: str) -> dict:
    """POST vidoglo /api/parse。优先 curl（某些网络下 requests 会挂），
    没有 curl 时用 requests。"""
    import shutil
    import subprocess
    payload = json.dumps({"text": text}, ensure_ascii=False)
    curl = shutil.which("curl")
    if curl:
        r = subprocess.run(
            [curl, "-s", "-m", "60", "-X", "POST",
             "https://www.vidoglo.com/api/parse",
             "-H", "Content-Type: application/json",
             "-H", "Referer: https://www.vidoglo.com/",
             "-A", DESKTOP_UA, "-d", payload],
            capture_output=True, text=True, timeout=90)
        if r.returncode == 0 and r.stdout.strip():
            return json.loads(r.stdout)
        raise RuntimeError(f"curl 调用失败：{(r.stderr or r.stdout)[:200]}")
    session = requests.Session()
    session.headers.update({"User-Agent": DESKTOP_UA,
                            "Referer": "https://www.vidoglo.com/"})
    session.get("https://www.vidoglo.com/", timeout=20)
    r = session.post("https://www.vidoglo.com/api/parse",
                     json={"text": text}, timeout=60)
    return r.json()

# ---------- Vidoglo 兜底（第三方解析服务，本地拿不到时调用） ----------
def extract_vidoglo(text: str) -> dict:
    """调用 vidoglo.com 的公开解析接口（免费免注册）。
    本地匿名提取失败时兜底，如 X 敏感内容。"""
    last_err = None
    data = {}
    for attempt in range(2):
        try:
            body = _vidoglo_parse_request(text)
            data = body.get("data") or {}
            if body.get("retcode") == 200 and data:
                break
            last_err = body.get("message") or body.get("retdesc") or "无数据"
            data = {}
        except Exception as e:
            last_err = str(e)
            data = {}
    if not data:
        raise RuntimeError(f"Vidoglo 解析失败：{last_err}")
    # 选带音频的最高码率版本
    variants = [v for v in (data.get("video_variants") or []) if v.get("url")]
    with_audio = [v for v in variants if v.get("contains_audio")]
    pool = with_audio or variants
    video_url = None
    if pool:
        video_url = max(pool, key=lambda v: v.get("bit_rate") or 0)["url"]
    video_url = video_url or data.get("video_url")
    if not video_url:
        raise RuntimeError("Vidoglo 没返回视频直链（可能是图文帖）")
    author = data.get("author") or {}
    return {
        "title": data.get("title") or data.get("desc") or "",
        "author": author.get("nickname") or author.get("uid") or "",
        "duration": data.get("duration"),
        "video_url": video_url,
        "music_url": data.get("audio_url"),
        "cover_url": data.get("cover_url"),
        "platform": data.get("platform"),
        "via": "Vidoglo解析",
    }


def extract(url: str) -> dict:
    """入口：抖音/Instagram 走专用路线，其它站点先试网页元数据。"""
    if is_douyin(url):
        return extract_douyin(url)
    if "instagram.com" in url:
        return extract_instagram(url)
    result = extract_generic(url)
    if result:
        return result
    raise RuntimeError("通用提取没找到视频直链，交给 yt-dlp 兜底")


if __name__ == "__main__":
    text = " ".join(sys.argv[1:])
    url = extract_url(text)
    if not url:
        print("用法: python extractor.py <分享链接或整段分享文案>")
        sys.exit(1)
    try:
        print(json.dumps(extract(url), ensure_ascii=False, indent=2))
    except Exception as e:
        print(f"提取失败: {e}")
        sys.exit(2)
