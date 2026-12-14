"""MMB 三平台下载：把公开分享链接变成会员电脑上的本地视频与统一元数据。

面向 Linux / macOS / Windows 的纯 Python 实现（核心只用标准库；浏览器与 yt-dlp 按
会员本机已装程序检测与调用，缺了给清晰中文安装指引）。

- **抖音**：与野蛮姐原版双路法保持一致——
  1. 第一优先：免登录 SSR 分享页无水印直下（纯标准库，iPhone Safari UA 跟随短链重定向，
     解析 `iesdouyin.com/share/video/{aweme_id}/` 的 `<title>` 与 `play_addr`，优先无水印
     `play` + `ratio=1080p`，无水印下载失败或体积过小自动回退原水印地址）；
  2. 第二兜底：Playwright 访客浏览器直抓（监听 `douyinvod.com` 直链，或挑最高码率
     `media-video` + `media-audio` 经 `ffmpeg -c copy` 合并）；
  3. 第三兜底：本机 `yt-dlp`（支持显式指定 `--cookies-from-browser`）；全部失败后用中文
     大白话请会员提供本地视频文件。
- **小红书**：免登录页面解析——纯标准库 ``urllib`` 直接跑，短链 ``xhslink.com`` 跟着跳一次，
  从 ``__INITIAL_STATE__`` 里取标题、作者、互动量、封面、图集与无水印视频地址；零额外依赖。
- **视频号**：用 Playwright 驱动专用浏览器窗口；互动量拿不到时 ``metrics`` 兜底为空字典，不报错。
- **B站 / 其他公开链接**：用 yt-dlp；一眼就是视频直链的，没有 yt-dlp 也能用标准库直接下。

元数据纪律：``download.json`` 落盘之前剥掉无关临时查询串与敏感字段（过 ``mmb/redact.py``），
保持元数据干净整洁。
"""

from __future__ import annotations

import html as html_lib
import importlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.request
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import atomic, redact
from .tools import find_tool
from .xiazai import (
    CONTENT_ID,
    TRAILING_PUNCTUATION,
    URL_IN_TEXT,
    XiazaiError,
    strip_url_queries,
)

# 自动下载全路走不通时的退出码：告诉调用方用大白话请会员提供本地文件。
EXIT_NEED_LOCAL_FILE = 3

# yt-dlp 与 Playwright 的来源（缺了给会员看的指引）。
YTDLP_URL = "https://github.com/yt-dlp/yt-dlp"
PLAYWRIGHT_URL = "https://playwright.dev/python/"

# 下载回来的视频至少这么大；再小多半是占位动画或错误页。图片另有一道更小的门槛。
MIN_VIDEO_BYTES = 64 * 1024
DOUYIN_SSR_MIN_BYTES = 100_000
MIN_IMAGE_BYTES = 128

# 抖音 SSR 分享页支持的三档逻辑画质。
DOUYIN_RATIOS = frozenset({"default", "1080p", "720p"})

# 桌面浏览器、视频号移动端与抖音 SSR 分享页使用的 User-Agent。
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/157.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.5 Mobile/15E148 Safari/604.1"
)
IOS_SAFARI_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/16.0 Mobile/15E148 Safari/604.1"
)

# 等页面把媒体地址吐出来：平时等这么久；会员带 --login 自己在专用窗口里登录时等这么久。
PAGE_WAIT_SECONDS = 15
LOGIN_WAIT_SECONDS = 300

# 落盘的视频后缀、一眼就是视频直链的后缀。
VIDEO_SUFFIXES = (".mp4", ".mov", ".m4v", ".webm", ".mkv")

# 各系统上找 Chrome / Edge / Chromium 的候选路径（Linux、macOS、Windows 都在这张表里）。
BROWSER_PATHS: tuple[str, ...] = (
    # Linux
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
    # macOS
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    # Windows
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)

# 按命令名找浏览器（PATH 上）。
BROWSER_NAMES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
    "msedge",
    "edge",
)

# Windows 上按用户安装的浏览器（%LOCALAPPDATA% 下）。
WINDOWS_USER_BROWSERS = (
    ("Google", "Chrome", "Application", "chrome.exe"),
    ("Microsoft", "Edge", "Application", "msedge.exe"),
)

STATE_MARKER = "window.__INITIAL_STATE__"
XHS_ID = re.compile(r"/(?:explore|discovery/item|item)/([0-9A-Za-z]+)")
DOUYIN_PATH_ID = re.compile(r"/(?:video|share/video|note)/(\d+)")
DOUYIN_MODAL_ID = re.compile(r"modal_id=(\d+)")
DOUYIN_ID = re.compile(r"(?:/(?:video|share/video|note)/|modal_id=)(\d+)")
DOUYIN_ANY_ID = re.compile(r"\d{15,}")
DOUYIN_TITLE_ILLEGAL = re.compile(r'[/\\:*?"<>|]')
DOUYIN_PLAY_ADDR_RE = re.compile(r'"play_addr"\s*:\s*\{')
DOUYIN_AUTHOR_RE = re.compile(r'"author"\s*:\s*\{[^{}]*"nickname"\s*:\s*"([^"]+)"')
SHIPINHAO_SHARE = re.compile(r"^https://weixin\.qq\.com/sph/([A-Za-z0-9_-]+)/?$")

# 登录墙、验证码一类的字眼：用来给会员说清为什么这一步没下成。
WALL_MARKERS = ("sign in", "verify", "captcha", "not a bot", "login required", "登录", "验证码", "扫码", "cookie", "forbidden")

# 统一元数据里要过脱敏的文字字段；别的字段（作品 ID、本地路径、时间）原样留着。
TEXT_FIELDS = ("url", "source_url", "title", "author", "description", "published_at")


class NeedLocalFileError(XiazaiError):
    """自动下载各路都没拿到可播放的视频：用大白话请会员保存到本地再来。"""

    code: int = EXIT_NEED_LOCAL_FILE


# ---- 小工具：时间、文字、JSON、浏览器窗口 ----


def _now() -> str:
    """统一元数据里的 downloaded_at：UTC 秒级 ISO 时间。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_text(text: str) -> str:
    """一段要给人看、要落盘的文字：先剥掉网址的查询参数与临时直链，再抹钥匙、Cookie、密码。"""
    return redact.redact(strip_url_queries(" ".join(text.split())))


def _mapping(value: Any) -> dict[str, Any]:
    """JSON 里读到的一段：是对象就原样当字典用，不是就当空的。"""
    return dict(value) if isinstance(value, Mapping) else {}


def _say(message: str) -> None:
    """下载途中要马上让会员看到的一句话（比如「请在专用窗口里扫码」）：立刻打出来，打不出来也不挡事。"""
    try:
        print(message, flush=True)
    except OSError:
        pass


def _ssl_context() -> ssl.SSLContext:
    """装了 certifi 就用它的证书包，没装就用系统自带的。"""
    try:
        certifi = importlib.import_module("certifi")
        where = getattr(certifi, "where", None)
        if callable(where):
            return ssl.create_default_context(cafile=str(where()))
    except ImportError:
        pass
    return ssl.create_default_context()


def _default_opener() -> Any:
    """标准库的 opener，带上证书设置。类型故意写成 Any：测试里换成一个假的，不发任何请求。"""
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl_context()))


def _import_playwright() -> Any:
    """按需导入 playwright 的 Python 包；没装返回 None。"""
    try:
        return importlib.import_module("playwright.sync_api")
    except ImportError:
        return None


def playwright_missing(platform_label: str) -> XiazaiError:
    """没装 Playwright 时怎么说：讲清装什么、不装的另一条路。"""
    return XiazaiError(
        f"{platform_label}的下载要用 Playwright 开一个专用浏览器窗口，本机的 Python 里还没有它。"
        f"装法：python3 -m pip install playwright，再运行 python3 -m playwright install chromium（来源 {PLAYWRIGHT_URL}）；"
        f"装完把 AI 软件关了重开再试。不想装也行：在{platform_label} App 里把视频保存到本地，再从本地文件继续。"
    )


def _browser_failed(error: BaseException) -> XiazaiError:
    """浏览器窗口没起来时怎么说：把它的原话带上（已抹净），再给两条路。"""
    detail = _clean_text(f"{type(error).__name__}: {error}")[-300:]
    return XiazaiError(
        f"专用浏览器窗口没起来（{detail}）。"
        "确认装了 Playwright 的浏览器内核（python3 -m playwright install chromium），或者本机有 Chrome / Edge；"
        "同一个专用目录如果正被别的窗口占着，先把它关掉。也可以直接把视频保存到本地再来。"
    )


def browser_candidates() -> list[str]:
    """本机可能是浏览器的位置：PATH 上按名字找到的，加上 Linux / macOS / Windows 的常见安装路径。"""
    found: list[str] = []
    for name in BROWSER_NAMES:
        located = shutil.which(name)
        if located:
            found.append(located)
    found.extend(BROWSER_PATHS)
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        found.extend(os.path.join(local_app, *parts) for parts in WINDOWS_USER_BROWSERS)
    return found


def find_browser(explicit: str | None = None) -> str | None:
    """找一个本机浏览器：显式指的路径优先，其次环境变量 CHROME_BIN，最后挨个看候选位置。

    找不到就返回 None，不报错——视频号这条路到那时再如实说缺浏览器。
    """
    for first in (explicit, os.environ.get("CHROME_BIN")):
        if first and Path(first).is_file():
            return str(Path(first))
    for candidate in browser_candidates():
        if candidate and Path(candidate).is_file():
            return str(Path(candidate))
    return None


# ---- 分享文字 → 一条链接 ----


def share_target(text: str) -> str:
    """会员贴来的分享文字里取出第一条链接：只要 http(s)、不带账号口令的。查询参数留着（请求要用），不会进任何输出。"""
    raw = text.strip()
    if DOUYIN_ANY_ID.fullmatch(raw):
        return f"https://www.douyin.com/video/{raw}"
    found = URL_IN_TEXT.search(raw)
    if found is None:
        raise XiazaiError("没找到链接。请把 App 里「复制链接」得到的分享文字原样发来。")
    url = found.group(0).rstrip(TRAILING_PUNCTUATION)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise XiazaiError("只认 http(s) 的公开分享链接。请重新从 App 里复制一条完整链接。")
    if parts.username or parts.password:
        raise XiazaiError("链接里带着账号口令，已拒绝。请从 App 里重新复制一条干净的公开链接。")
    return url


def _host_is(host: str, *domains: str) -> bool:
    """主机名是不是这些域名之一，或者它们的子域名（xiaohongshu.com 认 www.xiaohongshu.com，不认 fakexiaohongshu.com）。"""
    return any(host == domain or host.endswith("." + domain) for domain in domains)


# ---- HTTP：取页面、下媒体 ----


def resolve_redirect(url: str, opener: Any = None, *, user_agent: str = DESKTOP_UA) -> str:
    """把短链（如 xhslink.com / v.douyin.com / iesdouyin.com）跟着跳一次，返回最终地址。"""
    http = opener if opener is not None else _default_opener()
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        with http.open(request, timeout=30) as response:
            final = str(response.geturl() or url)
            if final == url:
                headers = getattr(response, "headers", None)
                location = headers.get("Location") or headers.get("location") if headers is not None else None
                if location:
                    return str(location).strip()
            return final
    except Exception as error:  # noqa: BLE001
        raise XiazaiError(
            f"短链（{urlsplit(url).hostname or url}）没跳成：{_clean_text(str(error)) or '网络不通'}。"
            "请在 App 里点「复制链接」拿完整链接，或先把视频保存到本地再继续。"
        ) from error


def _fetch_page(opener: Any, url: str, *, user_agent: str = DESKTOP_UA) -> tuple[str, str]:
    """取一个页面，跟着跳转走（短链就是这样变回完整链接的）。返回（最终地址，页面文字）。"""
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "text/html,*/*"})
    try:
        with opener.open(request, timeout=60) as response:
            body: bytes = bytes(response.read())
            final_url = str(response.geturl() or url)
            headers = getattr(response, "headers", None)
            content_type = str(headers.get("Content-Type", "")) if headers is not None else ""
    except XiazaiError:
        raise
    except Exception as error:  # noqa: BLE001 —— 网络层出什么事都说成一句人话，不带网址上的凭据
        raise XiazaiError(f"页面没取到（{_clean_text(str(error)) or '网络不通'}）。看看网络，或把视频保存到本地再来。") from error
    charset = "utf-8"
    matched = re.search(r"charset=([\w-]+)", content_type)
    if matched:
        charset = matched.group(1)
    try:
        return final_url, body.decode(charset, errors="replace")
    except LookupError:
        return final_url, body.decode("utf-8", errors="replace")


def _download_bytes(
    opener: Any,
    url: str,
    destination: Path,
    *,
    referer: str,
    user_agent: str = DESKTOP_UA,
    min_bytes: int = MIN_VIDEO_BYTES,
    expect: str = "video",
) -> int:
    """把一条媒体直链一段段写进 destination（先写临时文件再换名），返回字节数。

    直链只在内存里用：报错信息里也不带它。expect 是期望的类型：video 或 image。
    """
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Referer": referer, "Accept": "*/*"})
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part")
    total = 0
    try:
        with opener.open(request, timeout=120) as response:
            headers = getattr(response, "headers", None)
            content_type = str(headers.get("Content-Type", "")) if headers is not None else ""
            lowered = content_type.lower()
            if content_type and "octet-stream" not in lowered and expect not in lowered:
                raise XiazaiError(
                    f"下载回来的不是{'视频' if expect == 'video' else '图片'}（{content_type}），"
                    "可能是链接失效或被平台限流。请把视频保存到本地再来。"
                )
            with temporary.open("wb") as writing:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    writing.write(chunk)
                    total += len(chunk)
        if total < min_bytes:
            raise XiazaiError(f"下载回来的文件太小（{total} 字节），像是占位动画或错误页。请把视频保存到本地再来。")
        os.replace(temporary, destination)
        return total
    except XiazaiError:
        temporary.unlink(missing_ok=True)
        raise
    except Exception as error:  # noqa: BLE001
        temporary.unlink(missing_ok=True)
        raise XiazaiError(
            f"视频没下完（{_clean_text(str(error)) or '网络中断'}）。网络不稳就重试一次；反复不行就把视频保存到本地再来。"
        ) from error


def _run_tool(command: list[str], timeout: int = 600) -> tuple[int, str, str]:
    """跑一个会员自装的外部程序（yt-dlp、ffmpeg），返回（退出码，标准输出，标准输出里读不出的一声）。

    输出一律按 UTF-8 读、读不出的字符替换掉：Windows 上它的输出可能是别的编码，不能因此甩一段报错给会员。
    """
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise XiazaiError(f"{Path(command[0]).name} 跑了 {timeout} 秒还没完，先停了。网络慢就重试一次，或把视频保存到本地再来。") from error
    except OSError as error:
        raise XiazaiError(f"{Path(command[0]).name} 没跑起来（{error.strerror or error}）。确认它装好了，再把 AI 软件关了重开。") from error
    return done.returncode, done.stdout or "", done.stderr or ""


def _looks_like_wall(text: str) -> bool:
    """外部工具的报错是不是在说「要登录 / 要验证」：是就不再试，更不绕。"""
    lowered = text.lower()
    return any(marker in lowered for marker in WALL_MARKERS)


def _wall(detail: str, what: str) -> XiazaiError:
    """需要登录或验证时的提示：说清原因，不把带敏感信息的原文直接吐给会员。"""
    del detail, what
    return NeedLocalFileError(
        "平台提示需要登录或验证，自动下载没拿到文件。可以在 App 里把这条视频保存到本地，"
        "再交给下载校验（python3 xiazai.py --probe <本地视频> --link \"原链接\"）。"
    )


def _verify_media(path: Path) -> dict[str, Any]:
    """下载完用 ffprobe 量一下，再过一遍媒体校验；本机没有 ffprobe 时只报文件大小，并如实标「没校验」。"""
    from .xiazai import check_media, probe_file

    try:
        probe = probe_file(path)
    except XiazaiError:
        return {"size": path.stat().st_size if path.is_file() else 0, "verified": False}
    try:
        check_media(probe)
    except XiazaiError as error:
        raise XiazaiError(f"视频已经下载到 {path.name}，但没通过媒体校验，先别拿去拆解：\n{error}") from error
    return {
        "duration": probe.duration,
        "width": probe.width,
        "height": probe.height,
        "codec": probe.codec,
        "size": probe.size,
        "container": probe.container,
        "has_audio": probe.has_audio,
        "verified": True,
    }


# ---- 小红书：免登录页面解析 ----


def _balanced_braces(text: str, opened: int) -> str:
    """从 opened 位置的 `{` 起，按括号配对把整段 JSON 对象取出来（字符串里的括号不算）。取不到返回空串。"""
    if opened < 0 or opened >= len(text) or text[opened] != "{":
        return ""
    depth = 0
    in_string = False
    escaped = False
    for index in range(opened, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[opened : index + 1]
    return ""


def _json_object_after(html: str, marker: str) -> str:
    """从 marker 之后第一个 `{` 起，按括号配对把整段 JSON 取出来（字符串里的括号不算）。取不到返回空串。"""
    start = html.find(marker)
    if start < 0:
        return ""
    opened = html.find("{", start + len(marker))
    if opened < 0:
        return ""
    return _balanced_braces(html, opened)


def xhs_extract_initial_state(html: str) -> dict[str, Any]:
    """从小红书页面的 ``window.__INITIAL_STATE__`` 里取标题、作者、互动量、封面、图集与无水印视频地址。

    这是免登录的纯解析：公开分享页里内嵌着这份状态。取不到就是页面变了或被挡了，说成人话。
    """
    raw = _json_object_after(html, STATE_MARKER)
    if not raw:
        raise XiazaiError(
            "小红书页面里没找到作品信息，可能是页面结构变了或被平台挡了。"
            "请在小红书 App 里点「保存到相册」，再把文件拿到这里。"
        )
    # 这段是给浏览器看的 JavaScript，偶尔夹着 undefined：换成 JSON 认的 null。
    try:
        state = _mapping(json.loads(re.sub(r"([:,\[]\s*)undefined\b", r"\1null", raw)))
    except ValueError as error:
        raise XiazaiError("小红书页面里的作品信息读不出来（不是一份完整的 JSON）。请把视频保存到本地再来。") from error

    note: dict[str, Any] = {}
    for value in _mapping(_mapping(state.get("note")).get("noteDetailMap")).values():
        inner = _mapping(_mapping(value).get("note"))
        if inner:
            note = inner
            break
    if not note:
        raise NeedLocalFileError(
            "小红书没给出这条笔记（多半是链接缺了 App 带的那串参数，或者暂时限流）。"
            "请在小红书 App 里重新点「复制链接」，把整段分享文字原样发来再试一次；"
            "还不行就点「保存到相册」，把文件拿到这里。"
        )

    def count(key: str) -> int:
        value = str(_mapping(note.get("interactInfo")).get(key) or "0").replace(",", "").strip()
        return int(value) if value.isdigit() else 0

    video_url = ""
    video = _mapping(note.get("video"))
    for codec, streams in _mapping(_mapping(video.get("media")).get("stream")).items():
        del codec
        if not isinstance(streams, list) or video_url:
            continue
        for stream in streams:
            master = str(_mapping(stream).get("masterUrl") or "").strip()
            if master:
                video_url = master
                break
    if not video_url:
        origin = str(_mapping(video.get("consumer")).get("originVideoKey") or "").strip().lstrip("/")
        if origin:
            video_url = f"https://sns-video-bd.xhscdn.com/{origin}"

    image_urls: list[str] = []
    images = note.get("imageList")
    if isinstance(images, list):
        for image in images:
            item = _mapping(image)
            address = str(item.get("urlDefault") or item.get("urlPre") or item.get("url") or "").strip()
            if address:
                image_urls.append(address)

    return {
        "content_id": str(note.get("noteId") or ""),
        "title": str(note.get("title") or ""),
        "description": str(note.get("desc") or ""),
        "author": str(_mapping(note.get("user")).get("nickname") or ""),
        "note_type": str(note.get("type") or ""),
        "metrics": {
            "likes": count("likedCount"),
            "collects": count("collectedCount"),
            "comments": count("commentCount"),
            "shares": count("shareCount"),
        },
        "video_url": video_url,
        "cover_url": image_urls[0] if image_urls else "",
        "image_urls": image_urls,
    }


def _image_suffix(url: str) -> str:
    return ".webp" if "webp" in url.lower() else ".jpg"


def download_xiaohongshu(url: str, out: Path, opener: Any = None) -> dict[str, Any]:
    """小红书：免登录，纯标准库。视频笔记下无水印视频，图文笔记下图集；都写统一元数据 download.json。"""
    http = opener if opener is not None else _default_opener()
    final_url, html = _fetch_page(http, url)
    info = xhs_extract_initial_state(html)
    content_id = str(info["content_id"]) or ""
    expected = XHS_ID.search(final_url) or XHS_ID.search(url)
    if not content_id and expected:
        content_id = expected.group(1)
    if expected and content_id and content_id != expected.group(1):
        raise XiazaiError(
            "小红书页面上显示的不是链接里的那条笔记（页面上的作品 ID 对不上），可能是被带去了别的笔记。"
            "请重新从 App 里复制这条的链接再试，或把它保存到本地再来。"
        )
    out.mkdir(parents=True, exist_ok=True)
    referer = "https://www.xiaohongshu.com/"
    stem = f"xiaohongshu-{content_id or 'note'}"

    if info["video_url"]:
        destination = out / f"{stem}.mp4"
        size = _download_bytes(http, str(info["video_url"]), destination, referer=referer)
        probed = _verify_media(destination)
        probed.setdefault("size", size)
        meta = build_metadata(
            platform="xiaohongshu",
            content_id=content_id,
            url=final_url,
            title=str(info["title"]),
            author=str(info["author"]),
            metrics=_mapping(info["metrics"]),
            media_path=destination,
            method="xhs_initial_state",
            extra={"description": str(info["description"]), **probed},
        )
        write_download_json(out, meta)
        return meta

    images = [str(item) for item in info["image_urls"]]
    if str(info["note_type"]) == "video" or not images:
        raise NeedLocalFileError(
            "小红书这条没拿到无水印的视频地址（可能需要登录，或暂时限流）。"
            "请在小红书 App 里点「保存到相册」，再把文件拿到这里。"
        )
    saved: list[str] = []
    total = 0
    for index, address in enumerate(images, start=1):
        target = out / f"{stem}-{index:02d}{_image_suffix(address)}"
        total += _download_bytes(
            http, address, target, referer=referer, min_bytes=MIN_IMAGE_BYTES, expect="image"
        )
        saved.append(str(target.resolve()))
    meta = build_metadata(
        platform="xiaohongshu",
        content_id=content_id,
        url=final_url,
        title=str(info["title"]),
        author=str(info["author"]),
        metrics=_mapping(info["metrics"]),
        media_path=Path(saved[0]),
        method="xhs_initial_state_images",
        extra={"description": str(info["description"]), "size": total, "images": saved},
    )
    write_download_json(out, meta)
    return meta


# ---- 抖音：野蛮姐双路法（第一 SSR 免登录无水印直下 → 第二访客浏览器直抓 → 第三 yt-dlp 兜底）----


def _normalize_douyin_ratio(ratio: str) -> str:
    value = ratio.strip() if ratio else "1080p"
    if not value:
        value = "1080p"
    if value not in DOUYIN_RATIOS:
        raise XiazaiError(f"不支持的抖音画质参数：{value}。可选：1080p、720p 或 default（原画）。")
    return value


def douyin_extract_aweme_id(text: str) -> str:
    """从完整链接、分享页链接、图文链接、modal_id 参数或纯数字里提取抖音 aweme_id。"""
    raw = text.strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d+", raw):
        return raw
    matched = DOUYIN_PATH_ID.search(raw)
    if matched:
        return matched.group(1)
    modal = DOUYIN_MODAL_ID.search(raw)
    if modal:
        return modal.group(1)
    return ""


def douyin_resolve_aweme_id(url: str, opener: Any = None) -> str:
    """把抖音短链（v.douyin.com / iesdouyin.com）、完整链接或纯数字解析为 aweme_id。"""
    direct = douyin_extract_aweme_id(url)
    if direct:
        return direct
    host = (urlsplit(url).hostname or "").lower()
    if _host_is(host, "v.douyin.com", "iesdouyin.com"):
        redirected = resolve_redirect(url, opener=opener, user_agent=IOS_SAFARI_UA)
        resolved = douyin_extract_aweme_id(redirected)
        if resolved:
            return resolved
    raise XiazaiError("没能从这条抖音链接里认出作品 ID。请在 App 里打开具体视频，点「复制链接」再试。")


def _unescape_douyin_url(raw: str) -> str:
    return (
        raw.replace("\\u002F", "/")
        .replace("\\u002f", "/")
        .replace("\\/", "/")
        .replace("\\u0026", "&")
    )


def douyin_parse_share_page(page_html: str, aweme_id: str = "") -> dict[str, Any]:
    """从抖音 SSR 分享页 HTML 里提取清理后的 <title>（截断 120 字）与 play_addr 视频链接列表。"""
    title = ""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.IGNORECASE | re.DOTALL)
    if title_match:
        cleaned = html_lib.unescape(title_match.group(1)).strip()
        cleaned = DOUYIN_TITLE_ILLEGAL.sub("_", cleaned)
        title = cleaned[:120]
    if not title and aweme_id:
        title = f"douyin_{aweme_id}"

    play_match = DOUYIN_PLAY_ADDR_RE.search(page_html)
    if play_match is None:
        raise XiazaiError("抖音分享页里没找到 play_addr 视频播放地址。")
    block = _balanced_braces(page_html, play_match.end() - 1)
    if not block:
        fallback = re.search(r'"play_addr"\s*:\s*\{([^}]+)\}', page_html)
        block = fallback.group(1) if fallback else ""
    urls = [_unescape_douyin_url(item) for item in re.findall(r'https?[^"]+', block)]

    preferred = ""
    for candidate in urls:
        if "playwm" not in candidate and "watermark" not in candidate:
            preferred = candidate
            break
    if not preferred and urls:
        preferred = urls[0]
    if not preferred:
        raise XiazaiError("抖音分享页的 play_addr 里没有可用视频链接。")

    author = ""
    author_match = DOUYIN_AUTHOR_RE.search(page_html)
    if author_match:
        raw_author = author_match.group(1)
        try:
            author = str(json.loads(f'"{raw_author}"'))
        except ValueError:
            author = raw_author

    return {
        "title": title,
        "author": author,
        "play_url": preferred,
        "urls": urls,
    }


def douyin_nowm_url(play_url: str, ratio: str = "1080p") -> str:
    """把抖音 play_addr 链接改写成无水印（playwm → play）并设定目标画质 ratio（默认 1080p）。"""
    target_ratio = _normalize_douyin_ratio(ratio)
    nowm = play_url.replace("playwm", "play")
    if "ratio=" in nowm:
        return re.sub(r"ratio=[a-zA-Z0-9]+", f"ratio={target_ratio}", nowm)
    separator = "&" if "?" in nowm else "?"
    return f"{nowm}{separator}ratio={target_ratio}"


def _download_douyin_ssr_by_id(
    aweme_id: str,
    out: Path,
    *,
    ratio: str = "1080p",
    opener: Any = None,
) -> dict[str, Any]:
    """给定 aweme_id，走野蛮姐 download-douyin.sh 同款 SSR 分享页免登录无水印直下。"""
    target_ratio = _normalize_douyin_ratio(ratio)
    http = opener if opener is not None else _default_opener()
    share_url = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
    _, page_html = _fetch_page(http, share_url, user_agent=IOS_SAFARI_UA)
    if not page_html.strip():
        raise XiazaiError("抖音分享页返回内容为空。")

    info = douyin_parse_share_page(page_html, aweme_id=aweme_id)
    play_url = str(info["play_url"])
    nowm_url = douyin_nowm_url(play_url, ratio=target_ratio)

    out.mkdir(parents=True, exist_ok=True)
    destination = out / f"douyin-{aweme_id}.mp4"
    used_watermark = False
    try:
        size = _download_bytes(
            http,
            nowm_url,
            destination,
            referer=share_url,
            user_agent=IOS_SAFARI_UA,
            min_bytes=DOUYIN_SSR_MIN_BYTES,
            expect="video",
        )
        probed = _verify_media(destination)
    except XiazaiError:
        if play_url == nowm_url:
            raise
        size = _download_bytes(
            http,
            play_url,
            destination,
            referer=share_url,
            user_agent=IOS_SAFARI_UA,
            min_bytes=MIN_VIDEO_BYTES,
            expect="video",
        )
        probed = _verify_media(destination)
        used_watermark = True

    probed.setdefault("size", size)
    method = "douyin_ssr_wm" if used_watermark else "douyin_ssr"
    meta = build_metadata(
        platform="douyin",
        content_id=aweme_id,
        url=f"https://www.douyin.com/video/{aweme_id}",
        title=str(info["title"] or f"douyin_{aweme_id}"),
        author=str(info.get("author") or ""),
        metrics={},
        media_path=destination,
        method=method,
        extra=probed,
    )
    meta["download"]["ratio"] = target_ratio
    meta["download"]["watermark"] = used_watermark
    write_download_json(out, meta)
    return meta


def download_douyin_ssr(
    url: str,
    out: Path,
    *,
    ratio: str = "1080p",
    opener: Any = None,
) -> dict[str, Any]:
    """抖音第一优先：纯标准库 SSR 分享页免登录无水印直下（零浏览器、零登录、三系统原生可用）。"""
    target_ratio = _normalize_douyin_ratio(ratio)
    http = opener if opener is not None else _default_opener()
    target = share_target(url)
    aweme_id = douyin_resolve_aweme_id(target, opener=http)
    return _download_douyin_ssr_by_id(aweme_id, out, ratio=target_ratio, opener=http)


def _ytdlp_fields(stdout: str) -> dict[str, str]:
    """从 yt-dlp 按我们的要求打出来的几行里取字段：每行长成「mmb|名字|值」。多出来的行、认不出的行都不理。"""
    fields: dict[str, str] = {}
    for line in stdout.splitlines():
        parts = line.split("|", 2)
        if len(parts) == 3 and parts[0] == "mmb" and parts[1] and parts[2].strip() not in ("", "NA"):
            fields.setdefault(parts[1], parts[2].strip())
    return fields


YTDLP_PRINTS = (
    "id",
    "title",
    "uploader",
    "upload_date",
    "like_count",
    "comment_count",
    "repost_count",
    "filepath",
)


def _ytdlp_metrics(fields: Mapping[str, str]) -> dict[str, int]:
    metrics: dict[str, int] = {}
    for name, key in (("likes", "like_count"), ("comments", "comment_count"), ("shares", "repost_count")):
        value = str(fields.get(key) or "").replace(",", "")
        if value.isdigit():
            metrics[name] = int(value)
    return metrics


def _published_at(fields: Mapping[str, str]) -> str:
    value = str(fields.get("upload_date") or "")
    return f"{value[:4]}-{value[4:6]}-{value[6:8]}" if len(value) == 8 and value.isdigit() else ""


def _yt_dlp_download(
    ytdlp: str,
    url: str,
    out: Path,
    *,
    cookies_from_browser: str | None = None,
) -> tuple[Path, dict[str, str]]:
    """让 yt-dlp 把一条链接下到 out 里；返回（下回来的视频文件，它报告的几个字段）。"""
    before = {item.name for item in out.iterdir()} if out.is_dir() else set()
    command = [ytdlp, "--no-playlist", "-f", "bv*+ba/b", "-o", str(out / "%(id)s.%(ext)s")]
    if cookies_from_browser:
        command += ["--cookies-from-browser", cookies_from_browser]
    for name in YTDLP_PRINTS:
        command += ["--print", f"after_move:mmb|{name}|%({name})s"]
    command.append(url)
    code, stdout, stderr = _run_tool(command)
    if code != 0:
        detail = _clean_text(f"{stderr} {stdout}")[-600:]
        if _looks_like_wall(detail):
            raise _wall(detail, "yt-dlp")
        raise XiazaiError(
            f"yt-dlp 没下成（{detail or '没说明原因'}）。可以重试一次；"
            "反复不行就把视频保存到本地，再运行 python3 xiazai.py --probe <本地视频> 校验。"
        )
    fields = _ytdlp_fields(stdout)
    produced: list[Path] = []
    located = fields.get("filepath") or ""
    if located and Path(located).is_file():
        produced.append(Path(located))
    if not produced and out.is_dir():
        produced = [
            item
            for item in out.iterdir()
            if item.is_file() and item.name not in before and item.suffix.lower() in VIDEO_SUFFIXES
        ]
        produced.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    if not produced:
        raise XiazaiError("yt-dlp 跑完了，却没找到它下回来的视频文件。看看它存到了哪里，或把视频保存到本地再来。")
    return produced[0], fields


def _wall_or_not_ready(label: str, detail: str) -> NeedLocalFileError:
    return NeedLocalFileError(
        f"{label}页面没有给出可播放的视频地址（{detail}）。"
        "可以在 App 里把这条视频保存到本地，再运行 python3 xiazai.py --probe <本地视频> 校验后继续。"
    )


DOUYIN_SNAPSHOT_JS = """
() => {
  const meta = (key) => {
    const node = document.querySelector(`meta[property="${key}"], meta[name="${key}"]`);
    return node ? node.content : "";
  };
  const videos = Array.from(document.querySelectorAll("video"));
  const sources = videos.flatMap((video) => [
    video.currentSrc || "", video.src || "",
    ...Array.from(video.querySelectorAll("source")).map((item) => item.src || ""),
  ]).filter(Boolean);
  const authorLinks = Array.from(document.querySelectorAll('a[href*="/user/"]'))
    .map((node) => ({href: node.getAttribute("href") || "", text: (node.textContent || "").trim()}))
    .filter((item) => item.href && !item.href.endsWith("/user/self") && item.text && item.text !== "我的");
  const counts = new Map();
  for (const item of authorLinks) {
    const current = counts.get(item.href) || {text: item.text, count: 0};
    current.count += 1;
    current.text = current.text || item.text;
    counts.set(item.href, current);
  }
  const author = Array.from(counts.values()).sort((a, b) => b.count - a.count)[0]?.text || "";
  const published = (document.body?.innerText || "").match(/发布时间[：:]\\s*(\\d{4}-\\d{1,2}-\\d{1,2}\\s+\\d{1,2}:\\d{2})/);
  const resources = performance.getEntriesByType("resource")
    .map((entry) => entry.name)
    .filter((url) => /douyinvod|aweme.*\\.mp4|\\/video\\/tos\\//i.test(url));
  return {
    title: meta("og:title") || meta("twitter:title") || document.title.replace(/\\s*-\\s*抖音\\s*$/, "").trim(),
    description: meta("og:description") || meta("description") || "",
    author,
    published_at: published ? published[1] : "",
    canonical: document.querySelector('link[rel="canonical"]')?.href || location.href,
    sources,
    resources,
  };
}
"""


def _douyin_streams(snapshot: Mapping[str, Any], response_urls: list[str]) -> dict[str, str]:
    """抖音页面给出的一堆地址里挑能下的：一条完整的，或分离的一条视频流加一条音频流。临时直链只在内存里用。"""
    sources = snapshot.get("sources")
    resources = snapshot.get("resources")
    every: list[str] = [str(item or "").strip() for item in (sources if isinstance(sources, list) else [])]
    every += [str(item or "").strip() for item in (resources if isinstance(resources, list) else [])]
    every += response_urls

    def usable(address: str) -> bool:
        return address.startswith(("http://", "https://")) and "douyinvod.com" in address

    def best(segment: str) -> str:
        ranked: list[tuple[int, str]] = []
        for address in every:
            if not usable(address) or segment not in address:
                continue
            matched = re.search(r"[?&]br=(\d+)", address)
            ranked.append((int(matched.group(1)) if matched else 0, address))
        return max(ranked, default=(0, ""))[1]

    direct = next(
        (
            address
            for address in every
            if usable(address)
            and "media-video" not in address
            and "media-audio" not in address
            and "douyinstatic.com" not in address
            and "byteeffecttos.com" not in address
        ),
        "",
    )
    return {"direct": direct, "video": best("media-video"), "audio": best("media-audio")}


def _save_body(body: bytes, destination: Path, what: str) -> None:
    if len(body) < MIN_VIDEO_BYTES:
        raise NeedLocalFileError(f"{what}太小（{len(body)} 字节），像是占位动画或验证拦截。请把视频保存到本地再来。")
    atomic.write(destination, body)


def _mux_streams(ffmpeg: str, video: bytes, audio: bytes, destination: Path) -> None:
    video_part = destination.with_name(destination.name + ".video.part")
    audio_part = destination.with_name(destination.name + ".audio.part")
    merged = destination.with_name(destination.name + ".part")
    try:
        video_part.write_bytes(video)
        audio_part.write_bytes(audio)
        code, _, stderr = _run_tool(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(video_part),
                "-i",
                str(audio_part),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(merged),
            ]
        )
        if code != 0 or not merged.is_file() or merged.stat().st_size < MIN_VIDEO_BYTES:
            raise XiazaiError(
                f"ffmpeg 没能把抖音的视频和声音合到一起（{_clean_text(stderr)[-200:] or '没说明原因'}）。"
                "可以重试一次，或把视频保存到本地再来。"
            )
        os.replace(merged, destination)
    finally:
        video_part.unlink(missing_ok=True)
        audio_part.unlink(missing_ok=True)
        merged.unlink(missing_ok=True)


def _douyin_in_browser(
    url: str, out: Path, content_id: str, playwright_module: Any, profile: Path | None, login: bool, wait_seconds: int
) -> dict[str, Any]:
    """用访客浏览器打开抖音页面，监听 douyinvod.com 直链或分离音视频流并下载。"""
    out.mkdir(parents=True, exist_ok=True)
    chrome = find_browser()
    ffmpeg = find_tool("ffmpeg")
    response_urls: list[str] = []

    def on_response(response: Any) -> None:
        headers = getattr(response, "headers", None) or {}
        if getattr(response, "status", 0) not in (200, 206):
            return
        resp_url = str(getattr(response, "url", ""))
        content_type = str(headers.get("content-type", "")).lower()
        if "douyinvod.com" in resp_url and (
            "video" in content_type or "audio" in content_type or "media-video" in resp_url or "media-audio" in resp_url
        ):
            response_urls.append(resp_url)

    try:
        with playwright_module.sync_playwright() as playwright:
            arguments = ["--mute-audio"]
            browser: Any = None
            if profile is not None:
                context = playwright.chromium.launch_persistent_context(
                    str(profile),
                    executable_path=chrome,
                    headless=not login,
                    user_agent=DESKTOP_UA,
                    viewport={"width": 1440, "height": 1000},
                    locale="zh-CN",
                    args=arguments,
                )
                page = context.pages[0] if context.pages else context.new_page()
            else:
                options: dict[str, Any] = {"headless": not login, "args": arguments}
                if chrome:
                    options["executable_path"] = chrome
                browser = playwright.chromium.launch(**options)
                context = browser.new_context(user_agent=DESKTOP_UA, viewport={"width": 1440, "height": 1000}, locale="zh-CN")
                page = context.new_page()
            try:
                page.on("response", on_response)
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                snapshot: dict[str, Any] = {}
                streams = {"direct": "", "video": "", "audio": ""}
                deadline = time.monotonic() + wait_seconds
                while True:
                    snapshot = _mapping(page.evaluate(DOUYIN_SNAPSHOT_JS))
                    streams = _douyin_streams(snapshot, response_urls)
                    if streams["direct"] or (streams["video"] and streams["audio"]) or time.monotonic() >= deadline:
                        break
                    page.wait_for_timeout(1000)
                if not (streams["direct"] or (streams["video"] and streams["audio"])) and wait_seconds > 0:
                    try:
                        page.locator("video").first.click(timeout=5000)
                    except Exception:  # noqa: BLE001
                        pass
                    page.wait_for_timeout(3000)
                    snapshot = _mapping(page.evaluate(DOUYIN_SNAPSHOT_JS))
                    streams = _douyin_streams(snapshot, response_urls)

                landed = str(snapshot.get("canonical") or "")
                page_url = getattr(page, "url", "")
                page_url_str = page_url if isinstance(page_url, str) else ""
                resolved_id = (
                    douyin_extract_aweme_id(landed)
                    or douyin_extract_aweme_id(page_url_str)
                    or content_id
                )
                content_id = resolved_id
                if not content_id:
                    raise _wall_or_not_ready("抖音", "页面没解析出作品 ID")

                if not (streams["direct"] or (streams["video"] and streams["audio"])):
                    raise _wall_or_not_ready("抖音", "页面未放出可播放流")
                headers = {"Referer": f"https://www.douyin.com/video/{content_id}", "User-Agent": DESKTOP_UA}
                destination = out / f"douyin-{content_id}.mp4"
                if streams["direct"]:
                    answer = context.request.get(streams["direct"], headers=headers, timeout=120000)
                    if not getattr(answer, "ok", False):
                        raise _wall_or_not_ready("抖音", f"视频地址被拒（HTTP {getattr(answer, 'status', '不详')}）")
                    _save_body(bytes(answer.body()), destination, "抖音给的视频")
                    method = "browser_direct"
                else:
                    if not ffmpeg:
                        raise XiazaiError("抖音把视频和声音分开了，合成一个文件要用 ffmpeg。先装 ffmpeg，或把视频保存到本地再来。")
                    video_answer = context.request.get(streams["video"], headers=headers, timeout=120000)
                    audio_answer = context.request.get(streams["audio"], headers=headers, timeout=120000)
                    if not getattr(video_answer, "ok", False) or not getattr(audio_answer, "ok", False):
                        raise _wall_or_not_ready("抖音", "视频或声音的地址被拒")
                    _mux_streams(ffmpeg, bytes(video_answer.body()), bytes(audio_answer.body()), destination)
                    method = "browser_mux"
            finally:
                context.close()
                if browser is not None:
                    browser.close()
    except XiazaiError:
        raise
    except Exception as error:  # noqa: BLE001 —— 浏览器起不来、页面打不开：说成一句人话
        raise _browser_failed(error) from error

    probed = _verify_media(destination)
    meta = build_metadata(
        platform="douyin",
        content_id=content_id,
        url=f"https://www.douyin.com/video/{content_id}",
        title=str(snapshot.get("title") or f"抖音视频 {content_id}"),
        author=str(snapshot.get("author") or ""),
        metrics={},
        media_path=destination,
        method=method,
        extra={
            "description": str(snapshot.get("description") or ""),
            "published_at": str(snapshot.get("published_at") or ""),
            **probed,
        },
    )
    write_download_json(out, meta)
    return meta


def download_douyin(
    url: str,
    out: Path,
    browser_profile: Path | None = None,
    *,
    login: bool = False,
    wait_seconds: int | None = None,
    ratio: str = "1080p",
    cookies_from_browser: str | None = None,
    opener: Any = None,
) -> dict[str, Any]:
    """抖音三层顺序下载（复用野蛮姐原版双路法）：

    1. 第一优先：免登录 SSR 分享页无水印直下（纯标准库，支持 v.douyin.com 短链，无水印太小自动回退水印版）；
    2. 第二兜底：Playwright 访客浏览器直抓（douyinvod.com 直链或分离音视频流经 ffmpeg 合并）；
    3. 第三兜底：本机 yt-dlp（支持显式指定 cookies_from_browser）；全失败时请会员提供本地视频文件。
    """
    target = share_target(url)
    target_ratio = _normalize_douyin_ratio(ratio)
    http = opener if opener is not None else _default_opener()
    aweme_id = douyin_extract_aweme_id(target)
    tried_errors: list[str] = []

    # 1) 第一优先：SSR 分享页免登录无水印直下
    try:
        if not aweme_id:
            aweme_id = douyin_resolve_aweme_id(target, opener=http)
        return _download_douyin_ssr_by_id(aweme_id, out, ratio=target_ratio, opener=http)
    except XiazaiError as error:
        tried_errors.append(f"免登录 SSR 直下未成功（{_clean_text(str(error))}）")

    browser_target = f"https://www.douyin.com/video/{aweme_id}" if aweme_id else target

    # 2) 第二兜底：Playwright 访客浏览器直抓
    playwright_module = _import_playwright()
    if playwright_module is not None:
        profile = browser_profile if browser_profile is not None else (out / ".mmb-douyin-profile" if login else None)
        wait = wait_seconds if wait_seconds is not None else (LOGIN_WAIT_SECONDS if login else PAGE_WAIT_SECONDS)
        if login:
            _say("抖音：马上弹出浏览器窗口；如需登录或验证，请在窗口里完成后继续。")
        try:
            return _douyin_in_browser(browser_target, out, aweme_id, playwright_module, profile, login, wait)
        except XiazaiError as error:
            tried_errors.append(f"访客浏览器直抓未成功（{_clean_text(str(error))}）")

    # 3) 第三兜底：本机 yt-dlp（支持可选 cookies_from_browser）
    ytdlp = find_tool("yt-dlp")
    if ytdlp is not None:
        out.mkdir(parents=True, exist_ok=True)
        try:
            media, fields = _yt_dlp_download(
                ytdlp, browser_target, out, cookies_from_browser=cookies_from_browser
            )
            resolved_id = aweme_id or fields.get("id") or (media.stem if CONTENT_ID.match(media.stem) else _safe_id(media.stem))
            probed = _verify_media(media)
            meta = build_metadata(
                platform="douyin",
                content_id=resolved_id,
                url=f"https://www.douyin.com/video/{resolved_id}",
                title=fields.get("title") or media.stem,
                author=fields.get("uploader") or "",
                metrics=_ytdlp_metrics(fields),
                media_path=media,
                method="yt-dlp",
                extra={"published_at": _published_at(fields), **probed},
            )
            write_download_json(out, meta)
            return meta
        except XiazaiError as error:
            tried_errors.append(f"yt-dlp 未成功（{_clean_text(str(error))}）")

    missing_tools: list[str] = []
    if playwright_module is None:
        missing_tools.append("Playwright")
    if ytdlp is None:
        missing_tools.append("yt-dlp")
    hint = f"（本机未检测到 {' / '.join(missing_tools)}，如需兜底可按需安装）" if missing_tools else ""
    summary = "；".join(tried_errors)
    raise NeedLocalFileError(
        f"抖音这条视频自动下载没拿下来：{summary}{hint}。"
        "可以在抖音 App 里把视频保存到本地，再把本地文件发过来继续（python3 xiazai.py --probe <本地视频> --link \"原链接\"）。"
    )


# ---- 视频号：Playwright 专用浏览器窗口 ----


YUANBAO_URL = "https://yuanbao.tencent.com/"
CHANNELS_REFERER = "https://channels.weixin.qq.com/"

# 在元宝页面里替会员问一句「这条分享链接能播吗」。只在浏览器页面里执行，不属于任何交付物页面。
YUANBAO_PARSE_JS = """
async (shareUrl) => {
  const response = await fetch('/api/weixin/get_parse_result', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({type: 'video_channel_url', url: shareUrl, scene: 1}),
  });
  return {status: response.status, text: await response.text()};
}
"""


def _yuanbao_parse(page: Any, share_url: str) -> dict[str, Any]:
    """问元宝一次。能播就返回它给的那份数据（里面有可播放页的地址），不能就返回空的——不猜原因、不重试。"""
    try:
        answer = _mapping(page.evaluate(YUANBAO_PARSE_JS, share_url))
        if answer.get("status") != 200:
            return {}
        payload = _mapping(json.loads(str(answer.get("text") or "")))
    except Exception:  # noqa: BLE001 —— 页面没准备好、回的不是 JSON，都只当「这次还没成」
        return {}
    data = _mapping(payload.get("data"))
    return dict(data) if str(data.get("playable_url") or "").strip() else {}


def _wait_for_login(page: Any, share_url: str, timeout: int) -> dict[str, Any]:
    """会员带 --login：专用窗口已经打开，让会员自己登录；这边隔一会儿问一次，问到能播为止，最多等 timeout 秒。"""
    try:
        login = page.get_by_role("button", name="登录", exact=True)
        if login.count():
            login.first.click(timeout=8000)
    except Exception:  # noqa: BLE001 —— 没有登录按钮（已经登录过）就不管
        pass
    deadline = time.monotonic() + timeout
    while True:
        data = _yuanbao_parse(page, share_url)
        if data or time.monotonic() >= deadline:
            return data
        page.wait_for_timeout(1500)


def _media_url_from_page(page: Any, captured: list[str]) -> str:
    """可播放页上的视频地址：先看页面上的 <video>，没有再看它自己加载过的媒体响应。"""
    videos = page.locator("video")
    for index in range(int(videos.count())):
        try:
            found = str(videos.nth(index).evaluate("(video) => video.currentSrc || video.src || ''") or "")
        except Exception:  # noqa: BLE001
            found = ""
        if found:
            return found
    for address in reversed(captured):
        if "stodownload" in address or "video" in address:
            return address
    return ""


def download_shipinhao(
    url: str,
    out: Path,
    browser_profile: Path | None = None,
    *,
    login: bool = False,
    login_timeout: int = LOGIN_WAIT_SECONDS,
) -> dict[str, Any]:
    """视频号：用 Playwright 专用浏览器窗口解析分享链接、监听媒体直链并下载。

    需要登录态时可加 --login 在专用窗口里扫码登录一次，后续复用该目录；互动量拿不到时 metrics 留空字典。
    """
    target = share_target(url)
    matched = SHIPINHAO_SHARE.match(target)
    content_id = matched.group(1) if matched else ""
    if not content_id:
        raise XiazaiError("只认 https://weixin.qq.com/sph/<一串字符> 这样的视频号分享链接。请在微信里重新点「复制链接」。")
    share_url = f"https://weixin.qq.com/sph/{content_id}"
    playwright_module = _import_playwright()
    if playwright_module is None:
        raise playwright_missing("视频号")
    chrome = find_browser()
    profile = browser_profile if browser_profile is not None else out / ".mmb-shipinhao-profile"
    out.mkdir(parents=True, exist_ok=True)

    try:
        with playwright_module.sync_playwright() as playwright:
            window = playwright.chromium.launch_persistent_context(
                str(profile),
                executable_path=chrome,
                headless=not login,
                user_agent=DESKTOP_UA,
                viewport={"width": 1280, "height": 900},
                locale="zh-CN",
            )
            try:
                page = window.pages[0] if window.pages else window.new_page()
                page.goto(YUANBAO_URL, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(1200)
                data = _yuanbao_parse(page, share_url)
                if not data and login:
                    _say("视频号：马上弹出一个专用浏览器窗口。请你在里面登录腾讯元宝（扫码），登录状态只存在这个专用目录里。")
                    data = _wait_for_login(page, share_url, login_timeout)
            finally:
                window.close()
            if not data:
                raise NeedLocalFileError(
                    "视频号这条暂时解析不出来：多半是专用窗口里还没登录（视频号的分享链接要经腾讯元宝解析）。"
                    "两条路：运行时加 --login，会弹出专用窗口扫码登录一次，以后不用再登；"
                    "或者直接在微信里把视频保存到本地，再把文件交过来。"
                )

            playable = str(data.get("playable_url") or "")
            captured: list[str] = []

            def on_response(response: Any) -> None:
                headers = getattr(response, "headers", None) or {}
                address = str(getattr(response, "url", ""))
                kind = str(headers.get("content-type", "")).lower()
                if "stodownload" in address or "finder.video.qq.com" in address or "video/mp4" in kind:
                    captured.append(address)

            browser = playwright.chromium.launch(executable_path=chrome, headless=True)
            try:
                phone = browser.new_context(
                    user_agent=MOBILE_UA,
                    viewport={"width": 430, "height": 932},
                    device_scale_factor=3,
                    is_mobile=True,
                    has_touch=True,
                    locale="zh-CN",
                )
                try:
                    screen = phone.new_page()
                    screen.on("response", on_response)
                    screen.goto(playable, wait_until="domcontentloaded", timeout=60000)
                    screen.wait_for_timeout(9500)
                    media_url = _media_url_from_page(screen, captured)
                    if not media_url:
                        try:
                            screen.mouse.click(215, 466)
                            screen.wait_for_timeout(3000)
                            media_url = _media_url_from_page(screen, captured)
                        except Exception:  # noqa: BLE001 —— 点不到播放按钮也不硬来
                            media_url = ""
                finally:
                    phone.close()
            finally:
                browser.close()
    except XiazaiError:
        raise
    except Exception as error:  # noqa: BLE001 —— 浏览器起不来、页面打不开：说成一句人话
        raise _browser_failed(error) from error

    if not media_url:
        raise NeedLocalFileError(
            "视频号这条解析出来了，但页面没给出可下载的视频地址。"
            "可以在微信里把视频保存到本地，再运行 python3 xiazai.py --probe <本地视频> 校验后继续。"
        )
    description = str(data.get("desc") or "").strip()
    destination = out / f"shipinhao-{content_id}.mp4"
    size = _download_bytes(
        _default_opener(), media_url, destination, referer=CHANNELS_REFERER, user_agent=MOBILE_UA
    )
    probed = _verify_media(destination)
    probed.setdefault("size", size)
    export_id = data.get("wx_export_id")
    meta = build_metadata(
        platform="shipinhao",
        content_id=content_id,
        url=share_url,
        title=description or f"视频号 {content_id}",
        author=str(data.get("author") or ""),
        metrics=None,  # 视频号的互动量这里拿不到：留空，不报错
        media_path=destination,
        method="yuanbao_playable_page",
        extra={"description": description, **probed},
    )
    if export_id not in (None, ""):
        meta["download"]["export_id"] = str(export_id)
    write_download_json(out, meta)
    return meta


# ---- B站 / 其他公开链接 ----


def download_generic(
    url: str,
    out: Path,
    *,
    cookies_from_browser: str | None = None,
) -> dict[str, Any]:
    """B站与其他公开链接：用 yt-dlp 下；一眼就是视频直链的，没有 yt-dlp 也能用标准库直接下。"""
    target = share_target(url)
    parts = urlsplit(target)
    tail = parts.path.rstrip("/").rsplit("/", 1)[-1]
    ytdlp = find_tool("yt-dlp")

    if ytdlp is None:
        if parts.path.lower().endswith(VIDEO_SUFFIXES):
            out.mkdir(parents=True, exist_ok=True)
            stem = Path(tail).stem or "video"
            destination = out / f"{stem}{Path(tail).suffix.lower()}"
            size = _download_bytes(_default_opener(), target, destination, referer="")
            probed = _verify_media(destination)
            probed.setdefault("size", size)
            meta = build_metadata(
                platform="other",
                content_id=_safe_id(stem),
                url=target,
                title=stem,
                author="",
                metrics={},
                media_path=destination,
                method="http_direct",
                extra=probed,
            )
            write_download_json(out, meta)
            return meta
        raise XiazaiError(
            "这个平台的下载需要本机装有 yt-dlp（来源 " + YTDLP_URL + "）。"
            "装完把 AI 软件关了重开再试，或者直接把视频保存到本地再来。"
        )

    out.mkdir(parents=True, exist_ok=True)
    media, fields = _yt_dlp_download(ytdlp, target, out, cookies_from_browser=cookies_from_browser)
    content_id = media.stem if CONTENT_ID.match(media.stem) else _safe_id(tail)
    probed = _verify_media(media)
    meta = build_metadata(
        platform="other",
        content_id=content_id,
        url=target,
        title=fields.get("title") or media.stem,
        author=fields.get("uploader") or "",
        metrics=_ytdlp_metrics(fields),
        media_path=media,
        method="yt-dlp",
        extra={"published_at": _published_at(fields), **probed},
    )
    write_download_json(out, meta)
    return meta


def _safe_id(text: str) -> str:
    """作品 ID 只留字母、数字、连字符和下划线（统一元数据契约的要求）；别的字符换成下划线。"""
    cleaned = re.sub(r"[^0-9A-Za-z_-]+", "_", text).strip("_")
    return cleaned or "video"


# ---- 统一元数据契约：download.json ----


def _clean_metadata(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """一份统一元数据里要给人看的文字过一遍脱敏。作品 ID、本地文件路径、时间这些原样留着。"""
    clean: dict[str, Any] = dict(metadata)
    for name in TEXT_FIELDS:
        value = clean.get(name)
        if isinstance(value, str):
            clean[name] = _clean_text(value)
    metrics = clean.get("metrics")
    if isinstance(metrics, Mapping):
        clean["metrics"] = {
            _clean_text(str(key)): (_clean_text(str(item)) if isinstance(item, str) else item)
            for key, item in metrics.items()
        }
    return clean


def build_metadata(
    *,
    platform: str,
    content_id: str,
    url: str,
    title: str,
    author: str,
    metrics: Mapping[str, Any] | None,
    media_path: Path,
    method: str,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """摆出统一元数据（就是 download.json 的内容）。

    契约：platform / content_id / url / title / author / metrics / media / downloaded_at；
    另带 source_url（跟 url 同一个意思，拆解那边的老契约认这个名字）与 download（这一趟怎么下来的）。
    metrics 拿不到时就是空字典，不报错。文字字段在这里就抹净，所以返回值可以直接给人看。
    """
    more = dict(extra or {})
    media: dict[str, Any] = {"path": str(media_path.resolve())}
    for name in ("duration", "width", "height", "codec", "size", "container", "has_audio", "images"):
        if more.get(name) is not None:
            media[name] = more[name]
    download: dict[str, Any] = {"method": method}
    if "verified" in more:
        download["verified"] = bool(more["verified"])
    payload: dict[str, Any] = {
        "schema_version": 1,
        "platform": platform,
        "content_id": content_id,
        "video_key": f"{platform}-{content_id}",
        "url": url,
        "source_url": url,
        "title": title,
        "author": author,
        "metrics": dict(metrics) if isinstance(metrics, Mapping) else {},
        "media": media,
        "download": download,
        "downloaded_at": _now(),
    }
    for name in ("description", "published_at"):
        if isinstance(more.get(name), str) and str(more[name]).strip():
            payload[name] = str(more[name])
    return _clean_metadata(payload)


def write_download_json(out: Path, metadata: Mapping[str, Any]) -> Path:
    """把统一元数据写进 out/download.json：先整份过一遍脱敏，再原子落盘（不会留下写了一半的文件）。"""
    out.mkdir(parents=True, exist_ok=True)
    target = out / "download.json"
    clean = _clean_metadata(dict(metadata))
    atomic.write(target, (json.dumps(clean, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return target


# ---- 一个入口：按平台分发 ----


def run_download(
    url: str,
    out: Path,
    browser_profile: Path | None,
    *,
    login: bool = False,
    login_timeout: int = LOGIN_WAIT_SECONDS,
    ratio: str = "1080p",
    cookies_from_browser: str | None = None,
) -> dict[str, Any]:
    """按平台把一条分享文字或链接交给对应的下载实现，返回统一元数据（也会落盘成 download.json）。"""
    target = share_target(url)
    host = (urlsplit(target).hostname or "").lower()
    if _host_is(host, "xiaohongshu.com", "xhslink.com", "rednote.com"):
        return download_xiaohongshu(target, out)
    if _host_is(host, "douyin.com", "iesdouyin.com", "douyinvod.com"):
        return download_douyin(
            target,
            out,
            browser_profile,
            login=login,
            wait_seconds=login_timeout if login else None,
            ratio=ratio,
            cookies_from_browser=cookies_from_browser,
        )
    if _host_is(host, "weixin.qq.com", "channels.weixin.qq.com"):
        return download_shipinhao(target, out, browser_profile, login=login, login_timeout=login_timeout)
    return download_generic(target, out, cookies_from_browser=cookies_from_browser)


__all__ = [
    "DOUYIN_RATIOS",
    "DOUYIN_SSR_MIN_BYTES",
    "EXIT_NEED_LOCAL_FILE",
    "IOS_SAFARI_UA",
    "NeedLocalFileError",
    "build_metadata",
    "browser_candidates",
    "douyin_extract_aweme_id",
    "douyin_nowm_url",
    "douyin_parse_share_page",
    "douyin_resolve_aweme_id",
    "download_douyin",
    "download_douyin_ssr",
    "download_generic",
    "download_shipinhao",
    "download_xiaohongshu",
    "find_browser",
    "resolve_redirect",
    "run_download",
    "share_target",
    "write_download_json",
    "xhs_extract_initial_state",
]
