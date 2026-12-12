"""下载：一条公开分享链接 → 本地视频 + 统一元数据。一个入口，内部按内容平台适配。

这个版本是**合规骨架**，只做能在离线状态下验证的三件事：

- 解析公开分享链接，认出平台与作品 ID；短链与推荐流不接，也不发任何网络请求。
- 校验下载回来的媒体：拒绝推荐流页、占位动画、错误作品 ID，以及时长/编码/尺寸异常的媒体。
- 维护统一元数据契约 ``platform / content_id / author / metrics / media``——下游拆解只认这一份。

真正的下载交给**会员自己安装的外部工具**（例如 yt-dlp、XHS-Downloader）。本包不带任何外部下载工具，
不复制第三方源码；GPL 工具只按「会员自装的外部程序」对待。平台的登录墙、验证码与反爬一律不绕过：
挡着就如实说明、降级让会员保存到本地再来。

凭据纪律：不读取、不导出、不保存会员浏览器里的 Cookie、会话或令牌；带 token 的查询参数与临时直链
在离开输入的那一刻就被剥掉，落盘前再统一过一遍 ``redact``。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast
from urllib.parse import SplitResult, parse_qs, urlsplit, urlunsplit

from . import brain, redact
from .links import show
from .usage import Parser

# 统一元数据契约的版本号。字段变了才加一；下游按它判断能不能读。
SCHEMA_VERSION = 1

# 三种路线：本包自己做的、会员自己装外部工具做的、以及暂不支持的。
ROUTE_AVAILABLE = "可用"
ROUTE_EXTERNAL = "需外部工具"
ROUTE_UNSUPPORTED = "暂不支持"

# 媒体校验的门槛。数字是保守的「像不像一条能拆解的作品」，不是平台规则。
MIN_DURATION = 1.0
MAX_DURATION = 3 * 60 * 60
MIN_SIZE = 64 * 1024
MIN_SIDE = 240
MAX_SIDE = 7680
ALLOWED_CODECS = frozenset({"h264", "hevc", "av1", "vp9", "vp8", "mpeg4"})

# 平台没下发视频时常见的占位动画文件名（来源：团队研究档案的本机实测）。
PLACEHOLDER_NAMES = frozenset({"uuu_265.mp4", "placeholder.mp4"})

# 一次分享文字里可能有多段话；只取第一个 http(s) 链接。中文标点可能紧贴着链接，一起剪掉。
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"'，。！？；、）】》]+", re.IGNORECASE)
TRAILING_PUNCTUATION = ".,;:!?)]}>，。；：！？）】》」』"

# 一眼就是媒体直链的网址：主机名或后缀命中就把整条链接抹掉，别让临时直链进任何输出。
MEDIA_HOST_MARKERS = ("douyinvod.com", "bytecdn", "xhscdn.com", "sns-video", "bilivideo.com", "googlevideo.com")
MEDIA_SUFFIXES = (".mp4", ".m3u8", ".flv", ".ts", ".mov", ".webm", ".mp3", ".m4a")
HIDDEN_LINK = "<临时直链已隐去>"

# 只有这两个站点的视频 ID 在查询参数 v= 里；其他查询参数（签名、来源标记）照旧一律丢掉。
SAFE_QUERY_HOSTS = ("youtube.com", "youtu.be")

# 其他平台的链接里，这些路径段一看就是首页/搜索/推荐流，不是一条作品。
GENERIC_FEED_SEGMENTS = frozenset(
    {"", "discover", "discovery", "hot", "recommend", "trending", "search", "results", "feed", "home", "explore", "user"}
)

# 元数据里必须有的五项，以及媒体那一项里必须有的键。
META_FIELDS = ("platform", "content_id", "author", "metrics", "media")
MEDIA_FIELDS = ("path", "duration", "width", "height", "codec", "size")

# 内容 ID 的形状：各平台各有各的样子，但都落在字母数字、连字符与下划线里。
CONTENT_ID = re.compile(r"^[0-9A-Za-z_-]{2,128}$")

# 外部工具的检测与说明。本包只检测、只告诉会员怎么装，不替会员下载。
TOOLS: tuple[tuple[str, str, str], ...] = (
    ("ffmpeg", "校验下载回来的媒体、后续拆解要用", "https://ffmpeg.org/download.html"),
    ("ffprobe", "量时长、编码与尺寸（通常跟 ffmpeg 一起装）", "https://ffmpeg.org/download.html"),
    ("yt-dlp", "抖音与其他平台的下载（会员自装）", "https://github.com/yt-dlp/yt-dlp#installation"),
)

XHS_DOWNLOADER_URL = "https://github.com/JoeanAmier/XHS-Downloader"
YTDLP_URL = "https://github.com/yt-dlp/yt-dlp"

# 工作日志里的「谁」：下载校验完一趟，日志写「下载：……」。
LOG_ACTOR = "下载"


class XiazaiError(Exception):
    """这一趟下载做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Platform:
    """一个内容平台的下载能力。平台差异是数据，解析与降级都照它走。"""

    key: str
    label: str
    hosts: tuple[str, ...]
    short_hosts: tuple[str, ...]
    path_patterns: tuple[re.Pattern[str], ...]
    parse_status: str
    download_status: str
    tool: str
    note: str
    degrade: str


DOUYIN = Platform(
    key="douyin",
    label="抖音",
    hosts=("douyin.com", "iesdouyin.com"),
    short_hosts=("v.douyin.com",),
    path_patterns=(re.compile(r"^/(?:share/)?video/([0-9A-Za-z_-]{6,})$"),),
    parse_status=ROUTE_AVAILABLE,
    download_status=ROUTE_EXTERNAL,
    tool="yt-dlp",
    note=(
        "完整链接可离线解析；下载用 yt-dlp（开源，来源 "
        f"{YTDLP_URL}），能不能下取决于平台，弹登录或验证码时不绕过。"
    ),
    degrade=(
        "抖音的下载需要你先自装 yt-dlp（开源，来源 "
        f"{YTDLP_URL}）。平台可能要求登录或弹验证码——那种情况我们不会帮你绕过；"
        "可以在抖音 App 里把视频保存到本地，再从本地文件继续。没有工具就到 yt-dlp 的页面获取，别在这里反复试。"
    ),
)

XIAOHONGSHU = Platform(
    key="xiaohongshu",
    label="小红书",
    hosts=("xiaohongshu.com",),
    short_hosts=("xhslink.com",),
    path_patterns=(re.compile(r"^/(?:explore|discovery/item)/([0-9A-Za-z_-]{6,})$"),),
    parse_status=ROUTE_AVAILABLE,
    download_status=ROUTE_EXTERNAL,
    tool="XHS-Downloader",
    note=(
        "完整链接可离线解析（带 token 的查询参数只在输入里用完就丢，不写进任何输出）；下载用会员自装的 "
        f"XHS-Downloader（GPL-3.0，来源 {XHS_DOWNLOADER_URL}），本包不带、也不复制它的代码。"
    ),
    degrade=(
        "小红书的下载需要你先自装 XHS-Downloader（GPL-3.0，开源，来源 "
        f"{XHS_DOWNLOADER_URL}）。本包不带它、也不复制它的代码；没有它就在小红书 App 里点「保存到相册」，"
        "再把文件拿到这里。平台要登录或验证码时我们不绕过，别在这里反复试。"
    ),
)

SHIPINHAO = Platform(
    key="shipinhao",
    label="视频号",
    hosts=("weixin.qq.com", "channels.weixin.qq.com"),
    short_hosts=(),
    path_patterns=(re.compile(r"^/sph/([0-9A-Za-z_-]{6,})$"),),
    parse_status=ROUTE_AVAILABLE,
    download_status=ROUTE_UNSUPPORTED,
    tool="",
    note="完整链接可离线解析；下载需要真实微信登录态，v1 不做自动化，暂不支持。",
    degrade=(
        "视频号的下载暂不支持：它需要真实微信登录态，v1 不做自动化，也不绕过登录。"
        "请在微信里把视频保存到本地，再从本地文件继续拆解。"
    ),
)

OTHER = Platform(
    key="other",
    label="其他平台",
    hosts=(),
    short_hosts=(),
    path_patterns=(),
    parse_status=ROUTE_AVAILABLE,
    download_status=ROUTE_EXTERNAL,
    tool="yt-dlp",
    note=f"不认识的平台一律按「其他」处理；下载用 yt-dlp（开源，来源 {YTDLP_URL}），能不能下取决于平台。",
    degrade=(
        "这个平台的下载需要你先自装 yt-dlp（开源，来源 "
        f"{YTDLP_URL}）。没有它就到 yt-dlp 的页面获取，别在这里反复试；平台要登录或验证码时我们不绕过。"
    ),
)

PLATFORMS: tuple[Platform, ...] = (DOUYIN, XIAOHONGSHU, SHIPINHAO, OTHER)
PLATFORM_BY_KEY = {platform.key: platform for platform in PLATFORMS}


@dataclass(frozen=True)
class Target:
    """一条公开分享链接里认出的一条作品。"""

    platform: str
    label: str
    content_id: str
    url: str


@dataclass(frozen=True)
class MediaProbe:
    """从 ffprobe 的输出里读出来、校验媒体要用的那几项。"""

    filename: str
    duration: float | None
    width: int | None
    height: int | None
    codec: str
    size: int | None
    container: str = ""
    has_audio: bool = False
    content_id: str = ""


# ---- 分享链接：只认完整公开链接；短链不展开，推荐流不接 ----


def _host_matches(host: str, candidates: tuple[str, ...]) -> bool:
    return any(host == candidate or host.endswith("." + candidate) for candidate in candidates)


def _canonical_url(host: str, path: str, query: str = "") -> str:
    """公开链接去掉一切查询参数与片段：token、签名、来源标记都不进输出。

    只有「其他平台」在作品 ID 就在查询参数里时（例如 YouTube 的 `v=`）才带一个只含 ID 的查询。
    """
    return urlunsplit(("https", host, path.rstrip("/") or "/", query, ""))


def _short_link_error(host: str) -> XiazaiError:
    return XiazaiError(
        f"这是短链（{host}），要联网跳一次才知道是哪条作品；这一步骨架不发任何请求。"
        "请在 App 里点「复制链接」拿完整链接，或先把视频保存到本地再继续。"
    )


def _feed_error() -> XiazaiError:
    return XiazaiError(
        "这是平台的推荐流/首页页面，不是某一条作品：请打开具体那条视频，再点「复制链接」。"
        "推荐流里点到的视频经常不是你要的那条，我们不接。"
    )


def _looks_like_feed(path: str) -> bool:
    first = path.strip("/").split("/", 1)[0]
    return first in GENERIC_FEED_SEGMENTS


def parse_share(text: str) -> Target:
    """从分享文字里认出平台与作品 ID。不发请求；短链、推荐流、带账号口令的链接一律拒绝。"""
    found = URL_IN_TEXT.search(text)
    if found is None:
        raise XiazaiError("没找到链接。请把 App 里「复制链接」得到的分享文字原样发来。")

    raw = found.group(0).rstrip(TRAILING_PUNCTUATION)
    try:
        parts = urlsplit(raw)
    except ValueError as error:
        raise XiazaiError("这条链接读不出来，可能被截断了。请重新从 App 里复制一条完整链接。") from error
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise XiazaiError("只认 http(s) 的公开分享链接。请重新从 App 里复制一条完整链接。")
    if parts.username or parts.password:
        raise XiazaiError("链接里带着账号口令，已拒绝。请从 App 里重新复制一条干净的公开链接。")

    host = parts.hostname.lower()
    path = (parts.path or "/").rstrip("/") or "/"
    for platform in PLATFORMS:
        if not platform.hosts:
            continue
        if _host_matches(host, platform.short_hosts):
            raise _short_link_error(host)
        if not _host_matches(host, platform.hosts):
            continue
        for pattern in platform.path_patterns:
            match = pattern.match(path)
            if match is not None:
                return Target(
                    platform=platform.key,
                    label=platform.label,
                    content_id=match.group(1),
                    url=_canonical_url(host, path),
                )
        raise _feed_error() if _looks_like_feed(path) else XiazaiError(
            "认出了平台，但没认出这是哪一条作品。请打开具体那条视频，再点「复制链接」。"
        )

    if _host_matches(host, OTHER.short_hosts):
        raise _short_link_error(host)
    segment = path.strip("/").split("/")[-1] if path.strip("/") else ""
    if not segment or _looks_like_feed(path):
        raise _feed_error()
    # YouTube 这类把作品 ID 放在查询参数里的平台：只取出 v=，其余查询参数（签名、来源标记）一律丢掉。
    query = parse_qs(parts.query)
    in_query = query.get("v", [""])[0]
    if segment in {"watch", "video", "v"}:
        if CONTENT_ID.match(in_query):
            return Target(
                platform=OTHER.key,
                label=OTHER.label,
                content_id=in_query,
                url=_canonical_url(host, path, f"v={in_query}"),
            )
        raise XiazaiError("这条链接里没认出作品 ID。请打开具体那条视频，再复制完整链接。")
    return Target(platform=OTHER.key, label=OTHER.label, content_id=segment, url=_canonical_url(host, path))


def degrade_message(platform: str) -> str:
    """平台能力不可用时，给会员看的中文降级话术。"""
    return PLATFORM_BY_KEY.get(platform, OTHER).degrade


def capability_rows() -> list[str]:
    """平台能力矩阵：每个平台一行，三种路线与中文说明都在里面。"""
    rows: list[str] = []
    for platform in PLATFORMS:
        tool = f"（{platform.tool}）" if platform.tool else ""
        rows.append(
            f"  - {platform.label}（{platform.key}）：分享链接解析 {platform.parse_status}；"
            f"下载 {platform.download_status}{tool}。{platform.note}"
        )
    rows.append(
        "  路线只有三种：本包自己做的「可用」（解析公开链接、校验媒体、整理元数据）；"
        "会员自己装外部工具的「需外部工具」（本包只检测与说明，不复制第三方代码）；"
        "以及需要登录墙、验证码或反爬的「暂不支持」——这些一律不绕过，如实说明并降级。"
    )
    return rows


def tool_report(which: Callable[[str], str | None] = shutil.which) -> list[str]:
    """本机工具检测：在的如实说在，缺的说清怎么装；本包不替会员下载任何东西。"""
    lines: list[str] = []
    for name, purpose, url in TOOLS:
        path = which(name)
        if path:
            lines.append(f"  - {name}：在（{path}）。{purpose}。")
        else:
            lines.append(f"  - {name}：缺。{purpose}；来源 {url}。本包不替你下载，装不装由你决定。")
    lines.append(
        "  - XHS-Downloader：没有统一的命令名，本脚本不猜路径。要用它，照官方 README 自己装、自己运行；"
        f"本包不带它（GPL-3.0，来源 {XHS_DOWNLOADER_URL}）。"
    )
    return lines


def describe_plan(target: Target) -> str:
    """把一个作品的目标说给会员和 agent 听：能做什么、不能做什么、下一步是什么。"""
    platform = PLATFORM_BY_KEY.get(target.platform, OTHER)
    lines = [
        f"认出来了：{platform.label}（{target.platform}）作品 {target.content_id}",
        f"  公开链接：{target.url}",
        f"  分享链接解析：{platform.parse_status}（只认完整公开链接；短链与推荐流不接）。",
    ]
    if platform.download_status == ROUTE_EXTERNAL:
        lines.append(f"  下载：{ROUTE_EXTERNAL} {platform.tool}。{platform.note}")
        if platform.tool != "XHS-Downloader" and shutil.which(platform.tool) is None:
            lines.append(f"  本机现在没有 {platform.tool}。{degrade_message(platform.key)}")
        else:
            lines.append(f"  用 {platform.tool} 时只从上面的官方来源安装；拿到文件后回来校验。")
    else:
        lines.append(f"  下载：{ROUTE_UNSUPPORTED}。{platform.note}")
        lines.append(f"  降级：{degrade_message(platform.key)}")
    lines += [
        "",
        f"拿到文件后运行：python3 xiazai.py --probe <本地视频> --link \"{target.url}\"",
        "下游拆解只认统一元数据契约：platform / content_id / author / metrics / media。",
    ]
    return "\n".join(lines)


# ---- 统一元数据契约 ----


def _safe_text(value: str) -> str:
    """先剥掉文本里所有网址的查询参数（临时直链的签名都在那里），再过 redact。"""
    return redact.redact(strip_url_queries(" ".join(value.split())))


def _is_media_url(parts: SplitResult) -> bool:
    """这条网址是不是媒体直链：known 的 CDN 主机，或路径以媒体后缀结尾。"""
    host = (parts.hostname or "").lower()
    if any(marker in host for marker in MEDIA_HOST_MARKERS):
        return True
    path = parts.path.lower()
    return any(path.endswith(suffix) for suffix in MEDIA_SUFFIXES)


def _clean_netloc(parts: SplitResult) -> str:
    """主机名 + 端口，去掉网址里的账号口令（user:pass@）。"""
    host = parts.hostname or ""
    if not host:
        return ""
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    return f"{host}:{port}" if port else host


def _safe_query(parts: SplitResult) -> str:
    """只保留 YouTube 那种「视频 ID 就在 v= 里」的查询参数；别的一律丢掉。"""
    host = (parts.hostname or "").lower()
    if not any(host == candidate or host.endswith("." + candidate) for candidate in SAFE_QUERY_HOSTS):
        return ""
    video = parse_qs(parts.query).get("v", [""])[0]
    # 视频 ID 很短（YouTube 是 11 位）；太长的多半是令牌，不跟着走。
    return f"v={video}" if len(video) <= 20 and CONTENT_ID.match(video) else ""


def strip_url_queries(text: str) -> str:
    """把文本里每个网址的查询参数与片段去掉；媒体直链整条抹掉，认不出的交给 redact。"""

    def clean(match: re.Match[str]) -> str:
        raw = match.group(0)
        tail = ""
        while raw and raw[-1] in TRAILING_PUNCTUATION:
            tail = raw[-1] + tail
            raw = raw[:-1]
        try:
            parts = urlsplit(raw)
        except ValueError:
            return match.group(0)
        if not parts.scheme or not parts.netloc:
            return match.group(0)
        if _is_media_url(parts):
            return HIDDEN_LINK + tail
        netloc = _clean_netloc(parts)
        if not netloc:
            return match.group(0)
        return urlunsplit((parts.scheme, netloc, parts.path, _safe_query(parts), "")) + tail

    return URL_IN_TEXT.sub(clean, text)


def _scalar(value: object) -> int | float | str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (int, str)):
        return value
    return None


def _whole(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, str):
        try:
            number = float(value.strip())
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def metadata_problems(data: Mapping[str, object]) -> list[str]:
    """统一元数据契约缺了什么、哪儿不对。空列表表示合格。"""
    problems: list[str] = []
    for field in META_FIELDS:
        if field not in data:
            problems.append(f"缺字段 {field}（契约要求 platform / content_id / author / metrics / media 五项都在）。")

    platform = data.get("platform")
    if "platform" in data and (not isinstance(platform, str) or platform not in PLATFORM_BY_KEY):
        problems.append(
            f"platform 要写 {'/'.join(p.key for p in PLATFORMS)} 之一，现在是：{platform!r}。"
        )

    content_id = data.get("content_id")
    if "content_id" in data:
        if not isinstance(content_id, str) or CONTENT_ID.match(content_id) is None:
            problems.append(f"content_id 要是 2–128 个字母、数字、连字符或下划线，现在是：{content_id!r}。")

    author = data.get("author")
    if "author" in data and not isinstance(author, str):
        problems.append(f"author 要写作者名字（认不出可以留空字符串），现在是：{author!r}。")

    metrics = data.get("metrics")
    if "metrics" in data:
        if not isinstance(metrics, Mapping):
            problems.append("metrics 要是一个对象：键是点赞/评论这类指标名，值是数字或短文字。")
        else:
            for key, value in metrics.items():
                if not isinstance(key, str) or not key.strip():
                    problems.append(f"metrics 的键要是不为空的名字，现在是：{key!r}。")
                if _scalar(value) is None:
                    problems.append(f"metrics[{key!r}] 的值要是数字或短文字，现在不是。")
                elif isinstance(value, str) and len(value) > 80:
                    problems.append(f"metrics[{key!r}] 的文字太长了（超过 80 字），像是把正文塞进来了。")

    media = data.get("media")
    if "media" in data:
        if not isinstance(media, Mapping):
            problems.append("media 要是一个对象，写明本地文件路径、时长、宽高、编码与大小。")
        else:
            for field in MEDIA_FIELDS:
                if field not in media:
                    problems.append(f"media 缺字段 {field}。")
            path = media.get("path")
            if isinstance(path, str) and ("://" in path or path.lower().startswith(("http:", "https:"))):
                problems.append("media.path 要写会员电脑上的本地文件，不是网址。")
            elif "path" in media and (not isinstance(path, str) or not path.strip()):
                problems.append("media.path 要写本地文件路径，现在不是一段非空文字。")
            duration = media.get("duration")
            if "duration" in media and (_number(duration) is None or (_number(duration) or 0) <= 0):
                problems.append("media.duration 要写大于 0 的秒数。")
            for field in ("width", "height"):
                value = media.get(field)
                if field in media and (_whole(value) is None or (_whole(value) or 0) <= 0):
                    problems.append(f"media.{field} 要写大于 0 的整数像素。")
            codec = media.get("codec")
            if "codec" in media and (not isinstance(codec, str) or not codec.strip()):
                problems.append("media.codec 要写视频编码名，例如 h264。")
            size = _whole(media.get("size"))
            if "size" in media and (size is None or size < 0):
                problems.append("media.size 要写不小于 0 的字节数。")
    return problems


def normalize_metadata(data: Mapping[str, object]) -> dict[str, object]:
    """照统一契约整理一份元数据，顺带剥掉 token/临时直链；不合格就拒绝。"""
    problems = metadata_problems(data)
    if problems:
        raise XiazaiError("这份元数据不合格：\n" + "\n".join(f"  - {problem}" for problem in problems))

    platform = cast(str, data["platform"])
    content_id = cast(str, data["content_id"])
    author = cast(str, data["author"])
    metrics = cast(Mapping[str, object], data["metrics"])
    media = cast(Mapping[str, object], data["media"])

    normalized: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "platform": platform,
        "platform_label": PLATFORM_BY_KEY[platform].label,
        "content_id": content_id,
        "video_key": f"{platform}-{content_id}",
        "author": _safe_text(author),
        "metrics": {_safe_text(str(key)): _safe_text(value) if isinstance(value, str) else _scalar(value) for key, value in metrics.items()},
        "media": {},
    }
    for key in ("title", "description", "published_at"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            normalized[key] = _safe_text(value)
    source_url = data.get("source_url")
    if isinstance(source_url, str) and source_url.strip():
        normalized["source_url"] = _safe_text(source_url)

    clean_media: dict[str, object] = {
        # 本地路径原样留着：它可能是「13912345678.mp4」这类名字，不能被 redact 当成手机号抹掉。
        "path": cast(str, media["path"]).strip(),
        "duration": _number(media["duration"]),
        "width": _whole(media["width"]),
        "height": _whole(media["height"]),
        "codec": _safe_text(cast(str, media["codec"])),
        "size": _whole(media["size"]),
    }
    container = media.get("container")
    if isinstance(container, str) and container.strip():
        clean_media["container"] = _safe_text(container)
    if isinstance(media.get("has_audio"), bool):
        clean_media["has_audio"] = media["has_audio"]
    normalized["media"] = clean_media
    return normalized


def metadata_json(data: Mapping[str, object]) -> str:
    """整理后的元数据写成 JSON 文本；落盘的东西一律先过这里。"""
    return json.dumps(normalize_metadata(data), ensure_ascii=False, indent=2) + "\n"


# ---- 媒体校验 ----


def probe_from_ffprobe(data: Mapping[str, object], path: Path) -> MediaProbe:
    """把 ffprobe 的 JSON 读成统一媒体信息；读不出的项留 None，由校验逐条说清。"""
    streams = data.get("streams")
    items = streams if isinstance(streams, list) else []
    video: Mapping[str, object] | None = None
    has_audio = False
    for item in items:
        if not isinstance(item, Mapping):
            continue
        kind = item.get("codec_type")
        if kind == "video" and video is None:
            video = item
        elif kind == "audio":
            has_audio = True
    fmt = data.get("format")
    fmt = fmt if isinstance(fmt, Mapping) else {}

    duration = _number(fmt.get("duration"))
    if duration is None and video is not None:
        duration = _number(video.get("duration"))
    size = _whole(fmt.get("size"))
    if size is None:
        try:
            size = path.stat().st_size
        except OSError:
            size = None
    return MediaProbe(
        filename=path.name,
        duration=duration,
        width=_whole(video.get("width")) if video is not None else None,
        height=_whole(video.get("height")) if video is not None else None,
        codec=_text(video.get("codec_name")) if video is not None else "",
        size=size,
        container=_text(fmt.get("format_name")),
        has_audio=has_audio,
    )


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def probe_file(path: Path) -> MediaProbe:
    """用本机的 ffprobe 量一个本地视频。找不到 ffprobe 时说清怎么装，不甩 traceback。"""
    if not path.is_file():
        raise XiazaiError(f"找不到视频文件：{path}。先确认下载工具把它存到了哪里。")
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise XiazaiError(
            "本机没有 ffprobe，量不了视频。先装 ffmpeg（ffprobe 跟它一起装，来源 https://ffmpeg.org/download.html），"
            "装好再回来校验。"
        )
    try:
        done = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise XiazaiError(f"ffprobe 没跑起来：{error}。确认 ffmpeg 装好了、文件没被别的程序占着。") from error
    if done.returncode != 0:
        tail = " ".join(done.stderr.split())[-200:]
        raise XiazaiError(f"这个视频读不出来（ffprobe 说：{tail or '未知错误'}）。看看它是不是坏的、下载是不是没完成。")
    try:
        parsed = json.loads(done.stdout)
    except ValueError as error:
        raise XiazaiError("ffprobe 的输出看不懂，视频可能坏了。重新下载一次再试。") from error
    if not isinstance(parsed, Mapping):
        raise XiazaiError("ffprobe 的输出看不懂，视频可能坏了。重新下载一次再试。")
    return probe_from_ffprobe(parsed, path)


def sidecar_path(video: Path) -> Path:
    """外部工具跟视频放在一起的元数据文件：`作品.mp4` → `作品.download.json`。"""
    return video.with_suffix(".download.json")


def read_sidecar(video: Path) -> Mapping[str, object] | None:
    """读外部工具留下的 `.download.json`；没有就返回 None。有但读不出来时说清是哪一条。"""
    path = sidecar_path(video)
    if not path.is_file():
        return None
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise XiazaiError(f"下载工具留下的元数据读不出来（{path.name}）：{error}。") from error
    except ValueError as error:
        raise XiazaiError(f"下载工具留下的元数据不是合法的 JSON（{path.name}）：{error}。") from error
    if not isinstance(parsed, Mapping):
        raise XiazaiError(f"下载工具留下的元数据应该是一个对象（{path.name}）。")
    return parsed


def sidecar_content_id(sidecar: Mapping[str, object]) -> str:
    """从 `.download.json` 里取作品 ID：优先 content_id，其次 video_key 里「平台-ID」的后半段。"""
    content_id = sidecar.get("content_id")
    if isinstance(content_id, str) and CONTENT_ID.match(content_id):
        return content_id
    video_key = sidecar.get("video_key")
    if isinstance(video_key, str):
        _, _, tail = video_key.partition("-")
        if CONTENT_ID.match(tail):
            return tail
    return ""


def media_problems(probe: MediaProbe, expected_id: str = "") -> list[str]:
    """下载回来的这个文件能不能用。空列表表示通过；每条问题都用中文说清哪一条不过。"""
    problems: list[str] = []
    filename = probe.filename.lower()
    if filename in PLACEHOLDER_NAMES or "uuu_265" in filename:
        problems.append(f"文件名叫「{probe.filename}」：平台没下发视频时常给的占位动画，不是作品本身。")
    if probe.duration is None:
        problems.append("读不出时长。")
    elif probe.duration < MIN_DURATION:
        problems.append(f"时长只有 {probe.duration:.2f} 秒，像占位动画或下载失败。")
    elif probe.duration > MAX_DURATION:
        problems.append(f"时长超过 3 小时（{probe.duration / 3600:.1f} 小时），不像要拆解的单条短视频。")
    if probe.size is None or probe.size <= 0:
        problems.append("文件是空的。")
    elif probe.size < MIN_SIZE:
        problems.append(f"文件只有 {probe.size / 1024:.0f} KB，像占位动画或错误页。")
    if probe.width is None or probe.height is None:
        problems.append("读不出画面尺寸。")
    else:
        if probe.width < MIN_SIDE or probe.height < MIN_SIDE:
            problems.append(f"画面宽 {probe.width}、高 {probe.height}：太小了，不像一条作品。")
        elif probe.width > MAX_SIDE or probe.height > MAX_SIDE:
            problems.append(f"画面宽 {probe.width}、高 {probe.height}：太大了，不像要拆解的单条短视频。")
        elif probe.width % 2 or probe.height % 2:
            problems.append(f"画面宽 {probe.width}、高 {probe.height}：宽或高是奇数，像编码异常或占位动画。")
        else:
            ratio = probe.width / probe.height
            if ratio < 0.2 or ratio > 5:
                problems.append(f"画面宽 {probe.width}、高 {probe.height}：画幅比例异常，不像正常的竖屏或横屏视频。")
    codec = probe.codec.lower()
    if not codec or codec == "none":
        problems.append("读不出视频编码。")
    elif codec not in ALLOWED_CODECS:
        problems.append(f"视频编码是「{probe.codec}」，不是常见的 H.264/H.265/AV1/VP9，可能放不了。")
    if expected_id and probe.content_id and probe.content_id != expected_id:
        problems.append(
            f"下载到的作品 ID「{probe.content_id}」跟链接里的「{expected_id}」不一致——可能是推荐流页或下错了作品。"
        )
    return problems


def check_media(probe: MediaProbe, expected_id: str = "") -> MediaProbe:
    """媒体校验：不过就拒绝，并逐条说清哪一条不过。"""
    problems = media_problems(probe, expected_id)
    if problems:
        raise XiazaiError("这个媒体文件不能用：\n" + "\n".join(f"  - {problem}" for problem in problems))
    return probe


def metadata_for_probe(
    target: Target, probe: MediaProbe, path: Path, sidecar: Mapping[str, object] | None = None
) -> dict[str, object]:
    """下载校验通过后，照统一契约摆出元数据；作者与互动数据从外部工具的 `.download.json` 里补。"""
    media: dict[str, object] = {
        "path": str(path.resolve()),
        "duration": probe.duration,
        "width": probe.width,
        "height": probe.height,
        "codec": probe.codec,
        "size": probe.size,
        "has_audio": probe.has_audio,
    }
    if probe.container:
        media["container"] = probe.container
    data: dict[str, object] = {
        "platform": target.platform,
        "content_id": target.content_id,
        "author": "",
        "metrics": {},
        "media": media,
        "source_url": target.url,
    }
    if sidecar is not None:
        author = sidecar.get("author")
        if isinstance(author, str):
            data["author"] = author
        metrics = sidecar.get("metrics")
        if isinstance(metrics, Mapping):
            data["metrics"] = dict(metrics)
        for key in ("title", "description", "published_at"):
            value = sidecar.get(key)
            if isinstance(value, str) and value.strip():
                data[key] = value
    return data


# ---- 命令行 ----


USAGE = (
    "用法：python3 xiazai.py                       看平台能力矩阵、本机工具与下一步\n"
    "      python3 xiazai.py --link \"分享文字或链接\"  认出平台与作品 ID，给出下载路线（不发请求）\n"
    "      python3 xiazai.py --probe 视频文件 [--link \"链接\"] [--content-id 作品ID]\n"
    "                                              用 ffprobe 校验下载回来的媒体；通过后在日志留一条\n"
    "      python3 xiazai.py --metadata 元数据文件    校验一份统一元数据，并输出抹净 token 后的版本\n"
    "\n"
    "选项：\n"
    "  --link 分享文字或链接   App 里「复制链接」得到的完整分享文字\n"
    "  --probe 视频文件        下载回来的本地视频（校验占位动画、错误作品、时长/编码/尺寸）\n"
    "  --content-id 作品ID     外部工具报告的这条作品 ID（没给就读同目录的 <视频名>.download.json）\n"
    "  --metadata 元数据文件   一份 UTF-8 JSON：platform / content_id / author / metrics / media\n"
    "  -h, --help              看这份用法说明\n"
    "\n"
    "这个版本只解析公开分享链接、校验媒体、整理元数据；真正的下载由会员自己装的外部工具完成，\n"
    "本包不带任何外部下载工具，也不绕过登录、验证码或反爬。\n"
)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """下载脚本的参数；写错参数时的提示也是中文的。"""
    parser = Parser(prog="python3 xiazai.py", usage_text=USAGE, entry="python3 xiazai.py")
    parser.add_argument("--link", metavar="分享文字或链接", help="App 里复制出来的完整分享文字")
    parser.add_argument("--probe", metavar="视频文件", help="下载回来的本地视频")
    parser.add_argument("--content-id", dest="content_id", metavar="作品ID", help="外部工具报告的这条作品 ID")
    parser.add_argument("--metadata", metavar="元数据文件", help="一份统一元数据 JSON")
    args = parser.parse_args(argv)
    if args.metadata and (args.link or args.probe or args.content_id):
        parser.error("--metadata 单独用：它自己就带着 platform 与 content_id。")
    if args.content_id and not args.probe:
        parser.error("--content-id 跟 --probe 一起用：它用来核对下载到的是不是这条作品。")
    return args


def brief() -> str:
    """不带参数：把能力矩阵、本机工具与下一步摆出来，不写任何东西。"""
    parts = [
        "MMB 下载：一条抖音/小红书/视频号的公开分享链接，拿回本地视频与统一元数据。",
        "这个版本是「合规骨架」：只解析公开分享链接、校验下载回来的文件、整理元数据；真正的下载交给会员自己装的外部工具。",
        "",
        "平台能力矩阵：",
        *capability_rows(),
        "",
        "本机工具：",
        *tool_report(),
        "",
        "下一步（照 SKILL.md 做）：",
        "  - 会员贴来分享链接：运行本脚本 --link \"分享文字或链接\"，先认平台和作品 ID。",
        "  - 按它给的路线拿到文件后：运行本脚本 --probe <本地视频> --link \"原链接\" 校验；通过了再交给拆解。",
        "  - 平台弹登录、验证码或反爬：不绕过，照脚本给的中文降级话术让会员保存到本地再来。",
    ]
    return "\n".join(parts)


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """下载的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    del repo, skill  # 启动脚本负责找回仓库；模块本身不需要它
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if args.metadata:
            path = Path(args.metadata).expanduser()
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except OSError as error:
                raise XiazaiError(f"元数据文件读不出来：{error}。确认路径对不对、文件存成 UTF-8。") from error
            except ValueError as error:
                raise XiazaiError(f"元数据文件不是合法的 JSON：{error}。") from error
            if not isinstance(loaded, Mapping):
                raise XiazaiError("元数据文件的内容应该是一个对象（不是数组或一段字）。")
            normalized = normalize_metadata(loaded)
            print("元数据合格。交给拆解时只认这一份（token 与临时直链已抹净）：")
            print(json.dumps(normalized, ensure_ascii=False, indent=2))
            return 0

        if args.probe:
            video = Path(args.probe).expanduser()
            target = parse_share(args.link) if args.link else None
            probe = probe_file(video)
            sidecar = read_sidecar(video)
            claimed = args.content_id or (sidecar_content_id(sidecar) if sidecar is not None else "")
            if claimed:
                probe = replace(probe, content_id=claimed)
            check_media(probe, target.content_id if target is not None else "")
            print(f"媒体校验通过：{show(video)}")
            if target is not None:
                print()
                print(describe_plan(target).splitlines()[0])
                print(metadata_json(metadata_for_probe(target, probe, video, sidecar)))
                unlogged = ""
                try:
                    seconds = probe.duration or 0.0
                    brain.log(home, LOG_ACTOR, f"校验了{target.label}作品 {target.content_id}（{seconds:.1f} 秒）")
                except brain.BrainError as error:
                    unlogged = f"\n注意：工作日志没记上（{error}），不影响这次校验。"
                if unlogged:
                    print(unlogged)
            else:
                seconds = probe.duration or 0.0
                print(f"  时长 {seconds:.1f} 秒；{probe.width}×{probe.height}；编码 {probe.codec}。")
            return 0

        if args.link:
            print(describe_plan(parse_share(args.link)))
            return 0

        print(brief())
        return 0
    except XiazaiError as error:
        print(f"MMB 下载：{error}")
        return 1
    except OSError as error:
        print(f"MMB 下载：本机文件操作没做成：{error}。看看家目录是不是有写入权限。")
        return 1


__all__ = [
    "MediaProbe",
    "Target",
    "XiazaiError",
    "capability_rows",
    "check_media",
    "degrade_message",
    "describe_plan",
    "media_problems",
    "metadata_json",
    "metadata_problems",
    "normalize_metadata",
    "parse_share",
    "probe_file",
    "probe_from_ffprobe",
    "tool_report",
    "run",
]
