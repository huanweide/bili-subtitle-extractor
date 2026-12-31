#!/usr/bin/env python3
"""
B站字幕提取工具 — 输入 BV 号，自动下载字幕。
有字幕直接提取，无字幕用 ASR 语音转文字生成。
输出 SRT + TXT 双格式。

纯标准库实现，零强制依赖。可选 yt-dlp 用于音频下载增强。
"""

import argparse
import gc
import hashlib
import http.client
import importlib.util
import json
import os
import queue
import re
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

__version__ = "1.0.0"

# ═══════════════════════════════════════════════════════════════════════════════
# 常量
# ═══════════════════════════════════════════════════════════════════════════════

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

BILI_API_VIDEO_INFO = "https://api.bilibili.com/x/web-interface/view"
BILI_API_PLAYER = "https://api.bilibili.com/x/player/v2"
BILI_API_PLAYURL = "https://api.bilibili.com/x/player/playurl"

# 硅基流动 ASR（默认云端）
SILICONFLOW_ASR_URL = "https://api.siliconflow.cn/v1/audio/transcriptions"
SILICONFLOW_ASR_MODEL = "FunAudioLLM/SenseVoiceSmall"

# 本地 ASR（可选依赖：faster-whisper）
DEFAULT_ASR_PROVIDER = "faster-whisper"
ASR_PROVIDERS = ("auto", "siliconflow", "faster-whisper")
LOCAL_ASR_DEFAULT_MODEL = "small"
LOCAL_ASR_MODELS = (
    ("tiny", "tiny（最快 · 约 75MB）"),
    ("base", "base（很快 · 约 145MB）"),
    ("small", "small（均衡推荐 · 约 465MB）"),
    ("medium", "medium（较高精度 · 约 1.5GB）"),
    ("large-v3-turbo", "large-v3-turbo（高精度较快 · 约 1.6GB）"),
    ("large-v3", "large-v3（最高精度 · 约 3.1GB）"),
)
LOCAL_ASR_DEFAULT_DEVICE = "cuda"
LOCAL_ASR_DEFAULT_COMPUTE_TYPE = "float16"
LOCAL_ASR_DEFAULT_LANGUAGE = "zh-hans"
LOCAL_ASR_DEFAULT_VAD_FILTER = False
LOCAL_ASR_DEFAULT_BATCH_SIZE = 4
LOCAL_ASR_BATCH_SIZES = (
    (1, "1（逐窗 · 最稳妥）"),
    (4, "4（GPU 省显存 · 默认）"),
    (8, "8（GPU 推荐 · 提速明显）"),
    (16, "16（GPU 高吞吐）"),
)
LOCAL_ASR_DEFAULT_BEAM_SIZE = 5
LOCAL_ASR_BEAM_SIZES = (
    (5, "5（默认高精度）"),
    (2, "2（更快）"),
    (1, "1（最快 · 适合批量）"),
)
DEFAULT_PREFETCH = 2
PREFETCH_OPTIONS = (
    (2, "2（推荐 · 并行预下载）"),
    (1, "1（轻内存）"),
    (3, "3（高缓冲）"),
    (0, "0（关闭并行 · 串行）"),
)
LOCAL_ASR_LANGUAGES = (
    ("auto", "auto（自动检测）"),
    ("zh-hans", "zh-hans（简体中文 · 推荐）"),
    ("zh-hant", "zh-hant（繁体中文）"),
    ("zh", "zh（中文 · 模型默认）"),
    ("en", "en（英语）"),
    ("ja", "ja（日语）"),
    ("ko", "ko（韩语）"),
    ("yue", "yue（粤语）"),
)

# BV 号正则
BV_RE = re.compile(r"^BV[a-zA-Z0-9]{10}$")

# 文件名非法字符
ILLEGAL_CHARS = re.compile(r'[\\/:*?"<>|]')

# 缓存有效期（秒）
CACHE_TTL = 86400  # 24 小时

# 可选依赖检测缓存
_YTDLP_AVAILABLE = None
_FASTER_WHISPER_AVAILABLE = None

# faster-whisper 模型缓存与推理锁（多线程 Web 服务与多分P复用同一实例）
_WHISPER_MODELS: dict[tuple[str, str, str, str | None], object] = {}
_WHISPER_BATCHED_PIPELINES: dict[tuple[str, str, str, str | None], object] = {}
_WHISPER_MODEL_LOCK = threading.Lock()
_WHISPER_INFER_LOCK = threading.Lock()
_PYAV_NEEDS_MANUAL_DECODE = False
_PYAV_DECODE_FLAG_LOCK = threading.Lock()
_BATCHED_REQUIRES_VAD = False
_PIPELINE_END = object()
_DOWNLOAD_UI_STATE = threading.local()
_NVIDIA_DLL_DIRS_REGISTERED: set[str] = set()
_NVIDIA_DLL_HANDLES: list[object] = []


# ═══════════════════════════════════════════════════════════════════════════════
# 工具函数
# ═══════════════════════════════════════════════════════════════════════════════


# SSL 上下文按校验开关缓存复用，避免每次请求都新建。
_SSL_CONTEXTS: dict[bool, ssl.SSLContext] = {}


def build_ssl_context(verify: bool = True) -> ssl.SSLContext:
    """创建（并缓存）SSL 上下文，默认验证证书。"""
    ctx = _SSL_CONTEXTS.get(verify)
    if ctx is None:
        ctx = ssl.create_default_context()
        if not verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        _SSL_CONTEXTS[verify] = ctx
    return ctx


def _urlopen(req, timeout, ctx, proxy=None):
    """统一打开请求：有代理用 ProxyHandler + HTTPSHandler，否则走默认 urlopen。返回可 with 的资源。"""
    if proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy}),
            urllib.request.HTTPSHandler(context=ctx),
        )
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def _is_transient_network_error(exc: Exception) -> bool:
    """判断是否为瞬时连接/TLS EOF 中断（适合短暂重试，不涵盖证书校验失败或 HTTP 4xx/5xx）。"""
    if isinstance(exc, urllib.error.HTTPError):
        return False
    if isinstance(exc, ssl.SSLCertVerificationError):
        return False
    target = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(target, ssl.SSLCertVerificationError):
        return False
    if isinstance(
        target,
        (
            ssl.SSLEOFError,
            ConnectionResetError,
            ConnectionAbortedError,
            BrokenPipeError,
            http.client.RemoteDisconnected,
            http.client.IncompleteRead,
        ),
    ):
        return True
    msg = str(target).upper()
    return (
        "UNEXPECTED_EOF_WHILE_READING" in msg
        or "EOF OCCURRED IN VIOLATION OF PROTOCOL" in msg
        or "CONNECTION RESET" in msg
        or "REMOTEDISCONNECTED" in msg
    )


def http_get(url: str, headers: dict | None = None, timeout: int = 30,
             ssl_verify: bool = True, proxy: str | None = None,
             retries: int = 3) -> bytes:
    """HTTP GET，返回响应体字节（针对代理/TLS 瞬时 EOF 自动短退避重试）。"""
    if headers is None:
        headers = {
            "User-Agent": UA,
            "Referer": "https://www.bilibili.com",
            "Origin": "https://www.bilibili.com",
        }
    req = urllib.request.Request(url, headers=headers)
    ctx = build_ssl_context(ssl_verify)
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            with _urlopen(req, timeout, ctx, proxy) as resp:
                return resp.read()
        except Exception as exc:
            if attempt + 1 >= attempts or not _is_transient_network_error(exc):
                raise
            time.sleep(0.4 * (attempt + 1))


def http_get_json(url: str, headers: dict | None = None, timeout: int = 30,
                  ssl_verify: bool = True, proxy: str | None = None) -> dict:
    """HTTP GET 并解析 JSON，收敛散落的 json.loads(http_get(...))。"""
    raw = http_get(url, headers=headers, timeout=timeout,
                   ssl_verify=ssl_verify, proxy=proxy)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError(f"JSON 解析失败（{url}）：响应非合法 JSON，前 200 字节：{raw[:200]!r}")


def http_post_json(url: str, data: bytes, headers: dict | None = None,
                   timeout: int = 120) -> dict:
    """HTTP POST JSON，返回解析后的 dict。"""
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError(f"JSON 解析失败（POST {url}）：前 200 字节：{raw[:200]!r}")


def safe_filename(s: str, max_len: int = 50) -> str:
    """去除文件名非法字符并截断。"""
    return ILLEGAL_CHARS.sub("_", s)[:max_len]


def season_folder_name(season_title: str, season_id: int | str) -> str:
    """生成合集归档子目录名（末尾自动去除 Windows 非法空格与点）。"""
    safe = safe_filename(season_title or "", max_len=40).strip(" .") or "合集"
    return f"{safe}_season{season_id}"


def parse_ugc_season(raw_season: dict | None) -> dict | None:
    """解析 /x/web-interface/view 返回的 data.ugc_season 合集结构。"""
    if not isinstance(raw_season, dict) or raw_season.get("id") is None:
        return None
    season_id = raw_season["id"]
    sections: list[dict] = []
    episodes: list[dict] = []
    for sec in raw_season.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        sec_title = (sec.get("title") or "").strip() or "正片"
        sec_id = sec.get("id")
        sec_ep_count = 0
        for ep in sec.get("episodes") or []:
            if not isinstance(ep, dict):
                continue
            bvid = (ep.get("bvid") or "").strip()
            if not BV_RE.match(bvid):
                continue
            arc = ep.get("arc") if isinstance(ep.get("arc"), dict) else {}
            ep_page = ep.get("page") if isinstance(ep.get("page"), dict) else {}
            duration = (
                ep_page.get("duration")
                or arc.get("durations")
                or arc.get("duration")
                or 0
            )
            try:
                videos_count = max(1, int(arc.get("videos") or 1))
            except (TypeError, ValueError):
                videos_count = 1
            sec_ep_count += 1
            episodes.append({
                "index": len(episodes) + 1,
                "bvid": bvid,
                "aid": ep.get("aid") or arc.get("aid"),
                "cid": ep.get("cid") or ep_page.get("cid"),
                "title": (ep.get("title") or arc.get("title") or bvid).strip(),
                "duration": duration,
                "section_id": sec_id,
                "section_title": sec_title,
                "videos": videos_count,
                "is_multi_page": videos_count > 1,
            })
        if sec_ep_count > 0:
            sections.append({
                "id": sec_id,
                "title": sec_title,
                "type": sec.get("type", 0),
                "episode_count": sec_ep_count,
            })
    if not episodes:
        return None
    return {
        "id": season_id,
        "title": (raw_season.get("title") or "").strip() or f"合集_{season_id}",
        "mid": raw_season.get("mid"),
        "intro": (raw_season.get("intro") or "").strip(),
        "episode_count": len(episodes),
        "sections": sections,
        "episodes": episodes,
    }


def parse_episode_selection(spec: str | None, total: int) -> list[int]:
    """解析合集集数选择表达式（如 'all'、'1-3,5,8'），返回去重后的 1-based 序号列表。"""
    if total < 1:
        raise ValueError("合集中没有可选视频")
    raw = str(spec if spec is not None else "all").strip().lower().replace("，", ",")
    if not raw or raw == "all":
        return list(range(1, total + 1))

    selected: list[int] = []
    seen: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            bounds = token.split("-", 1)
            if len(bounds) != 2 or not bounds[0].strip().isdigit() or not bounds[1].strip().isdigit():
                raise ValueError(f"无效的集数范围: {token}（示例: 1-5,8）")
            start, end = int(bounds[0].strip()), int(bounds[1].strip())
            if start < 1 or end > total or start > end:
                raise ValueError(f"集数范围 {token} 超出有效范围 (1-{total})")
            items = range(start, end + 1)
        elif token.isdigit():
            num = int(token)
            if num < 1 or num > total:
                raise ValueError(f"集数 {num} 超出有效范围 (1-{total})")
            items = (num,)
        else:
            raise ValueError(f"无效的集数选择: {token}（请使用 'all' 或类似 '1-3,5'）")
        for num in items:
            if num not in seen:
                seen.add(num)
                selected.append(num)
    if not selected:
        raise ValueError("未选中任何集数")
    return selected


def fmt_srt_time(seconds: float) -> str:
    """秒数 → SRT 时间格式 HH:MM:SS,mmm"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",")


def fmt_elapsed(seconds: float) -> str:
    """秒数 → 紧凑耗时文本（如 0.42s / 12.3s / 1m 05.2s / 1h 02m 03s）。"""
    sec = max(0.0, float(seconds))
    if sec < 10:
        return f"{sec:.2f}s"
    if sec < 60:
        return f"{sec:.1f}s"
    total_int = int(sec)
    h = total_int // 3600
    m = (total_int % 3600) // 60
    if h > 0:
        s = total_int % 60
        return f"{h}h {m:02d}m {s:02d}s"
    s = sec - m * 60
    return f"{m}m {s:04.1f}s"


def check_ytdlp() -> bool:
    """检测 yt-dlp 是否可用（结果缓存）。"""
    global _YTDLP_AVAILABLE
    if _YTDLP_AVAILABLE is not None:
        return _YTDLP_AVAILABLE
    try:
        r = subprocess.run(["yt-dlp", "--version"], capture_output=True, timeout=10)
        _YTDLP_AVAILABLE = r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        _YTDLP_AVAILABLE = False
    return _YTDLP_AVAILABLE


def check_faster_whisper(force_refresh: bool = False) -> bool:
    """检测 faster-whisper 是否可用（仅查 spec，不触发重型导入，结果缓存）。"""
    global _FASTER_WHISPER_AVAILABLE
    if force_refresh:
        importlib.invalidate_caches()
        _FASTER_WHISPER_AVAILABLE = None
    if _FASTER_WHISPER_AVAILABLE is not None:
        return _FASTER_WHISPER_AVAILABLE
    try:
        _FASTER_WHISPER_AVAILABLE = importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        _FASTER_WHISPER_AVAILABLE = False
    return _FASTER_WHISPER_AVAILABLE


def default_asr_model_for_provider(provider: str) -> str:
    """返回指定 ASR 引擎的默认模型名。"""
    if provider == "faster-whisper":
        return LOCAL_ASR_DEFAULT_MODEL
    return SILICONFLOW_ASR_MODEL


def resolve_asr_provider(
    asr_provider: str = DEFAULT_ASR_PROVIDER,
    asr_key: str = "",
    faster_whisper_available: bool | None = None,
) -> str:
    """
    解析最终使用的 ASR 引擎。

    auto 策略：有硅基流动 Key 时沿用云端（向后兼容）；否则若已安装
    faster-whisper 则自动走本地识别。
    """
    provider = (asr_provider or DEFAULT_ASR_PROVIDER).strip().lower()
    if provider not in ASR_PROVIDERS:
        raise ValueError(
            f"不支持的 ASR 引擎: {asr_provider}（可选: {', '.join(ASR_PROVIDERS)}）"
        )
    if provider in ("siliconflow", "faster-whisper"):
        return provider
    if (asr_key or "").strip():
        return "siliconflow"
    if faster_whisper_available is None:
        faster_whisper_available = check_faster_whisper()
    if faster_whisper_available:
        return "faster-whisper"
    raise RuntimeError(
        "无字幕，需要 ASR 转写。请任选其一："
        "1) 设置环境变量 SILICONFLOW_API_KEY 或传参 --asr-key；"
        "2) 安装可选本地引擎: pip install faster-whisper"
    )


def extract_bvid(url_or_id: str) -> str:
    """从 URL 或纯文本中提取 BV 号。"""
    m = re.search(r"BV[a-zA-Z0-9]{10}", url_or_id)
    if m:
        return m.group(0)
    raise ValueError(f"无法从输入中提取 BV 号: {url_or_id}")


# ═══════════════════════════════════════════════════════════════════════════════
# 缓存层
# ═══════════════════════════════════════════════════════════════════════════════


class Cache:
    """简单的 JSON 文件缓存。"""

    def __init__(self, cache_dir: str):
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)

    def _key(self, bvid: str, cid: int) -> str:
        return f"{bvid}_{cid}"

    def _path(self, key: str) -> str:
        return os.path.join(self.cache_dir, f"{key}.json")

    def get(self, bvid: str, cid: int) -> dict | None:
        path = self._path(self._key(bvid, cid))
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if time.time() - data.get("_cached_at", 0) > CACHE_TTL:
                return None
            return data
        except (json.JSONDecodeError, OSError):
            return None

    def set(self, bvid: str, cid: int, data: dict):
        data["_cached_at"] = time.time()
        with open(self._path(self._key(bvid, cid)), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


# ═══════════════════════════════════════════════════════════════════════════════
# B站 API
# ═══════════════════════════════════════════════════════════════════════════════


def fetch_video_info(bvid: str, ssl_verify: bool = True,
                     proxy: str | None = None) -> dict:
    """获取视频元信息（含分P列表）。"""
    url = f"{BILI_API_VIDEO_INFO}?bvid={bvid}"
    resp = http_get_json(url, ssl_verify=ssl_verify, proxy=proxy)
    if resp.get("code") != 0:
        raise RuntimeError(f"B站 API 返回错误: code={resp.get('code')} msg={resp.get('message')}")
    data = resp["data"]
    pages = data.get("pages")
    if not pages:
        # 单P视频可能没有 pages 字段；尝试从顶层 cid 取值，缺失则给出清晰错误
        cid = data.get("cid")
        if cid is None:
            raise RuntimeError(
                f"视频信息缺少 cid 字段（且无 pages 分P列表），无法定位字幕轨道: bvid={bvid}"
            )
        pages = [{"cid": cid, "part": data.get("title", ""), "duration": data.get("duration", 0)}]
    return {
        "bvid": bvid,
        "aid": data["aid"],
        "title": data["title"],
        "author": data["owner"]["name"],
        "duration": data["duration"],  # 总时长（第一P）
        "pages": [
            {
                "page": p.get("page", i + 1),
                "cid": p["cid"],
                "part": p.get("part", ""),
                "duration": p.get("duration", 0),
            }
            for i, p in enumerate(pages)
        ],
        "season": parse_ugc_season(data.get("ugc_season")),
    }


def fetch_subtitle_list(bvid: str, cid: int, ssl_verify: bool = True,
                         proxy: str | None = None) -> list[dict]:
    """获取字幕列表。"""
    url = f"{BILI_API_PLAYER}?bvid={bvid}&cid={cid}"
    resp = http_get_json(url, ssl_verify=ssl_verify, proxy=proxy)
    data = resp.get("data", {})
    return data.get("subtitle", {}).get("subtitles", [])


def download_subtitle_json(subtitle_url: str, ssl_verify: bool = True) -> tuple[str, list[dict]]:
    """下载字幕 JSON，返回 (纯文本, 原始body列表)。"""
    if subtitle_url.startswith("//"):
        subtitle_url = "https:" + subtitle_url
    body = http_get_json(subtitle_url, ssl_verify=ssl_verify).get("body", [])
    lines = [item.get("content", "") for item in body if item.get("content")]
    return "\n".join(lines), body


def find_best_subtitle(subtitles: list[dict]) -> dict | None:
    """从字幕列表中找到最佳中文字幕。"""
    # 优先级：AI中文 > 中文（自动生成）> 中文（手动）> 任意字幕
    for s in subtitles:
        if s.get("lan") == "ai-zh":
            return s
    for s in subtitles:
        doc = s.get("lan_doc", "")
        if "中文" in doc:
            return s
    return subtitles[0] if subtitles else None


# ═══════════════════════════════════════════════════════════════════════════════
# 音频下载
# ═══════════════════════════════════════════════════════════════════════════════


def fetch_audio_url(bvid: str, cid: int, ssl_verify: bool = True,
                    proxy: str | None = None) -> dict | None:
    """从 DASH API 获取最低码率音频流 URL（ASR 不需要高音质，省时省流量）。"""
    url = f"{BILI_API_PLAYURL}?bvid={bvid}&cid={cid}&fnval=4048&fnver=0&fourk=1"
    resp = http_get_json(url, ssl_verify=ssl_verify, proxy=proxy)
    data = resp.get("data", {})
    dash = data.get("dash", {})
    audios = dash.get("audio", [])
    if not audios:
        return None
    best = min(audios, key=lambda a: a.get("bandwidth", 0))
    return {
        "url": best["baseUrl"],
        "bandwidth": best.get("bandwidth", 0),
        "codecs": best.get("codecs", ""),
        "mime_type": best.get("mimeType", "audio/mp4"),
    }


def _parse_bounded_int(value, default: int, min_val: int, max_val: int, label: str) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        raise ValueError(f"无效的 {label}: {value}（允许范围 {min_val}-{max_val}）")
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"无效的 {label}: {value}（允许范围 {min_val}-{max_val}）")
    if parsed < min_val or parsed > max_val:
        raise ValueError(f"{label} 超出有效范围 ({min_val}-{max_val}): {parsed}")
    return parsed


def parse_asr_batch_size(value) -> int:
    """校验本地 ASR 批处理大小（1=逐窗默认，>1 使用 BatchedInferencePipeline）。"""
    return _parse_bounded_int(value, LOCAL_ASR_DEFAULT_BATCH_SIZE, 1, 64, "asr_batch_size")


def parse_asr_beam_size(value) -> int:
    """校验本地 ASR beam_size（1-10，默认 5）。"""
    return _parse_bounded_int(value, LOCAL_ASR_DEFAULT_BEAM_SIZE, 1, 10, "asr_beam_size")


def parse_prefetch(value) -> int:
    """校验跨集/跨分P 预下载队列长度（0=关闭并行，推荐 2）。"""
    return _parse_bounded_int(value, DEFAULT_PREFETCH, 0, 8, "prefetch")


def download_audio_direct(audio_url: str, output_path: str, ssl_verify: bool = True,
                           proxy: str | None = None, show_progress: bool = True):
    """直接通过 HTTP 下载音频，支持断点续传。"""
    existing = os.path.getsize(output_path) if os.path.exists(output_path) else 0
    headers = {
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com",
        "Origin": "https://www.bilibili.com",
    }
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"
    req = urllib.request.Request(audio_url, headers=headers)
    ctx = build_ssl_context(ssl_verify)
    with _urlopen(req, 600, ctx, proxy) as resp:
        # 若服务端不支持 Range（返回 200），从头覆盖原文件
        if existing > 0 and resp.status == 200:
            existing = 0
        mode = "ab" if existing > 0 else "wb"
        remaining = int(resp.headers.get("Content-Length", 0) or 0)
        total = existing + remaining if remaining else 0
        downloaded = existing
        with open(output_path, mode) as f:
            while True:
                chunk = resp.read(1024 * 1024)  # 1MB 块，进度更平滑
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if show_progress and total and not getattr(_DOWNLOAD_UI_STATE, "suppress_progress", False):
                    pct = downloaded * 100 // total
                    print(f"\r  下载进度: {pct}% ({downloaded / 1024 / 1024:.1f}MB)", end="", flush=True)
        if show_progress and total and not getattr(_DOWNLOAD_UI_STATE, "suppress_progress", False):
            print()  # 换行


def download_audio_ytdlp(bvid: str, output_path: str, proxy: str | None = None):
    """用 yt-dlp 下载音频（兜底方案）。"""
    base = output_path.rsplit(".", 1)[0]
    cmd = [
        "yt-dlp",
        "-f", "bestaudio",
        "-o", base + ".%(ext)s",
        "--no-playlist",
        "--socket-timeout", "30",
        f"https://www.bilibili.com/video/{bvid}",
    ]
    if proxy:
        cmd.insert(1, "--proxy")
        cmd.insert(2, proxy)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"yt-dlp 下载失败: {r.stderr[:300]}")
    # yt-dlp 会自动加扩展名，找到它
    for ext in [".m4a", ".mp3", ".aac", ".opus", ".webm", ".m4s"]:
        actual = base + ext
        if os.path.exists(actual):
            if actual != output_path:
                os.rename(actual, output_path)
            return
    raise FileNotFoundError(f"找不到 yt-dlp 下载的音频文件: {base}.*")


# ═══════════════════════════════════════════════════════════════════════════════
# ASR 语音识别
# ═══════════════════════════════════════════════════════════════════════════════


def transcribe_siliconflow(audio_path: str, api_key: str,
                           model: str = SILICONFLOW_ASR_MODEL,
                           proxy: str | None = None,
                           ssl_verify: bool = True) -> tuple[str, dict]:
    """用硅基流动 SenseVoiceSmall 转写音频（multipart 上传）。"""
    with open(audio_path, "rb") as f:
        file_data = f.read()

    ext = os.path.splitext(audio_path)[1].lower().lstrip(".")
    mime_map = {
        "m4a": "audio/mp4",
        "m4s": "audio/mp4",
        "mp4": "audio/mp4",
        "opus": "audio/ogg",
        "ogg": "audio/ogg",
        "webm": "audio/webm",
        "mp3": "audio/mpeg",
        "aac": "audio/aac",
        "mka": "audio/x-matroska",
    }
    content_type = mime_map.get(ext, "audio/mp4")
    file_name = f"audio.{ext}" if ext else "audio.m4a"

    boundary = "----" + uuid.uuid4().hex
    parts = [
        f"--{boundary}",
        f'Content-Disposition: form-data; name="model"',
        "",
        model,
        f"--{boundary}",
        f'Content-Disposition: form-data; name="file"; filename="{file_name}"',
        f"Content-Type: {content_type}",
        "",
    ]
    body = ("\r\n".join(parts) + "\r\n").encode()
    body += file_data
    body += f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        SILICONFLOW_ASR_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    ctx = build_ssl_context(ssl_verify)
    with _urlopen(req, 300, ctx, proxy) as resp:
        raw = resp.read()
    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        raise ValueError(f"JSON 解析失败（ASR {SILICONFLOW_ASR_URL}）：前 200 字节：{raw[:200]!r}")
    return result.get("text", ""), result


def _register_nvidia_dll_dirs() -> None:
    """
    在 Windows 上自动注册 site-packages/nvidia/*/bin。

    需要同时保留 os.add_dll_directory() 返回的句柄，并将目录前置到 PATH，
    否则 ctranslate2 等原生库调用 LoadLibrary 加载 cublas64_12.dll 会找不到依赖。
    """
    if sys.platform != "win32":
        return
    new_dirs: list[str] = []
    for root in (sys.prefix, sys.base_prefix):
        nvidia_dir = os.path.join(root, "Lib", "site-packages", "nvidia")
        if not os.path.isdir(nvidia_dir):
            continue
        try:
            entries = sorted(os.listdir(nvidia_dir))
        except OSError:
            continue
        for name in entries:
            bin_dir = os.path.join(nvidia_dir, name, "bin")
            if os.path.isdir(bin_dir) and bin_dir not in _NVIDIA_DLL_DIRS_REGISTERED:
                _NVIDIA_DLL_DIRS_REGISTERED.add(bin_dir)
                new_dirs.append(bin_dir)
                if hasattr(os, "add_dll_directory"):
                    try:
                        # 必须持有返回句柄，否则对象被回收后目录会被立即注销
                        _NVIDIA_DLL_HANDLES.append(os.add_dll_directory(bin_dir))
                    except OSError:
                        pass
    if new_dirs:
        current_path = os.environ.get("PATH", "")
        existing = {p.rstrip("\\/").lower() for p in current_path.split(os.pathsep) if p}
        prepend = [d for d in new_dirs if d.rstrip("\\/").lower() not in existing]
        if prepend:
            os.environ["PATH"] = os.pathsep.join(prepend + ([current_path] if current_path else []))


def _is_missing_cuda_lib_error(exc: Exception) -> bool:
    """判断异常是否由缺失 CUDA/cuBLAS/cuDNN 动态库引起。"""
    msg = str(exc).lower()
    cuda_tokens = ("cublas", "cudnn", "cudart", "cufft", "curand", "libcuda", "cuda")
    missing_tokens = ("not found", "cannot be loaded", "no such file", "could not locate")
    return any(t in msg for t in cuda_tokens) and any(m in msg for m in missing_tokens)


def _format_missing_cuda_error(orig: Exception) -> str:
    return (
        f"CUDA 运行库缺失（{orig}）。"
        "请任选其一：1) 将设备改为 auto 或 cpu（计算精度推荐 int8）；"
        "2) 安装 CUDA 12 运行库（nvidia-cublas-cu12 nvidia-cudnn-cu12）或 NVIDIA CUDA Toolkit 12。"
    )


def _get_whisper_model(
    model_name: str,
    device: str,
    compute_type: str,
    model_dir: str | None = None,
):
    """按参数缓存并懒加载 faster-whisper 模型实例。"""
    _register_nvidia_dll_dirs()
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise RuntimeError(
            "未安装 faster-whisper，请先执行: pip install faster-whisper"
        ) from e

    download_root = os.path.abspath(model_dir) if model_dir else None
    cache_key = (model_name, device, compute_type, download_root)
    with _WHISPER_MODEL_LOCK:
        model = _WHISPER_MODELS.get(cache_key)
        if model is None:
            kwargs = {"device": device, "compute_type": compute_type}
            if download_root:
                kwargs["download_root"] = download_root
            model = WhisperModel(model_name, **kwargs)
            _WHISPER_MODELS[cache_key] = model
        return model


def _get_whisper_batched_pipeline(
    model,
    model_name: str,
    device: str,
    compute_type: str,
    model_dir: str | None = None,
):
    """按缓存键懒加载 BatchedInferencePipeline；旧版 faster-whisper 无该类时返回 None。"""
    download_root = os.path.abspath(model_dir) if model_dir else None
    cache_key = (model_name, device, compute_type, download_root)
    with _WHISPER_MODEL_LOCK:
        cached = _WHISPER_BATCHED_PIPELINES.get(cache_key)
        if cached is not None:
            return cached
        import faster_whisper

        pipeline_cls = getattr(faster_whisper, "BatchedInferencePipeline", None)
        if pipeline_cls is None:
            return None
        pipeline = pipeline_cls(model=model)
        _WHISPER_BATCHED_PIPELINES[cache_key] = pipeline
        return pipeline


def clear_whisper_models() -> int:
    """释放已缓存的 faster-whisper 模型引用（卸载或回收内存前调用）。"""
    with _WHISPER_INFER_LOCK:
        with _WHISPER_MODEL_LOCK:
            count = len(_WHISPER_MODELS)
            _WHISPER_MODELS.clear()
            _WHISPER_BATCHED_PIPELINES.clear()
    if count:
        gc.collect()
    return count


def _get_pyav_needs_manual_decode() -> bool:
    with _PYAV_DECODE_FLAG_LOCK:
        return _PYAV_NEEDS_MANUAL_DECODE


def _set_pyav_needs_manual_decode(value: bool) -> None:
    global _PYAV_NEEDS_MANUAL_DECODE
    with _PYAV_DECODE_FLAG_LOCK:
        _PYAV_NEEDS_MANUAL_DECODE = bool(value)


def _is_pyav_metadata_errors(exc: Exception) -> bool:
    return isinstance(exc, TypeError) and "metadata_errors" in str(exc)


def _get_batched_requires_vad() -> bool:
    with _PYAV_DECODE_FLAG_LOCK:
        return _BATCHED_REQUIRES_VAD


def _set_batched_requires_vad(value: bool) -> None:
    global _BATCHED_REQUIRES_VAD
    with _PYAV_DECODE_FLAG_LOCK:
        _BATCHED_REQUIRES_VAD = bool(value)


def _is_no_clip_timestamps_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "no clip timestamps found" in msg or ("clip_timestamps" in msg and "vad_filter" in msg)


def _decode_audio_with_pyav(audio_path: str, sampling_rate: int = 16000):
    """
    兼容新版 PyAV（已移除 av.open 的 metadata_errors 参数）。
    将音频解码为 16kHz 单声道 float32 波形数组，供 faster-whisper 直接推理。
    """
    import io

    import av
    import numpy as np

    resampler = av.audio.resampler.AudioResampler(
        format="s16",
        layout="mono",
        rate=sampling_rate,
    )
    raw_buffer = io.BytesIO()
    try:
        with av.open(audio_path, mode="r") as container:
            frames = container.decode(audio=0)
            while True:
                try:
                    frame = next(frames)
                except StopIteration:
                    break
                except av.error.InvalidDataError:
                    continue
                for resampled in resampler.resample(frame):
                    raw_buffer.write(resampled.to_ndarray())
            for resampled in resampler.resample(None):
                raw_buffer.write(resampled.to_ndarray())
        mv = raw_buffer.getbuffer()
        try:
            pcm_i16 = np.frombuffer(mv, dtype=np.int16)
            pcm_f32 = pcm_i16.astype(np.float32) / 32768.0
            del pcm_i16
        finally:
            mv.release()
        return pcm_f32
    finally:
        raw_buffer.close()
        del resampler


def _evict_whisper_model(
    model_name: str,
    device: str,
    compute_type: str,
    model_dir: str | None = None,
) -> None:
    download_root = os.path.abspath(model_dir) if model_dir else None
    cache_key = (model_name, device, compute_type, download_root)
    with _WHISPER_MODEL_LOCK:
        _WHISPER_MODELS.pop(cache_key, None)
        _WHISPER_BATCHED_PIPELINES.pop(cache_key, None)


def _resolve_whisper_language(language: str) -> tuple[str | None, str | None]:
    """将语言选项映射为 faster-whisper 的 (language, initial_prompt)。"""
    raw = (language or "").strip().lower().replace("_", "-")
    if not raw or raw == "auto":
        return None, None
    if raw in ("zh-hans", "zh-cn", "zh-sg"):
        return "zh", "以下是普通话的句子。"
    if raw in ("zh-hant", "zh-tw", "zh-hk", "zh-mo"):
        return "zh", "以下是繁體中文的句子。"
    return raw, None


def _run_whisper_inference(
    model,
    audio_input,
    lang: str | None,
    vad_filter: bool,
    initial_prompt: str | None = None,
    batch_size: int = LOCAL_ASR_DEFAULT_BATCH_SIZE,
    beam_size: int = LOCAL_ASR_DEFAULT_BEAM_SIZE,
    batched_pipeline=None,
):
    """执行一次 faster-whisper 推理（支持可选 BatchedInferencePipeline 批处理）。"""
    effective_vad = bool(vad_filter)
    kwargs: dict = {
        "language": lang,
        "vad_filter": effective_vad,
        "beam_size": beam_size,
    }
    if initial_prompt:
        kwargs["initial_prompt"] = initial_prompt

    actual_batch_size = 1
    batch_warning = ""
    if batch_size > 1 and batched_pipeline is not None:
        runner = batched_pipeline
        run_kwargs = {**kwargs, "batch_size": batch_size}
        actual_batch_size = batch_size
        if not effective_vad and _get_batched_requires_vad():
            effective_vad = True
            run_kwargs["vad_filter"] = True
            batch_warning = (
                f"当前 faster-whisper 批处理模式 (batch_size={batch_size}) 需启用 Silero VAD 切分片段，"
                "已自动开启 vad_filter=True；如需完全关闭 VAD，请将批处理大小设为 1"
            )
    else:
        if batch_size > 1:
            batch_warning = (
                f"当前 faster-whisper 版本不支持 BatchedInferencePipeline，"
                f"已自动回退为逐窗模式 (batch_size=1)"
            )
        runner = model
        run_kwargs = kwargs

    try:
        raw_segments, info = runner.transcribe(audio_input, **run_kwargs)
    except Exception as exc:
        if (
            actual_batch_size > 1
            and _is_no_clip_timestamps_error(exc)
        ):
            if not run_kwargs.get("vad_filter"):
                _set_batched_requires_vad(True)
                effective_vad = True
                run_kwargs = {**run_kwargs, "vad_filter": True}
                batch_warning = (
                    f"当前 faster-whisper 批处理模式 (batch_size={batch_size}) 需启用 Silero VAD 切分片段，"
                    "已自动开启 vad_filter=True；如需完全关闭 VAD，请将批处理大小设为 1"
                )
                try:
                    raw_segments, info = runner.transcribe(audio_input, **run_kwargs)
                except Exception as exc2:
                    if _is_no_clip_timestamps_error(exc2):
                        return [], None, actual_batch_size, batch_warning, effective_vad
                    raise
            else:
                return [], None, actual_batch_size, batch_warning, effective_vad
        else:
            raise

    segments: list[dict] = []
    for seg in raw_segments:
        text = (getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        start = max(0.0, float(getattr(seg, "start", 0.0)))
        end = max(start, float(getattr(seg, "end", start)))
        segments.append({"start": start, "end": end, "text": text})
    return segments, info, actual_batch_size, batch_warning, effective_vad


def transcribe_faster_whisper(
    audio_path: str,
    model_name: str = LOCAL_ASR_DEFAULT_MODEL,
    device: str = LOCAL_ASR_DEFAULT_DEVICE,
    compute_type: str = LOCAL_ASR_DEFAULT_COMPUTE_TYPE,
    language: str = LOCAL_ASR_DEFAULT_LANGUAGE,
    model_dir: str | None = None,
    vad_filter: bool = LOCAL_ASR_DEFAULT_VAD_FILTER,
    batch_size: int = LOCAL_ASR_DEFAULT_BATCH_SIZE,
    beam_size: int = LOCAL_ASR_DEFAULT_BEAM_SIZE,
    audio_input=None,
) -> tuple[str, list[dict], dict]:
    """用本地 faster-whisper 转写音频，返回 (纯文本, 真实时间戳分段, 元信息)。"""
    resolved_model = (model_name or "").strip() or LOCAL_ASR_DEFAULT_MODEL
    resolved_device = (device or "").strip() or LOCAL_ASR_DEFAULT_DEVICE
    resolved_compute = (compute_type or "").strip() or LOCAL_ASR_DEFAULT_COMPUTE_TYPE
    if resolved_compute.lower() == "auto":
        resolved_compute = "default"
    resolved_batch = parse_asr_batch_size(batch_size)
    resolved_beam = parse_asr_beam_size(beam_size)
    lang, initial_prompt = _resolve_whisper_language(language)

    actual_device = resolved_device
    actual_compute = resolved_compute
    actual_batch_size = 1
    actual_vad_filter = bool(vad_filter)
    fallback_warning = ""
    batch_warning = ""
    # 若已探测到新版 PyAV 不支持 metadata_errors，在获取推理锁前先在 CPU 解码
    current_audio = audio_input if audio_input is not None else (
        _decode_audio_with_pyav(audio_path) if _get_pyav_needs_manual_decode() else audio_path
    )

    def _run_with_model(target_model, target_device: str, target_compute: str):
        pipeline = (
            _get_whisper_batched_pipeline(
                target_model,
                resolved_model,
                target_device,
                target_compute,
                model_dir=model_dir,
            )
            if resolved_batch > 1
            else None
        )
        return _run_whisper_inference(
            target_model,
            current_audio,
            lang,
            vad_filter,
            initial_prompt,
            batch_size=resolved_batch,
            beam_size=resolved_beam,
            batched_pipeline=pipeline,
        )

    def _fallback_to_cpu(exc: Exception):
        nonlocal actual_device, actual_compute, fallback_warning
        _evict_whisper_model(resolved_model, resolved_device, resolved_compute, model_dir=model_dir)
        actual_device = "cpu"
        actual_compute = "float32" if resolved_compute == "float32" else "int8"
        fallback_warning = (
            f"检测到 CUDA 运行库缺失（{exc}），已自动回退到 CPU ({actual_compute}) 模式继续转写"
        )
        print(f"  ⚠ {fallback_warning}")
        cpu_model = _get_whisper_model(
            resolved_model,
            actual_device,
            actual_compute,
            model_dir=model_dir,
        )
        return _run_with_model(cpu_model, actual_device, actual_compute)

    retried_decode = False
    while True:
        need_manual_decode = False
        with _WHISPER_INFER_LOCK:
            try:
                model = _get_whisper_model(
                    resolved_model,
                    actual_device,
                    actual_compute,
                    model_dir=model_dir,
                )
                segments, info, actual_batch_size, batch_warning, actual_vad_filter = _run_with_model(
                    model, actual_device, actual_compute
                )
                break
            except Exception as e:
                if (
                    not retried_decode
                    and isinstance(current_audio, str)
                    and _is_pyav_metadata_errors(e)
                ):
                    # 标记后先释放推理锁，再在锁外做 PyAV 解码，避免阻塞 GPU 推理队列
                    _set_pyav_needs_manual_decode(True)
                    need_manual_decode = True
                elif _is_missing_cuda_lib_error(e):
                    if actual_device.lower() == "auto":
                        try:
                            segments, info, actual_batch_size, batch_warning, actual_vad_filter = _fallback_to_cpu(e)
                            break
                        except Exception as e2:
                            if (
                                not retried_decode
                                and isinstance(current_audio, str)
                                and _is_pyav_metadata_errors(e2)
                            ):
                                _set_pyav_needs_manual_decode(True)
                                need_manual_decode = True
                            else:
                                raise
                    else:
                        raise RuntimeError(_format_missing_cuda_error(e)) from e
                else:
                    raise
        if need_manual_decode:
            retried_decode = True
            current_audio = _decode_audio_with_pyav(audio_path)

    if batch_warning:
        print(f"  ⚠ {batch_warning}")

    txt = "\n".join(item["text"] for item in segments)
    meta = {
        "language": getattr(info, "language", None),
        "language_probability": getattr(info, "language_probability", None),
        "duration": getattr(info, "duration", None),
        "model": resolved_model,
        "device": actual_device,
        "compute_type": actual_compute,
        "vad_filter": actual_vad_filter,
        "batch_size": actual_batch_size,
        "beam_size": resolved_beam,
    }
    if fallback_warning:
        meta["fallback_warning"] = fallback_warning
    if batch_warning:
        meta["batch_fallback_warning"] = batch_warning
    return txt, segments, meta


# ═══════════════════════════════════════════════════════════════════════════════
# 字幕格式化
# ═══════════════════════════════════════════════════════════════════════════════


def body_to_srt(body: list[dict]) -> tuple[str, str]:
    """字幕 JSON body → SRT + 纯文本。使用原始时间戳。"""
    srt_lines = []
    txt_lines = []
    for idx, item in enumerate(body, 1):
        content = item.get("content", "")
        if not content:
            continue
        from_time = item.get("from", 0)
        to_time = item.get("to", from_time + 5)
        srt_lines.append(str(idx))
        srt_lines.append(f"{fmt_srt_time(from_time)} --> {fmt_srt_time(to_time)}")
        srt_lines.append(content)
        srt_lines.append("")
        txt_lines.append(content)
    return "\n".join(srt_lines), "\n".join(txt_lines)


def segments_to_srt(segments: list[dict]) -> tuple[str, str]:
    """带真实时间戳的分段列表 → SRT + 纯文本。"""
    srt_lines = []
    txt_lines = []
    idx = 0
    for seg in segments:
        text = (seg.get("text", "") or "").strip()
        if not text:
            continue
        start = max(0.0, float(seg.get("start", 0.0)))
        end = max(start, float(seg.get("end", start)))
        idx += 1
        srt_lines.append(str(idx))
        srt_lines.append(f"{fmt_srt_time(start)} --> {fmt_srt_time(end)}")
        srt_lines.append(text)
        srt_lines.append("")
        txt_lines.append(text)
    return "\n".join(srt_lines), "\n".join(txt_lines)


def asr_text_to_srt(text: str) -> tuple[str, str]:
    """ASR 纯文本 → SRT（无时间戳，按句分条，时间戳标注为估算）。"""
    # 按中文标点分句
    sentences = re.split(r"(?<=[。！？，、；：\n])", text.strip())
    # 合并过短的句子
    merged = []
    buf = ""
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        buf += s
        if len(buf) >= 15 or s.endswith(("\n", "。", "！", "？")):
            merged.append(buf)
            buf = ""
    if buf:
        merged.append(buf)

    srt_lines = []
    txt_lines = []
    for idx, line in enumerate(merged):
        if not line:
            continue
        # ASR 无真实时间戳，用估算值
        start = idx * 5
        end = start + max(3, len(line) // 4)  # 粗略按语速估算
        srt_lines.append(str(idx + 1))
        srt_lines.append(f"{fmt_srt_time(start)} --> {fmt_srt_time(end)}")
        srt_lines.append(line)
        srt_lines.append("")
        txt_lines.append(line)
    return "\n".join(srt_lines), "\n".join(txt_lines)


# ═══════════════════════════════════════════════════════════════════════════════
# 输出
# ═══════════════════════════════════════════════════════════════════════════════


def save_output(output_dir: str, bvid: str, title: str, page_num: int,
                srt_content: str, txt_content: str, metadata: dict,
                folder_prefix: str = ""):
    """保存字幕文件到输出目录。"""
    safe = safe_filename(title)
    if folder_prefix:
        safe = safe.strip(" .") or "untitled"
    folder = os.path.join(output_dir, f"{folder_prefix}{bvid}_p{page_num}_{safe}")
    os.makedirs(folder, exist_ok=True)

    with open(os.path.join(folder, "subtitle.srt"), "w", encoding="utf-8") as f:
        f.write(srt_content)
    with open(os.path.join(folder, "subtitle.txt"), "w", encoding="utf-8") as f:
        f.write(txt_content)
    with open(os.path.join(folder, "metadata.json"), "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    return folder


# ═══════════════════════════════════════════════════════════════════════════════
# 跨集 / 跨分P 预下载流水线
# ═══════════════════════════════════════════════════════════════════════════════


def _remove_quietly(path: str | None) -> None:
    if not path:
        return
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _cleanup_prepared_item(item, decode_sem: threading.Semaphore | None) -> None:
    if not isinstance(item, dict):
        return
    item.pop("predecoded_audio", None)
    item.pop("has_predecoded", None)
    if item.pop("_sem_acquired", False) and decode_sem is not None:
        decode_sem.release()
    _remove_quietly(item.get("audio_path"))


def _drain_pipeline_queue(q: queue.Queue, decode_sem: threading.Semaphore | None) -> None:
    while True:
        try:
            item = q.get_nowait()
        except queue.Empty:
            break
        if item is _PIPELINE_END:
            continue
        _cleanup_prepared_item(item, decode_sem)


def _run_prefetched_pipeline(
    producer_fn,
    consume_fn,
    prefetch: int = DEFAULT_PREFETCH,
    enable_predecode: bool = False,
    single_item: bool = False,
    on_prepared=None,
) -> None:
    """
    有界生产者-消费者流水线：
      - producer_fn(emit, stop_event) 在后台线程按序查询字幕并预下载音频；
      - enable_predecode=True 时，若探测到新版 PyAV 需手动解码，会在独立线程提前解码
        下一段音频（Semaphore(2) 限制内存中最多同时保留 2 段波形：1 段推理中 + 1 段待推理）；
      - consume_fn(item) 在当前线程按原顺序执行 GPU ASR / 落盘 / 清理临时文件。
    """
    resolved_prefetch = parse_prefetch(prefetch)
    if resolved_prefetch <= 0 or single_item:
        stop_event = threading.Event()

        def _inline_emit(item: dict) -> bool:
            if stop_event.is_set():
                _cleanup_prepared_item(item, None)
                return False
            try:
                consume_fn(item)
            finally:
                _cleanup_prepared_item(item, None)
            return True

        producer_fn(_inline_emit, stop_event)
        return

    stop_event = threading.Event()
    use_predecode = bool(enable_predecode)
    decode_sem = threading.Semaphore(2) if use_predecode else None
    download_q: queue.Queue = queue.Queue(
        maxsize=max(1, resolved_prefetch - 1) if use_predecode else resolved_prefetch
    )
    ready_q: queue.Queue = queue.Queue(maxsize=1) if use_predecode else download_q

    def _put_item(q: queue.Queue, item) -> bool:
        while not stop_event.is_set():
            try:
                q.put(item, timeout=0.05)
                return True
            except queue.Full:
                continue
        return False

    def _get_item(q: queue.Queue):
        while not stop_event.is_set():
            try:
                return True, q.get(timeout=0.05)
            except queue.Empty:
                continue
        return False, None

    def _emit(item: dict) -> bool:
        if stop_event.is_set():
            _cleanup_prepared_item(item, None)
            return False
        if on_prepared is not None:
            try:
                on_prepared(item)
            except Exception:
                pass
        if not _put_item(download_q, item):
            _cleanup_prepared_item(item, None)
            return False
        return True

    def _producer_worker() -> None:
        _DOWNLOAD_UI_STATE.suppress_progress = True
        try:
            producer_fn(_emit, stop_event)
        except Exception as exc:
            _put_item(download_q, {"_fatal_error": exc})
        finally:
            _DOWNLOAD_UI_STATE.suppress_progress = False
            _put_item(download_q, _PIPELINE_END)

    def _predecode_worker() -> None:
        try:
            while not stop_event.is_set():
                ok, item = _get_item(download_q)
                if not ok or item is _PIPELINE_END:
                    break
                if isinstance(item, dict) and "_fatal_error" not in item:
                    audio_path = item.get("audio_path")
                    if (
                        audio_path
                        and item.get("needs_predecode")
                        and _get_pyav_needs_manual_decode()
                    ):
                        acquired = False
                        while not stop_event.is_set():
                            if decode_sem.acquire(timeout=0.05):
                                acquired = True
                                break
                        if not acquired:
                            _cleanup_prepared_item(item, None)
                            break
                        try:
                            item["predecoded_audio"] = _decode_audio_with_pyav(audio_path)
                            item["has_predecoded"] = True
                            item["_sem_acquired"] = True
                        except Exception as dec_exc:
                            item["decode_error"] = dec_exc
                            decode_sem.release()
                if not _put_item(ready_q, item):
                    _cleanup_prepared_item(item, decode_sem)
                    break
        finally:
            _put_item(ready_q, _PIPELINE_END)

    threads = [threading.Thread(target=_producer_worker, daemon=True)]
    if use_predecode:
        threads.append(threading.Thread(target=_predecode_worker, daemon=True))
    for t in threads:
        t.start()

    try:
        while True:
            ok, item = _get_item(ready_q)
            if not ok or item is _PIPELINE_END:
                break
            if isinstance(item, dict) and "_fatal_error" in item:
                raise item["_fatal_error"]
            try:
                consume_fn(item)
            finally:
                _cleanup_prepared_item(item, decode_sem)
    finally:
        stop_event.set()
        _drain_pipeline_queue(ready_q, decode_sem)
        if ready_q is not download_q:
            _drain_pipeline_queue(download_q, decode_sem)
        for t in threads:
            t.join(timeout=5.0)


def _should_enable_predecode(asr_provider: str, asr_key: str) -> bool:
    provider = (asr_provider or DEFAULT_ASR_PROVIDER).strip().lower()
    if provider == "faster-whisper":
        return True
    if provider == "auto" and not (asr_key or "").strip():
        return True
    return False


def _prepare_page_task(
    bvid: str,
    info: dict,
    p: dict,
    output_dir: str,
    asr_key: str = "",
    asr_model: str = "",
    asr_provider: str = DEFAULT_ASR_PROVIDER,
    use_ytdlp: bool = False,
    ssl_verify: bool = True,
    proxy: str | None = None,
    cache: Cache | None = None,
    cache_lock: threading.Lock | None = None,
    cache_validator=None,
    subtitle_downloader=None,
    temp_prefix: str = "",
    ep_pos: int | None = None,
    ep_index: int | None = None,
    config_error_cls: type[Exception] = RuntimeError,
) -> dict:
    """准备单个分P的字幕或临时音频（线程安全，供串行与预下载流水线复用）。"""
    cid = p["cid"]
    page_num = p["page"]
    part_title = p["part"] or info["title"]
    logs: list[str] = [f"── 第 {page_num}P: {part_title[:40]} (cid={cid}) ──"]

    if cache is not None:
        if cache_lock is not None:
            with cache_lock:
                cached = cache.get(bvid, cid)
        else:
            cached = cache.get(bvid, cid)
        if cached:
            valid = (
                cache_validator(cached)
                if cache_validator is not None
                else bool(cached.get("output_dir") and os.path.isdir(cached["output_dir"]))
            )
            if valid:
                logs.append("[缓存命中] 直接使用")
                return {
                    "kind": "cached",
                    "bvid": bvid,
                    "info": info,
                    "p": p,
                    "cid": cid,
                    "page_num": page_num,
                    "part_title": part_title,
                    "cached": cached,
                    "logs": logs,
                    "timing": {},
                    "prep_elapsed": 0.0,
                    "ep_pos": ep_pos,
                    "ep_index": ep_index,
                }

    prep_t0 = time.perf_counter()
    timing: dict[str, float] = {}
    logs.append("[2/5] 检测字幕...")
    subs = fetch_subtitle_list(bvid, cid, ssl_verify=ssl_verify, proxy=proxy)
    target = find_best_subtitle(subs)

    if target and target.get("subtitle_url"):
        lang = target.get("lan_doc", target.get("lan", "未知"))
        logs.append(f"  发现字幕 ({lang})，直接提取")
        sub_t0 = time.perf_counter()
        dl_sub = subtitle_downloader if subtitle_downloader is not None else download_subtitle_json
        txt, body = dl_sub(target["subtitle_url"], ssl_verify=ssl_verify)
        srt, _ = body_to_srt(body)
        sub_elapsed = time.perf_counter() - sub_t0
        timing["subtitle_seconds"] = round(sub_elapsed, 2)
        logs.append(f"  字幕下载完成 ({fmt_elapsed(sub_elapsed)})")
        return {
            "kind": "subtitle",
            "bvid": bvid,
            "info": info,
            "p": p,
            "cid": cid,
            "page_num": page_num,
            "part_title": part_title,
            "txt": txt,
            "srt": srt,
            "source": "bilibili_subtitle",
            "subtitle_lang": lang,
            "timestamp_mode": "exact",
            "logs": logs,
            "timing": timing,
            "prep_elapsed": time.perf_counter() - prep_t0,
            "ep_pos": ep_pos,
            "ep_index": ep_index,
        }

    # 无字幕 → 先校验 ASR 可用性，再下载音频避免白下
    try:
        provider = resolve_asr_provider(asr_provider, asr_key)
    except RuntimeError as e:
        raise config_error_cls(str(e)) from e
    resolved_model = (asr_model or "").strip() or default_asr_model_for_provider(provider)
    if provider == "siliconflow" and not (asr_key or "").strip():
        raise config_error_cls(
            "已选择硅基流动 ASR，但未提供 API Key。请设置环境变量 "
            "SILICONFLOW_API_KEY 或传参 --asr-key"
        )
    if provider == "faster-whisper" and not check_faster_whisper():
        raise config_error_cls(
            "未安装 faster-whisper，请先执行: pip install faster-whisper"
        )

    logs.append("  无可用字幕，下载音频...")
    audio_path = os.path.join(output_dir, ".temp", f"{temp_prefix}{bvid}_p{page_num}.m4a")
    os.makedirs(os.path.dirname(audio_path), exist_ok=True)
    mode_label = "yt-dlp" if use_ytdlp else "直链"
    logs.append(f"[3/5] 下载音频（{mode_label}）...")
    dl_t0 = time.perf_counter()
    try:
        if use_ytdlp:
            download_audio_ytdlp(bvid, audio_path, proxy)
        else:
            audio_info = fetch_audio_url(bvid, cid, ssl_verify=ssl_verify, proxy=proxy)
            if not audio_info:
                raise RuntimeError("无法获取 DASH 音频流，请尝试 --use-yt-dlp")
            download_audio_direct(audio_info["url"], audio_path, ssl_verify=ssl_verify, proxy=proxy)
    except Exception:
        _remove_quietly(audio_path)
        raise

    dl_elapsed = time.perf_counter() - dl_t0
    timing["download_seconds"] = round(dl_elapsed, 2)
    size_mb = os.path.getsize(audio_path) / 1024 / 1024
    logs.append(f"  完成: {size_mb:.1f}MB ({fmt_elapsed(dl_elapsed)})")
    return {
        "kind": "asr",
        "bvid": bvid,
        "info": info,
        "p": p,
        "cid": cid,
        "page_num": page_num,
        "part_title": part_title,
        "provider": provider,
        "resolved_model": resolved_model,
        "audio_path": audio_path,
        "size_mb": size_mb,
        "dl_elapsed": dl_elapsed,
        "needs_predecode": provider == "faster-whisper",
        "logs": logs,
        "timing": timing,
        "prep_elapsed": time.perf_counter() - prep_t0,
        "ep_pos": ep_pos,
        "ep_index": ep_index,
    }


def _run_asr_for_prepared_task(
    task: dict,
    asr_key: str = "",
    asr_device: str = LOCAL_ASR_DEFAULT_DEVICE,
    asr_compute_type: str = LOCAL_ASR_DEFAULT_COMPUTE_TYPE,
    asr_language: str = LOCAL_ASR_DEFAULT_LANGUAGE,
    asr_model_dir: str | None = None,
    asr_vad_filter: bool = LOCAL_ASR_DEFAULT_VAD_FILTER,
    asr_batch_size: int = LOCAL_ASR_DEFAULT_BATCH_SIZE,
    asr_beam_size: int = LOCAL_ASR_DEFAULT_BEAM_SIZE,
    proxy: str | None = None,
    ssl_verify: bool = True,
) -> tuple[str, str, str, str, str, dict, float, list[str]]:
    """对已下载好的音频任务执行 ASR，返回 (txt, srt, source, subtitle_lang, timestamp_mode, extra_meta, elapsed, logs)。"""
    provider = task["provider"]
    resolved_model = task["resolved_model"]
    audio_path = task["audio_path"]
    logs: list[str] = [f"[4/5] ASR 语音转文字 ({provider}: {resolved_model})..."]
    asr_t0 = time.perf_counter()

    if provider == "faster-whisper":
        if task.get("decode_error") is not None:
            raise task["decode_error"]
        fw_kwargs: dict = {
            "model_name": resolved_model,
            "device": asr_device,
            "compute_type": asr_compute_type,
            "language": asr_language,
            "model_dir": asr_model_dir,
            "vad_filter": asr_vad_filter,
        }
        resolved_batch = parse_asr_batch_size(asr_batch_size)
        resolved_beam = parse_asr_beam_size(asr_beam_size)
        fw_kwargs["batch_size"] = resolved_batch
        fw_kwargs["beam_size"] = resolved_beam
        if task.get("has_predecoded"):
            fw_kwargs["audio_input"] = task["predecoded_audio"]
        txt, segments, whisper_meta = transcribe_faster_whisper(audio_path, **fw_kwargs)
        srt, _ = segments_to_srt(segments)
        source = "asr_faster_whisper"
        if whisper_meta.get("fallback_warning"):
            logs.append(f"⚠ {whisper_meta['fallback_warning']}")
        if whisper_meta.get("batch_fallback_warning"):
            logs.append(f"⚠ {whisper_meta['batch_fallback_warning']}")
        detected_lang = whisper_meta.get("language")
        lang_suffix = f", {detected_lang}" if detected_lang else ""
        actual_batch = whisper_meta.get("batch_size")
        batch_suffix = f", batch={actual_batch}" if actual_batch and actual_batch > 1 else ""
        subtitle_lang = f"faster-whisper ({resolved_model}{lang_suffix}{batch_suffix})"
        timestamp_mode = "exact"
        extra_meta: dict = {
            "asr_model": resolved_model,
            "asr_language": detected_lang,
        }
        if actual_batch and actual_batch > 1:
            extra_meta["asr_batch_size"] = actual_batch
    else:
        txt, _ = transcribe_siliconflow(
            audio_path,
            asr_key,
            resolved_model,
            proxy=proxy,
            ssl_verify=ssl_verify,
        )
        srt, _ = asr_text_to_srt(txt)
        source = "asr_siliconflow"
        subtitle_lang = f"ASR ({resolved_model})"
        timestamp_mode = "estimated"
        extra_meta = {"asr_model": resolved_model}

    asr_elapsed = time.perf_counter() - asr_t0
    logs.append(f"ASR 转写完成 ({fmt_elapsed(asr_elapsed)})")
    return txt, srt, source, subtitle_lang, timestamp_mode, extra_meta, asr_elapsed, logs


# ═══════════════════════════════════════════════════════════════════════════════
# 主流程
# ═══════════════════════════════════════════════════════════════════════════════


def _extract_subtitle_detailed(
    bvid: str,
    output_dir: str = "./output",
    page: int | str = 1,
    asr_key: str = "",
    asr_model: str = "",
    asr_provider: str = DEFAULT_ASR_PROVIDER,
    asr_device: str = LOCAL_ASR_DEFAULT_DEVICE,
    asr_compute_type: str = LOCAL_ASR_DEFAULT_COMPUTE_TYPE,
    asr_language: str = LOCAL_ASR_DEFAULT_LANGUAGE,
    asr_model_dir: str | None = None,
    asr_vad_filter: bool = LOCAL_ASR_DEFAULT_VAD_FILTER,
    asr_batch_size: int = LOCAL_ASR_DEFAULT_BATCH_SIZE,
    asr_beam_size: int = LOCAL_ASR_DEFAULT_BEAM_SIZE,
    prefetch: int = DEFAULT_PREFETCH,
    proxy: str | None = None,
    use_ytdlp: bool = False,
    ssl_verify: bool = True,
    cache: Cache | None = None,
    folder_prefix: str = "",
    season_meta: dict | None = None,
    info_override: dict | None = None,
) -> dict:
    """内部单视频提取实现，返回结构化结果列表供 extract_subtitle 与 extract_season 复用。"""
    # ── 1. 获取视频信息 ──
    run_t0 = time.perf_counter()
    if info_override is not None:
        info = info_override
        info_elapsed = 0.0
    else:
        print(f"[1/5] 获取视频信息...")
        info = fetch_video_info(bvid, ssl_verify=ssl_verify, proxy=proxy)
        info_elapsed = time.perf_counter() - run_t0
    print(f"  标题: {info['title'][:60]}")
    print(f"  UP主: {info['author']}  |  分P数: {len(info['pages'])}  |  耗时: {fmt_elapsed(info_elapsed)}")

    # 确定要处理的页码
    if page == "all":
        pages = info["pages"]
    else:
        page_num = int(page)
        if page_num < 1 or page_num > len(info["pages"]):
            raise ValueError(f"页码 {page_num} 超出范围 (1-{len(info['pages'])})")
        pages = [info["pages"][page_num - 1]]

    results = []
    cached_count = 0
    is_single = len(pages) <= 1

    def _produce(emit, stop_event):
        for p in pages:
            if stop_event.is_set():
                break
            task = _prepare_page_task(
                bvid=bvid,
                info=info,
                p=p,
                output_dir=output_dir,
                asr_key=asr_key,
                asr_model=asr_model,
                asr_provider=asr_provider,
                use_ytdlp=use_ytdlp,
                ssl_verify=ssl_verify,
                proxy=proxy,
                cache=cache,
                temp_prefix=folder_prefix,
            )
            if not emit(task):
                break

    def _on_prepared(task: dict):
        if task.get("kind") == "asr":
            sys.stdout.write(
                f"  ↓ [预下载] {task['bvid']} P{task['page_num']}: "
                f"{task['size_mb']:.1f}MB ({fmt_elapsed(task['dl_elapsed'])})\n"
            )
            sys.stdout.flush()

    def _consume(task: dict):
        nonlocal cached_count
        print()
        for line in task["logs"]:
            print(line)
        if task["kind"] == "cached":
            cached_count += 1
            results.append((task["cached"], task["p"]))
            return

        consume_t0 = time.perf_counter()
        timing = dict(task["timing"])
        extra_meta: dict = {}
        if task["kind"] == "subtitle":
            txt = task["txt"]
            srt = task["srt"]
            source = task["source"]
            timestamp_mode = task["timestamp_mode"]
        else:
            txt, srt, source, _sub_lang, timestamp_mode, extra_meta, asr_elapsed, asr_logs = (
                _run_asr_for_prepared_task(
                    task,
                    asr_key=asr_key,
                    asr_device=asr_device,
                    asr_compute_type=asr_compute_type,
                    asr_language=asr_language,
                    asr_model_dir=asr_model_dir,
                    asr_vad_filter=asr_vad_filter,
                    asr_batch_size=asr_batch_size,
                    asr_beam_size=asr_beam_size,
                    proxy=proxy,
                    ssl_verify=ssl_verify,
                )
            )
            for line in asr_logs:
                print(line)
            timing["asr_seconds"] = round(asr_elapsed, 2)

        page_elapsed = round(task["prep_elapsed"] + (time.perf_counter() - consume_t0), 2)
        timing["total_seconds"] = page_elapsed
        print(f"[5/5] 保存字幕...")
        metadata = {
            "bvid": bvid,
            "aid": info["aid"],
            "title": info["title"],
            "author": info["author"],
            "page": task["page_num"],
            "part": task["part_title"],
            "cid": task["cid"],
            "duration": task["p"].get("duration", 0),
            "source": source,
            "timestamp_mode": timestamp_mode,
            "elapsed_seconds": page_elapsed,
            "timing": timing,
            "extractor_version": __version__,
            **extra_meta,
        }
        if season_meta:
            metadata["season"] = dict(season_meta)
        out = save_output(
            output_dir,
            bvid,
            task["part_title"],
            task["page_num"],
            srt,
            txt,
            metadata,
            folder_prefix=folder_prefix,
        )
        metadata["output_dir"] = out
        if cache:
            cache.set(bvid, task["cid"], dict(metadata))
        results.append((metadata, task["p"]))
        print(f"  ✓ 保存到: {out} (耗时 {fmt_elapsed(page_elapsed)})")

    _run_prefetched_pipeline(
        producer_fn=_produce,
        consume_fn=_consume,
        prefetch=prefetch,
        enable_predecode=_should_enable_predecode(asr_provider, asr_key),
        single_item=is_single,
        on_prepared=_on_prepared if not is_single else None,
    )

    run_elapsed = round(time.perf_counter() - run_t0, 2)
    return {
        "info": info,
        "results": results,
        "cached_count": cached_count,
        "elapsed_seconds": run_elapsed,
        "output_dir": output_dir,
    }


def extract_subtitle(
    bvid: str,
    output_dir: str = "./output",
    page: int | str = 1,
    asr_key: str = "",
    asr_model: str = "",
    asr_provider: str = DEFAULT_ASR_PROVIDER,
    asr_device: str = LOCAL_ASR_DEFAULT_DEVICE,
    asr_compute_type: str = LOCAL_ASR_DEFAULT_COMPUTE_TYPE,
    asr_language: str = LOCAL_ASR_DEFAULT_LANGUAGE,
    asr_model_dir: str | None = None,
    asr_vad_filter: bool = LOCAL_ASR_DEFAULT_VAD_FILTER,
    asr_batch_size: int = LOCAL_ASR_DEFAULT_BATCH_SIZE,
    asr_beam_size: int = LOCAL_ASR_DEFAULT_BEAM_SIZE,
    prefetch: int = DEFAULT_PREFETCH,
    proxy: str | None = None,
    use_ytdlp: bool = False,
    ssl_verify: bool = True,
    cache: Cache | None = None,
    folder_prefix: str = "",
    season_meta: dict | None = None,
    info_override: dict | None = None,
) -> str:
    """
    从 B站视频提取字幕。

    返回输出目录路径。

    参数:
        bvid: BV 号
        output_dir: 输出根目录
        page: 分P页码（1-based），或 "all" 提取所有分P
        asr_key: 硅基流动 API Key（云端 ASR 需要）
        asr_model: ASR 模型名（留空时按引擎取默认模型）
        asr_provider: ASR 引擎（"auto" | "siliconflow" | "faster-whisper"）
        asr_device: 本地 ASR 设备（"auto" | "cpu" | "cuda"）
        asr_compute_type: 本地 ASR 计算精度（如 "default" / "int8" / "float16"）
        asr_language: 本地 ASR 语言（"auto" 自动检测，或 "zh" / "en" / "ja" 等）
        asr_model_dir: 本地 ASR 模型缓存目录（留空用 Hugging Face 默认缓存）
        asr_vad_filter: 本地 ASR 是否启用 Silero VAD 过滤静音段
        asr_batch_size: 本地 ASR 批处理大小（1=逐窗默认，>1 启用 BatchedInferencePipeline）
        asr_beam_size: 本地 ASR beam_size（1-10，默认 5）
        prefetch: 多分P/合集预下载队列长度（0=关闭并行，默认 2）
        proxy: HTTP 代理地址（所有下载与 API 请求均生效，不再仅限 yt-dlp）
        use_ytdlp: 强制使用 yt-dlp 下载音频
        ssl_verify: 是否验证 SSL 证书
        cache: 缓存实例
        folder_prefix: 子目录名前缀（合集模式用于保留序号）
        season_meta: 所属合集元信息（写入 metadata.json）
        info_override: 已查询的视频元信息（避免重复请求）
    """
    outcome = _extract_subtitle_detailed(
        bvid=bvid,
        output_dir=output_dir,
        page=page,
        asr_key=asr_key,
        asr_model=asr_model,
        asr_provider=asr_provider,
        asr_device=asr_device,
        asr_compute_type=asr_compute_type,
        asr_language=asr_language,
        asr_model_dir=asr_model_dir,
        asr_vad_filter=asr_vad_filter,
        asr_batch_size=asr_batch_size,
        asr_beam_size=asr_beam_size,
        prefetch=prefetch,
        proxy=proxy,
        use_ytdlp=use_ytdlp,
        ssl_verify=ssl_verify,
        cache=cache,
        folder_prefix=folder_prefix,
        season_meta=season_meta,
        info_override=info_override,
    )
    results = outcome["results"]
    print(f"\n{'='*50}")
    print(f"完成! 共处理 {len(results)} 个分P，总耗时 {fmt_elapsed(outcome['elapsed_seconds'])}")
    for meta, _ in results:
        print(f"  {meta['output_dir']}")
    return output_dir


def extract_season(
    bvid: str,
    output_dir: str = "./output",
    episodes: str | list[int] = "all",
    section: str = "",
    page: int | str = 1,
    asr_key: str = "",
    asr_model: str = "",
    asr_provider: str = DEFAULT_ASR_PROVIDER,
    asr_device: str = LOCAL_ASR_DEFAULT_DEVICE,
    asr_compute_type: str = LOCAL_ASR_DEFAULT_COMPUTE_TYPE,
    asr_language: str = LOCAL_ASR_DEFAULT_LANGUAGE,
    asr_model_dir: str | None = None,
    asr_vad_filter: bool = LOCAL_ASR_DEFAULT_VAD_FILTER,
    asr_batch_size: int = LOCAL_ASR_DEFAULT_BATCH_SIZE,
    asr_beam_size: int = LOCAL_ASR_DEFAULT_BEAM_SIZE,
    prefetch: int = DEFAULT_PREFETCH,
    proxy: str | None = None,
    use_ytdlp: bool = False,
    ssl_verify: bool = True,
    cache: Cache | None = None,
    request_delay: float = 0.4,
) -> dict:
    """
    提取视频所属合集（ugc_season）中的字幕。

    支持下载与 ASR 并行流水线（prefetch > 0）。
    单集失败会记录原因并继续处理剩余集数，结束时写出 season_manifest.json。
    """
    run_t0 = time.perf_counter()
    print("[0/5] 获取视频与合集信息...")
    seed_info = fetch_video_info(bvid, ssl_verify=ssl_verify, proxy=proxy)
    season = seed_info.get("season")
    if not season:
        raise ValueError(
            f"视频 {bvid} 不属于任何合集（ugc_season 为空），请移除 --season 按单视频/分P提取"
        )

    all_episodes = season["episodes"]
    if section:
        filtered = [ep for ep in all_episodes if ep["section_title"] == section]
        if not filtered:
            available = "、".join(s["title"] for s in season["sections"])
            raise ValueError(f"未找到分栏「{section}」（可选: {available}）")
        pool = filtered
    else:
        pool = all_episodes

    if isinstance(episodes, list):
        wanted_set = set(episodes)
        selected = [ep for ep in pool if ep["index"] in wanted_set]
        if not selected:
            raise ValueError("未匹配到任何可提取的合集视频")
    else:
        picks = parse_episode_selection(episodes, len(pool))
        selected = [pool[i - 1] for i in picks]

    page_mode: int | str = "all" if str(page).strip().lower() == "all" else int(page)
    if page_mode != "all" and page_mode < 1:
        raise ValueError(f"无效的分P参数: {page}")

    sdir_name = season_folder_name(season["title"], season["id"])
    season_dir = os.path.join(output_dir, sdir_name)
    os.makedirs(season_dir, exist_ok=True)
    pad_width = max(2, len(str(season["episode_count"])))
    delay = max(0.0, float(request_delay or 0.0))

    print(
        f"  合集: {season['title']} (id={season['id']})  |  "
        f"总集数: {season['episode_count']}  |  本次提取: {len(selected)}  |  "
        f"预下载队列: {parse_prefetch(prefetch)}"
    )

    manifest_episodes: list[dict] = []
    succeeded = 0
    cached_total = 0
    failed = 0
    is_single = len(selected) <= 1 and page_mode != "all"
    ep_states: dict[int, dict] = {}
    failed_eps: set[int] = set()
    started_eps: set[int] = set()

    def _finalize_episode(pos: int, ep: dict):
        nonlocal succeeded, cached_total, failed
        st = ep_states.setdefault(
            pos,
            {"results": [], "cached_count": 0, "error": ""},
        )
        if pos in failed_eps:
            failed += 1
            manifest_episodes.append({
                "index": ep["index"],
                "bvid": ep["bvid"],
                "title": ep["title"],
                "section_title": ep["section_title"],
                "status": "failed",
                "error": st["error"],
                "page_count": 0,
                "folders": [],
            })
            return
        ep_results = st["results"]
        ep_cached = st["cached_count"]
        all_cached = bool(ep_results) and ep_cached == len(ep_results)
        if all_cached:
            status = "cached"
            cached_total += 1
        else:
            status = "ok"
            succeeded += 1
        rel_folders = []
        for meta, _ in ep_results:
            out_path = meta.get("output_dir", "")
            try:
                rel_folders.append(os.path.relpath(out_path, output_dir).replace("\\", "/"))
            except ValueError:
                rel_folders.append(os.path.basename(out_path))
        ep_elapsed = round(sum(float(m.get("elapsed_seconds") or 0.0) for m, _ in ep_results), 2)
        manifest_episodes.append({
            "index": ep["index"],
            "bvid": ep["bvid"],
            "title": ep["title"],
            "section_title": ep["section_title"],
            "status": status,
            "page_count": len(ep_results),
            "folders": rel_folders,
            "elapsed_seconds": ep_elapsed,
        })

    def _produce(emit, stop_event):
        prev_hit_cache = True
        for pos, ep in enumerate(selected):
            if stop_event.is_set():
                break
            if pos > 0 and delay > 0 and not prev_hit_cache:
                if stop_event.wait(delay):
                    break

            ep_bvid = ep["bvid"]
            ep_prefix = f"{ep['index']:0{pad_width}d}_"
            season_meta = {
                "id": season["id"],
                "title": season["title"],
                "index": ep["index"],
                "episode_count": season["episode_count"],
                "section_title": ep["section_title"],
            }
            try:
                if ep_bvid == bvid:
                    ep_info = seed_info
                    info_elapsed = 0.0
                else:
                    t_info = time.perf_counter()
                    ep_info = fetch_video_info(ep_bvid, ssl_verify=ssl_verify, proxy=proxy)
                    info_elapsed = time.perf_counter() - t_info
                if page_mode == "all":
                    ep_pages = ep_info["pages"]
                else:
                    page_num = int(page_mode)
                    if page_num < 1 or page_num > len(ep_info["pages"]):
                        raise ValueError(f"页码 {page_num} 超出范围 (1-{len(ep_info['pages'])})")
                    ep_pages = [ep_info["pages"][page_num - 1]]
                if not ep_pages:
                    raise RuntimeError("该视频没有任何分P")
            except Exception as exc:
                prev_hit_cache = False
                if not emit({
                    "kind": "ep_error",
                    "ep_pos": pos,
                    "ep": ep,
                    "error": str(exc),
                }):
                    break
                continue

            ep_all_cached = True
            for ord_idx, p in enumerate(ep_pages):
                if stop_event.is_set():
                    break
                try:
                    task = _prepare_page_task(
                        bvid=ep_bvid,
                        info=ep_info,
                        p=p,
                        output_dir=season_dir,
                        asr_key=asr_key,
                        asr_model=asr_model,
                        asr_provider=asr_provider,
                        use_ytdlp=use_ytdlp,
                        ssl_verify=ssl_verify,
                        proxy=proxy,
                        cache=cache,
                        temp_prefix=ep_prefix,
                        ep_pos=pos,
                        ep_index=ep["index"],
                    )
                except Exception as exc:
                    prev_hit_cache = False
                    if not emit({
                        "kind": "ep_error",
                        "ep_pos": pos,
                        "ep": ep,
                        "error": str(exc),
                    }):
                        return
                    ep_all_cached = False
                    break

                if task["kind"] != "cached":
                    ep_all_cached = False
                task["ep"] = ep
                task["ep_prefix"] = ep_prefix
                task["season_meta"] = season_meta
                task["info_elapsed"] = info_elapsed if ord_idx == 0 else 0.0
                task["is_last_page"] = (ord_idx == len(ep_pages) - 1)
                if not emit(task):
                    return
            prev_hit_cache = ep_all_cached

    def _on_prepared(task: dict):
        if task.get("kind") == "asr":
            sys.stdout.write(
                f"  ↓ [预下载] #{task['ep_index']} {task['bvid']} P{task['page_num']}: "
                f"{task['size_mb']:.1f}MB ({fmt_elapsed(task['dl_elapsed'])})\n"
            )
            sys.stdout.flush()

    def _consume(task: dict):
        pos = task["ep_pos"]
        ep = task["ep"]
        if pos in failed_eps:
            return
        if pos not in started_eps:
            started_eps.add(pos)
            ep_states[pos] = {"results": [], "cached_count": 0, "error": ""}
            print(f"\n{'='*50}")
            print(f"[合集 {pos + 1}/{len(selected)}] #{ep['index']} {ep['bvid']} · {ep['title'][:50]}")

        if task["kind"] == "ep_error":
            failed_eps.add(pos)
            ep_states[pos]["error"] = task["error"]
            print(f"  ✗ 本集提取失败（已跳过继续）: {task['error']}")
            _finalize_episode(pos, ep)
            return

        ep_info = task["info"]
        st = ep_states[pos]
        try:
            for line in task["logs"]:
                print(line)
            if task["kind"] == "cached":
                st["cached_count"] += 1
                st["results"].append((task["cached"], task["p"]))
            else:
                consume_t0 = time.perf_counter()
                timing = dict(task["timing"])
                extra_meta: dict = {}
                if task["kind"] == "subtitle":
                    txt = task["txt"]
                    srt = task["srt"]
                    source = task["source"]
                    timestamp_mode = task["timestamp_mode"]
                else:
                    txt, srt, source, _sub_lang, timestamp_mode, extra_meta, asr_elapsed, asr_logs = (
                        _run_asr_for_prepared_task(
                            task,
                            asr_key=asr_key,
                            asr_device=asr_device,
                            asr_compute_type=asr_compute_type,
                            asr_language=asr_language,
                            asr_model_dir=asr_model_dir,
                            asr_vad_filter=asr_vad_filter,
                            asr_batch_size=asr_batch_size,
                            asr_beam_size=asr_beam_size,
                            proxy=proxy,
                            ssl_verify=ssl_verify,
                        )
                    )
                    for line in asr_logs:
                        print(line)
                    timing["asr_seconds"] = round(asr_elapsed, 2)

                page_elapsed = round(task["prep_elapsed"] + (time.perf_counter() - consume_t0), 2)
                timing["total_seconds"] = page_elapsed
                print("[5/5] 保存字幕...")
                metadata = {
                    "bvid": task["bvid"],
                    "aid": ep_info["aid"],
                    "title": ep_info["title"],
                    "author": ep_info["author"],
                    "page": task["page_num"],
                    "part": task["part_title"],
                    "cid": task["cid"],
                    "duration": task["p"].get("duration", 0),
                    "source": source,
                    "timestamp_mode": timestamp_mode,
                    "elapsed_seconds": page_elapsed,
                    "timing": timing,
                    "extractor_version": __version__,
                    **extra_meta,
                    "season": dict(task["season_meta"]),
                }
                out = save_output(
                    season_dir,
                    task["bvid"],
                    task["part_title"],
                    task["page_num"],
                    srt,
                    txt,
                    metadata,
                    folder_prefix=task["ep_prefix"],
                )
                metadata["output_dir"] = out
                if cache:
                    cache.set(task["bvid"], task["cid"], dict(metadata))
                st["results"].append((metadata, task["p"]))
                print(f"  ✓ 保存到: {out} (耗时 {fmt_elapsed(page_elapsed)})")
        except Exception as exc:
            failed_eps.add(pos)
            st["error"] = str(exc)
            print(f"  ✗ 本集提取失败（已跳过继续）: {exc}")
            _finalize_episode(pos, ep)
            return

        if task.get("is_last_page"):
            _finalize_episode(pos, ep)

    _run_prefetched_pipeline(
        producer_fn=_produce,
        consume_fn=_consume,
        prefetch=prefetch,
        enable_predecode=_should_enable_predecode(asr_provider, asr_key),
        single_item=is_single,
        on_prepared=_on_prepared if not is_single else None,
    )

    total_elapsed = round(time.perf_counter() - run_t0, 2)
    manifest = {
        "season_id": season["id"],
        "season_title": season["title"],
        "seed_bvid": bvid,
        "section": section or None,
        "page_mode": page_mode,
        "episode_count": season["episode_count"],
        "selected_count": len(selected),
        "succeeded": succeeded,
        "cached": cached_total,
        "failed": failed,
        "elapsed_seconds": total_elapsed,
        "extractor_version": __version__,
        "episodes": manifest_episodes,
    }
    manifest_path = os.path.join(season_dir, "season_manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(f"\n{'='*50}")
    print(
        f"合集处理完成: {season['title']} | 成功 {succeeded} · 缓存命中 {cached_total} · 失败 {failed} "
        f"| 总耗时 {fmt_elapsed(total_elapsed)}"
    )
    print(f"清单文件: {manifest_path}")
    if failed:
        print("失败清单:")
        for item in manifest_episodes:
            if item["status"] == "failed":
                print(f"  #{item['index']} {item['bvid']} ({item['title'][:30]}): {item.get('error', '')}")
    return manifest


# ═══════════════════════════════════════════════════════════════════════════════
# CLI
# ═══════════════════════════════════════════════════════════════════════════════


def main():
    parser = argparse.ArgumentParser(
        prog="bili-subtitle-extractor",
        description=f"B站字幕提取工具 v{__version__} — 输入 BV 号，自动下载字幕",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s BV1xxXXxxXx
  %(prog)s BV1xxXXxxXx --page 2
  %(prog)s BV1xxXXxxXx --page all
  %(prog)s BV1xxXXxxXx --season
  %(prog)s BV1xxXXxxXx --season --episodes 1-5,8
  %(prog)s BV1xxXXxxXx --output-dir ./我的字幕
  %(prog)s BV1xxXXxxXx --asr-provider faster-whisper --asr-model small
  %(prog)s BV1xxXXxxXx --use-yt-dlp --proxy http://127.0.0.1:7890

环境变量:
  SILICONFLOW_API_KEY    硅基流动 API 密钥（云端 ASR 需要）
  BILI_ASR_MODEL_DIR     本地 faster-whisper 模型缓存目录（可选）
  BILI_PROXY             HTTP 代理地址
        """,
    )
    parser.add_argument("bvid", help="B站视频 BV 号或包含 BV 号的 URL")
    parser.add_argument("-o", "--output-dir", default="./output",
                        help="输出目录 (默认: ./output)")
    parser.add_argument("-p", "--page", default="1",
                        help="分P页码 (默认: 1, 可用 'all' 提取全部分P)")
    parser.add_argument("--season", action="store_true",
                        help="提取该视频所属合集（ugc_season）中的视频字幕")
    parser.add_argument("--episodes", default="all",
                        help="合集集数选择（默认: all，支持如 '1-5,8'）")
    parser.add_argument("--section", default="",
                        help="合集分栏筛选（如 '正片'，留空表示全部分栏）")
    parser.add_argument("--season-delay", type=float, default=0.4,
                        help="合集相邻集请求间隔秒数（默认: 0.4）")
    parser.add_argument("--asr-provider", choices=ASR_PROVIDERS, default=DEFAULT_ASR_PROVIDER,
                        help=f"ASR 引擎: auto（有 Key 走硅基流动，否则本地 faster-whisper）/ "
                             f"siliconflow / faster-whisper (默认: {DEFAULT_ASR_PROVIDER})")
    parser.add_argument("--asr-key", default=os.environ.get("SILICONFLOW_API_KEY", ""),
                        help="硅基流动 API 密钥 (默认取环境变量 SILICONFLOW_API_KEY)")
    parser.add_argument("--asr-model", default="",
                        help=f"ASR 模型 (留空按引擎默认: siliconflow={SILICONFLOW_ASR_MODEL}, "
                             f"faster-whisper={LOCAL_ASR_DEFAULT_MODEL})")
    parser.add_argument("--asr-device", default=LOCAL_ASR_DEFAULT_DEVICE,
                        help=f"本地 ASR 设备: auto / cpu / cuda (默认: {LOCAL_ASR_DEFAULT_DEVICE})")
    parser.add_argument("--asr-compute-type", default=LOCAL_ASR_DEFAULT_COMPUTE_TYPE,
                        help=f"本地 ASR 计算精度: default / int8 / float16 / int8_float16 / float32 (默认: {LOCAL_ASR_DEFAULT_COMPUTE_TYPE})")
    parser.add_argument("--asr-language", default=LOCAL_ASR_DEFAULT_LANGUAGE,
                        help=f"本地 ASR 语言代码: auto / zh-hans（简体中文）/ zh-hant（繁体中文）/ zh / en / ja / ko / yue (默认: {LOCAL_ASR_DEFAULT_LANGUAGE})")
    parser.add_argument("--asr-model-dir", default=os.environ.get("BILI_ASR_MODEL_DIR", ""),
                        help="本地 ASR 模型缓存目录 (默认取环境变量 BILI_ASR_MODEL_DIR 或 HF 默认缓存)")
    parser.add_argument("--asr-vad", dest="asr_vad_filter", action="store_true",
                        default=LOCAL_ASR_DEFAULT_VAD_FILTER,
                        help="开启本地 ASR 的 Silero VAD 静音过滤（默认关闭）")
    parser.add_argument("--no-asr-vad", dest="asr_vad_filter", action="store_false",
                        help="关闭本地 ASR 的 Silero VAD 静音过滤（默认关闭）")
    parser.add_argument("--asr-batch-size", type=parse_asr_batch_size,
                        default=LOCAL_ASR_DEFAULT_BATCH_SIZE,
                        help=f"本地 ASR 批处理大小: 1=逐窗, 4/8/16 启用 BatchedInferencePipeline (默认: {LOCAL_ASR_DEFAULT_BATCH_SIZE})")
    parser.add_argument("--asr-beam-size", type=parse_asr_beam_size,
                        default=LOCAL_ASR_DEFAULT_BEAM_SIZE,
                        help="本地 ASR 束搜索宽度: 1-10，越小越快 (默认: 5)")
    parser.add_argument("--prefetch", type=parse_prefetch,
                        default=DEFAULT_PREFETCH,
                        help="合集/多分P 并行预下载队列长度: 0=串行, 推荐 2 (默认: 2)")
    parser.add_argument("--use-yt-dlp", action="store_true",
                        help="强制用 yt-dlp 下载音频（需单独安装 yt-dlp）")
    parser.add_argument("--proxy", default=os.environ.get("BILI_PROXY", ""),
                        help="HTTP 代理地址 (默认取环境变量 BILI_PROXY)")
    parser.add_argument("--no-ssl-verify", action="store_true",
                        help="跳过 SSL 证书验证（不推荐）")
    parser.add_argument("--list", action="store_true",
                        help="仅列出视频信息和可用字幕，不提取")
    parser.add_argument("-V", "--version", action="version",
                        version=f"%(prog)s {__version__}")
    parser.add_argument("--cache-dir", default="./output/.cache",
                        help="缓存目录 (默认: ./output/.cache)")

    args = parser.parse_args()

    # 提取 BV 号
    try:
        bvid = extract_bvid(args.bvid)
    except ValueError as e:
        print(f"错误: {e}")
        sys.exit(1)

    ssl_verify = not args.no_ssl_verify
    proxy = args.proxy or None
    cache = Cache(args.cache_dir)

    try:
        # --list 模式
        if args.list:
            info = fetch_video_info(bvid, ssl_verify=ssl_verify, proxy=proxy)
            print(f"标题: {info['title']}")
            print(f"UP主: {info['author']}")
            print(f"分P数: {len(info['pages'])}")
            for p in info["pages"]:
                print(f"  P{p['page']}: {p['part'][:50]} (cid={p['cid']}, {p['duration']}s)")
                subs = fetch_subtitle_list(bvid, p["cid"], ssl_verify=ssl_verify)
                if subs:
                    for s in subs:
                        print(f"    字幕: {s.get('lan_doc', s.get('lan', '?'))}")
                else:
                    print(f"    字幕: 无 → 需要 ASR")
            season = info.get("season")
            if season:
                print(f"\n所属合集: {season['title']} (id={season['id']}, 共 {season['episode_count']} 集)")
                for ep in season["episodes"]:
                    mp = f", {ep['videos']}P" if ep["is_multi_page"] else ""
                    sec = f"[{ep['section_title']}] " if len(season["sections"]) > 1 else ""
                    print(f"  #{ep['index']}: {sec}{ep['bvid']} · {ep['title'][:50]} ({ep['duration']}s{mp})")
            return

        if args.season:
            extract_season(
                bvid=bvid,
                output_dir=args.output_dir,
                episodes=args.episodes,
                section=args.section,
                page=args.page if args.page == "all" else int(args.page),
                asr_key=args.asr_key,
                asr_model=args.asr_model,
                asr_provider=args.asr_provider,
                asr_device=args.asr_device,
                asr_compute_type=args.asr_compute_type,
                asr_language=args.asr_language,
                asr_model_dir=args.asr_model_dir or None,
                asr_vad_filter=args.asr_vad_filter,
                asr_batch_size=args.asr_batch_size,
                asr_beam_size=args.asr_beam_size,
                prefetch=args.prefetch,
                proxy=proxy,
                use_ytdlp=args.use_ytdlp,
                ssl_verify=ssl_verify,
                cache=cache,
                request_delay=args.season_delay,
            )
            return

        # 提取字幕
        extract_subtitle(
            bvid=bvid,
            output_dir=args.output_dir,
            page=args.page if args.page == "all" else int(args.page),
            asr_key=args.asr_key,
            asr_model=args.asr_model,
            asr_provider=args.asr_provider,
            asr_device=args.asr_device,
            asr_compute_type=args.asr_compute_type,
            asr_language=args.asr_language,
            asr_model_dir=args.asr_model_dir or None,
            asr_vad_filter=args.asr_vad_filter,
            asr_batch_size=args.asr_batch_size,
            asr_beam_size=args.asr_beam_size,
            prefetch=args.prefetch,
            proxy=proxy,
            use_ytdlp=args.use_yt_dlp,
            ssl_verify=ssl_verify,
            cache=cache,
        )
    except Exception as e:
        print(f"\n✗ 失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
