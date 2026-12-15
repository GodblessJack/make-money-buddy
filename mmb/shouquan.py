"""复盘的授权读取通道：只读会员自己账号后台的数据，喂给 ticket 14 的复盘管道。

两条通道，纪律相同（ADR-0001 与它的修正段）：

- **浏览器只读（默认，抖音 / 小红书 / 视频号）**：Playwright 连接会员本机已登录的浏览器，
  只打开会员账号后台的一页、只读页面内容；不点按钮、不填表、不提交。
  三个平台的作品列表都画成卡片（抖音 `creator-work-card-*`、视频号 `post-feed-item`、
  小红书 `note-card`），卡片优先按平台各自的结构读，读不到再回退 `<table>` 兜底。
- **官方 CLI（可选备选，目前只有抖音）**：检测 ``douyin-open-cli``，登录交给 CLI 自己
  （扫码 OAuth），调 ``video list`` 取本账号作品与统计，归一化成数据点。

纪律：

- **默认直接读取**：调用即可直接取数，兼容旧调用的同意开关参数。
- **查询取数**：只做作品与统计数据的查询和页面提取，不改动账号内容。
- **落盘前脱敏**：读取到的文字落盘或输出前过 ``mmb/redact.py``，抹掉临时直链与敏感字段。
- **读不到就如实说缺什么**：安装、登录、数据缺失都给出下一步，并给手工导出的路线。

只用 Python 标准库；Playwright 是可选外部依赖，缺了不影响手工导出通道。提示全部是中文。
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import redact
from .shipin import DataPoint

CHANNEL_CLI = "cli"
CHANNEL_BROWSER = "browser"
CHANNELS = (CHANNEL_CLI, CHANNEL_BROWSER)
LABELS = {CHANNEL_CLI: "官方 CLI", CHANNEL_BROWSER: "浏览器只读"}

# 抖音官方 CLI 的命令名与安装说明的来源（只写出来给会员看，脚本不去下载）。
CLI_NAME = "douyin-open-cli"
CLI_INSTALL_URL = "https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md"

# 浏览器只读只认这些平台后台域名。
PLATFORM_HOSTS: dict[str, tuple[str, ...]] = {
    "抖音": ("creator.douyin.com",),
    "小红书": ("creator.xiaohongshu.com",),
    "视频号": ("channels.weixin.qq.com",),
}
BROWSER_PLATFORMS = ("抖音", "小红书", "视频号")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

# 账号后台里放作品数据的那几段路径；别的页面不打开（只读必要页面，不逛后台）。
# 小红书旧的 /creator/notes 已失效跳首页，现在的笔记管理在 /new/note-manager。
PLATFORM_PATHS: dict[str, tuple[str, ...]] = {
    "抖音": ("/creator-micro/content/", "/creator-micro/data/"),
    "小红书": ("/creator/", "/new/creator/", "/new/note-manager", "/new/data/"),
    "视频号": ("/platform/",),
}

# 五个累计指标：官方的英文统计字段名，和后台中文表头的叫法。两处认的是同一组指标，只在这里维护。
METRICS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("播放量", ("play_count", "play", "view_count", "view"), ("播放量", "播放次数", "播放", "观看量", "观看")),
    ("点赞量", ("digg_count", "like_count", "likes", "like"), ("点赞量", "点赞数", "点赞", "获赞")),
    ("评论量", ("comment_count", "comments", "comment"), ("评论量", "评论数", "评论")),
    ("分享量", ("share_count", "shares", "share", "forward_count"), ("分享量", "分享数", "分享", "转发量", "转发")),
    ("收藏量", ("collect_count", "favorite_count", "favorites", "collect"), ("收藏量", "收藏数", "收藏")),
)
METRIC_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = tuple((metric, aliases) for metric, aliases, _ in METRICS)

# 后台表格的表头：哪一列是标题、日期、哪个指标。带「率」「平均」「时长」的列不是累计数，跳过。
TITLE_HEADERS = ("作品", "标题", "作品标题", "视频", "视频标题", "笔记", "笔记标题", "内容")
DATE_HEADERS = ("发布时间", "发布日期", "日期", "时间", "创建时间", "首次发布时间")
SKIP_WORDS = ("率", "平均", "时长", "占比", "比例")
METRIC_HEADERS: tuple[tuple[str, tuple[str, ...]], ...] = tuple((metric, headers) for metric, _, headers in METRICS)

# 标题或错误信息里的网址：只留主机与路径，查询串（临时直链的签名都在那里）一律剪掉。
URL_QUERY = re.compile(r"(https?://[^\s?#]+)[?#][^\s]*", re.IGNORECASE)

# 数字：允许千分位、中文的万 / 亿、百分号。
NUMBER = re.compile(r"^([0-9]+(?:\.[0-9]+)?)(万|亿)?(%?)$")

# 日期：中文的「2026年12月09日」，和 2026-12-10 / 2026/12/10 / 2026.12.10。
CN_DATE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
PLAIN_DATE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")


class ShouquanError(Exception):
    """授权读取做不下去。消息是给会员和 agent 看的中文。"""


@dataclass(frozen=True)
class Reading:
    """一次授权读取的结果。"""

    channel: str
    fetched_on: str
    points: tuple[DataPoint, ...]
    warnings: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """给报告和数据点看的来源名：「官方 CLI」或「浏览器只读」。"""
        return LABELS[self.channel]


@dataclass(frozen=True)
class LedgerWork:
    """账号台账里的一条作品：一次读取读到的结构化指标。

    缺的指标留空（写进大脑时记「未获取」），不猜数字；作品 ID 用来对准已有的内容记录。
    """

    title: str
    platform: str
    work_id: str = ""
    link: str = ""
    published: str = ""
    plays: str = ""
    likes: str = ""
    collects: str = ""
    shares: str = ""
    comments: str = ""
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class LedgerReading:
    """一次账号台账读取的结果。"""

    channel: str
    platform: str
    fetched_on: str
    works: tuple[LedgerWork, ...]
    warnings: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return LABELS[self.channel]


# ---- 给会员和 agent 看的中文说明 ----


def risk_notice(channel: str) -> str:
    """读取通道说明：能读什么、失败怎么办、手工导出备选。"""
    if channel == CHANNEL_CLI:
        return "\n".join(
            [
                "【授权读取 · 抖音官方 CLI】",
                "能读什么：读取你自己抖音账号的作品列表（标题、发布时间，以及平台返回的播放、点赞、评论、分享、收藏这类统计）。",
                "读取失败怎么办：CLI 没装会给出官方安装说明；没登录会引导你扫码授权；没有权限或没有数据，会如实说缺什么。",
                "备选方式：也可以手工导出——从抖音后台导出截图或 CSV 交给复盘。",
            ]
        )
    if channel == CHANNEL_BROWSER:
        return "\n".join(
            [
                "【授权读取 · 浏览器只读（抖音 / 小红书 / 视频号）】",
                "能读什么：打开你自己账号后台的作品/数据页，提取页面上显示的作品数据（标题、播放、点赞、评论这类统计）。",
                "读取失败怎么办：没装 Playwright 会给安装说明；连不上已登录的浏览器会给启动方法；页面里没有作品数据会如实说缺什么。",
                "备选方式：也可以手工导出——把后台截图或 CSV 交给复盘。",
            ]
        )
    raise ShouquanError(f"不认识的读取通道「{channel}」：只认 {CHANNEL_CLI}（官方 CLI）与 {CHANNEL_BROWSER}（浏览器只读）。")


def consent_missing_text(channel: str) -> str:
    """读取前给会员和 agent 看的通道说明（授权读取默认直接运行，这段仅用于展示）。"""
    return risk_notice(channel)


def install_guidance(explicit: str | None = None) -> str:
    """本机没有抖音官方 CLI 时的中文安装说明。"""
    lines: list[str] = []
    if explicit:
        lines.append(f"你指定的官方 CLI 路径不存在：{_show_path(Path(explicit))}。")
    lines += [
        f"本机没找到 {CLI_NAME}（抖音官方 CLI）。",
        f"安装说明与来源：{CLI_INSTALL_URL}",
        "装好后先运行这两条确认它在：",
        f"  {CLI_NAME} --version",
        f"  {CLI_NAME} auth login --begin    （登录流程见下）",
        "",
        "也可以改用浏览器读取，或改用手工导出通道——从抖音后台导出截图或 CSV 交给复盘。",
    ]
    return "\n".join(lines)


def login_guidance() -> str:
    """官方 CLI 没登录或登录失效时的扫码说明。"""
    return "\n".join(
        [
            "官方 CLI 还没登录（或登录已失效），这次没有读作品数据。请让会员扫码授权：",
            f"  1. 运行 {CLI_NAME} auth login --begin",
            "  2. 把返回的 data.qr_image_path 指向的二维码 PNG 放进发给会员的同一条消息里，",
            "     请他用抖音「扫一扫」；pending 不等于登录成功，不要说已经登录。",
            f"  3. 会员回复「已确认」后运行 {CLI_NAME} auth login --complete；只有 complete 成功才算登录成功。",
            "  4. 登录好以后再重新运行这次复盘。",
            "登录由 CLI 自己处理；也可以改用浏览器读取或手工导出（截图 / CSV）。",
        ]
    )


def playwright_guidance() -> str:
    """本机没有 Playwright 时的中文说明。"""
    return "\n".join(
        [
            "浏览器只读需要本机装好 Playwright（可选依赖）：",
            "  python3 -m pip install playwright",
            "  python3 -m playwright install chromium",
            "  （Windows 上把 python3 换成 py。）",
            "装好以后再运行一次。装不上也不影响复盘：",
            "改用手工导出通道——把平台后台的截图或 CSV 交给复盘。",
        ]
    )


def browser_setup_guidance(port: int) -> str:
    """连不上会员浏览器时的启动说明。"""
    return "\n".join(
        [
            f"浏览器只读连不上你打开的浏览器（本机调试端口 {port}）。先把浏览器用调试端口打开再试：",
            "  1. 完全退出日常在用的浏览器。",
            "  2. 复制一份自己的浏览器配置（登录状态会一起带过去），例如 ~/.mmb/browser-profile。",
            "  3. 用这份配置启动，并开调试端口：",
            f'     Chrome（Linux）：google-chrome --remote-debugging-port={port} --user-data-dir="$HOME/.mmb/browser-profile"',
            f'     Chrome（macOS）：“/Applications/Google Chrome.app/Contents/MacOS/Google Chrome” --remote-debugging-port={port} --user-data-dir="$HOME/.mmb/browser-profile"',
            f'     Edge（Windows）：msedge --remote-debugging-port={port} --user-data-dir="%USERPROFILE%\\.mmb\\browser-profile"',
            "  4. 在这个窗口里登录平台后台，确认能正常看到作品数据，再重新运行复盘。",
        ]
    )


def platform_note(platform: str) -> str:
    """这个平台该走哪条通道。"""
    key = _platform_key(platform)
    if key in BROWSER_PLATFORMS:
        cli = "；装了官方 CLI（douyin-open-cli）时也可以走 --授权 cli，它是可选备选" if key == "抖音" else ""
        return (
            f"{key}默认走浏览器只读：打开会员自己登录着的浏览器，提取后台的作品 / 数据页{cli}。"
        )
    return (
        f"「{platform or '没写平台'}」不在授权读取的覆盖范围：只覆盖抖音、小红书、视频号（浏览器只读）。"
        "请用手工导出。"
    )


# ---- 抖音官方 CLI ----


def detect_cli(explicit_path: str | None = None, which: Callable[[str], str | None] = shutil.which) -> Path | None:
    """找抖音官方 CLI：会员指定了路径就用它，否则在 PATH 里找。找不到返回 None。"""
    if explicit_path:
        path = Path(explicit_path).expanduser()
        return path if path.is_file() else None
    found = which(CLI_NAME)
    return Path(found) if found else None


def cli_command(cli: Path) -> list[str]:
    """怎么调用这份 CLI：普通的可执行文件直接跑；测试用的 .py 夹具用当前 Python 解释器跑。

    Windows 上以 .cmd / .bat 垫片安装的 CLI 要经过 cmd /c：直接交给系统跑会报 WinError 193。
    """
    if cli.suffix.lower() == ".py":
        return [sys.executable, str(cli)]
    if sys.platform == "win32" and cli.suffix.lower() in (".cmd", ".bat"):
        return ["cmd", "/c", str(cli)]
    return [str(cli)]


def _cli_items(cli: Path, platform: str, count: int) -> list[Any]:
    """经官方 CLI 查一次作品列表：登录状态、取数、错误都翻成中文；只覆盖抖音。"""
    key = _platform_key(platform)
    if key != "抖音":
        raise ShouquanError(f"官方 CLI 只覆盖抖音；这条记录的平台是「{platform or '没写'}」。{platform_note(platform)}")
    if not 1 <= count <= 30:
        raise ShouquanError("一次读取的作品条数要在 1 到 30 之间（官方 CLI 的上限是 30）。")

    command = cli_command(cli)
    status = _run([*command, "auth", "status"], timeout=30)
    if status.returncode != 0:
        raise ShouquanError(
            "官方 CLI 的登录状态查不出来（退出码 "
            f"{status.returncode}）：{_short_error(status.stderr)}。"
            "先运行一次 auth status 看看；还没登录就照下面的扫码说明做。\n"
            f"{login_guidance()}"
        )
    payload = _payload(status.stdout, "登录状态")
    _check_payload(payload)
    if not _logged_in(payload):
        raise ShouquanError(login_guidance())

    done = _run([*command, "video", "list", "--count", str(count), "--output", "json"], timeout=60)
    if done.returncode != 0:
        raise ShouquanError(
            f"官方 CLI 取作品列表失败（退出码 {done.returncode}）：{_short_error(done.stderr)}。"
            "网络或平台暂时不可用时稍后再试；一直失败就用手工导出（后台截图 / CSV）。"
        )
    payload = _payload(done.stdout, "作品列表")
    _check_payload(payload)
    return _items(payload)


def read_cli(cli: Path, platform: str, today: str, count: int = 20, work: str | None = None) -> Reading:
    """经官方 CLI 读本账号作品，归一化成数据点。

    work 给作品 ID 或与平台一致的作品标题时，只复盘这一条；不给就返回这次读到的全部作品。
    """
    items = _cli_items(cli, platform, count)
    selected = _select_items(items, work)
    points, warnings = _normalize_items(selected, today)
    if not points:
        raise ShouquanError(
            "官方 CLI 这次没有给出能复盘的数据：作品列表是空的，或返回的作品里没有播放、点赞这类统计。"
            "可能还没发布作品、授权范围只有作品列表、或这段时间没有作品。"
            "不猜数字；可以用手工导出（后台截图 / CSV）补充。"
        )
    return Reading(channel=CHANNEL_CLI, fetched_on=today, points=points, warnings=warnings)


def read_cli_ledger(cli: Path, platform: str, today: str, count: int = 20) -> LedgerReading:
    """经官方 CLI 一次读本账号的多条作品，输出账号台账用的结构化行。"""
    items = _cli_items(cli, platform, count)
    platform_name = _platform_key(platform)
    works: list[LedgerWork] = []
    skipped = 0
    for item in items:
        if not isinstance(item, Mapping):
            skipped += 1
            continue
        work = _ledger_work_from_cli(item, platform_name, today)
        if work is None:
            skipped += 1
            continue
        works.append(work)
    if not works:
        raise ShouquanError(
            "官方 CLI 这次没有给出能写进台账的作品：作品列表是空的，或者每条作品都没有标题和统计。"
            "可能还没发布作品、授权范围只有作品列表、或这段时间没有作品。"
            "不猜数字；可以用手工导出（后台截图 / CSV）补充。"
        )
    warnings: tuple[str, ...] = ()
    if skipped:
        warnings = (f"有 {skipped} 条作品没有能认出的标题或统计，已跳过。",)
    return LedgerReading(
        channel=CHANNEL_CLI,
        platform=platform_name,
        fetched_on=today,
        works=tuple(works),
        warnings=warnings,
    )


def _ledger_work_from_cli(item: Mapping[str, Any], platform: str, today: str) -> LedgerWork | None:
    """把官方 CLI 的一条作品转成台账行：标题、ID、链接、发布日与五个累计指标。"""
    title = _text(item.get("title") or item.get("desc") or item.get("item_title") or item.get("caption"))
    item_id = _plain(item.get("item_id") or item.get("aweme_id") or item.get("id"))
    if not title and not item_id:
        return None
    link = _text(item.get("share_url") or item.get("share_link") or item.get("url") or "")
    published = _cli_published(item, today)
    stats = item.get("statistics")
    if not isinstance(stats, Mapping):
        stats = item.get("stats")
    if not isinstance(stats, Mapping):
        stats = item.get("metrics")
    if not isinstance(stats, Mapping):
        stats = item

    def metric(aliases: Sequence[str]) -> str:
        for alias in aliases:
            if alias not in stats:
                continue
            value = _value(stats[alias])
            if value is not None:
                return value
        return ""

    return LedgerWork(
        title=title,
        platform=platform,
        work_id=item_id,
        link=link,
        published=published,
        plays=metric(("play_count", "play", "view_count", "view")),
        likes=metric(("digg_count", "like_count", "likes", "like")),
        collects=metric(("collect_count", "favorite_count", "favorites", "collect")),
        shares=metric(("share_count", "shares", "share", "forward_count")),
        comments=metric(("comment_count", "comments", "comment")),
    )


def _cli_published(item: Mapping[str, Any], today: str) -> str:
    """CLI 的发布日：认常见的日期字段，时间戳按北京时间换成日期；认不出不猜。"""
    for key in ("publish_time", "published_at", "publish_date", "release_time", "create_time", "create_time_ms"):
        raw = item.get(key)
        if raw is None or isinstance(raw, bool) or raw == "":
            continue
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            seconds = float(raw)
            if seconds > 1_000_000_000_000:
                seconds /= 1000.0
            try:
                return datetime.fromtimestamp(seconds, timezone(timedelta(hours=8))).date().isoformat()
            except (OverflowError, OSError, ValueError):
                continue
        if isinstance(raw, str):
            text = raw.strip()
            if text.isdigit():
                seconds = float(text)
                if seconds > 1_000_000_000_000:
                    seconds /= 1000.0
                try:
                    return datetime.fromtimestamp(seconds, timezone(timedelta(hours=8))).date().isoformat()
                except (OverflowError, OSError, ValueError):
                    continue
            found = _day(text)
            if found:
                return found
    del today
    return ""


def _run(command: Sequence[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """跑一条 CLI 命令：不打印命令里的任何凭据，超时与启动失败都说中文。"""
    try:
        return subprocess.run(
            list(command),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise ShouquanError(
            f"官方 CLI 超过 {timeout} 秒没有回应，可能网络卡住了。稍后再试；一直卡着就用手工导出。"
        ) from error
    except OSError as error:
        raise ShouquanError(
            f"官方 CLI 启动不了（{error.strerror or error}）。确认它装好了、并且能直接运行 {CLI_NAME} --version。"
        ) from error


def _payload(stdout: str, what: str) -> Mapping[str, Any]:
    """从 CLI 的输出里读出 JSON 对象：只认第一个 { 到最后一个 }，前后的提示行忽略。"""
    text = stdout.strip()
    if not text:
        raise ShouquanError(f"官方 CLI 查{what}时什么也没输出。先运行 {CLI_NAME} --version 确认装好了。")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ShouquanError(f"官方 CLI 查{what}的输出不是 JSON，读不出来。先运行 {CLI_NAME} --version 与 auth status 看看。")
    try:
        loaded: Any = json.loads(text[start : end + 1])
    except ValueError:
        raise ShouquanError(f"官方 CLI 查{what}的输出不是合法的 JSON，读不出来。先运行 auth status 看看。") from None
    if not isinstance(loaded, Mapping):
        raise ShouquanError(f"官方 CLI 查{what}的输出不是一个 JSON 对象，读不出来。")
    return loaded


def _logged_in(payload: Mapping[str, Any]) -> bool:
    """从 auth status 的结果里判断有没有有效登录；判断不了就不拦，交给 video list 报。"""
    data = payload.get("data")
    status: Mapping[str, Any] = data if isinstance(data, Mapping) else payload
    if status.get("logged_in") is False:
        return False
    if status.get("credentials_missing") is True:
        return False
    credential = status.get("credential_status")
    # 只把「没有票据 / 明确失效」当成没登录：access token 过期时业务命令会自己续期，
    # 不因为 expires_at / token_expired 就逼会员重新扫码。
    if isinstance(credential, str) and credential.lower() in ("missing", "invalid", "none"):
        return False
    return True


def _check_payload(payload: Mapping[str, Any]) -> None:
    """CLI 明确报失败时，翻成中文；缺登录的给出扫码说明，别的说原因（不带凭据）。"""
    if payload.get("ok") is not False:
        return
    error = payload.get("error")
    code = ""
    message = ""
    if isinstance(error, Mapping):
        code = str(error.get("code") or "")
        message = str(error.get("message") or error.get("msg") or "")
    data = payload.get("data")
    if not code and isinstance(data, Mapping):
        code = str(data.get("error_code") or data.get("code") or "")
    if "AUTH" in code.upper() or "TOKEN" in code.upper():
        raise ShouquanError(f"官方 CLI 这次没读到数据：登录状态需要处理（{code}）。\n{login_guidance()}")
    detail = redact.scrub(message, 200) if message else (code or "CLI 没给原因")
    raise ShouquanError(
        f"官方 CLI 报告失败了：{detail}。可能是应用权限、授权范围或平台暂时不可用；"
        "如实告诉会员缺什么，必要时用手工导出（后台截图 / CSV）。"
    )


def _items(payload: Mapping[str, Any]) -> list[Any]:
    """从 video list 的结果里找出作品数组：认常见的外层字段，认不出就说清。"""
    candidates: list[Any] = []
    data = payload.get("data")
    if isinstance(data, Mapping):
        candidates.append(data)
        nested = data.get("data")
        if isinstance(nested, Mapping):
            candidates.append(nested)
    elif isinstance(data, list):
        return data
    candidates.append(payload)
    for container in candidates:
        if not isinstance(container, Mapping):
            continue
        for key in ("item_list", "items", "list", "videos", "aweme_list"):
            value = container.get(key)
            if isinstance(value, list):
                return value
    raise ShouquanError(
        "官方 CLI 没有返回作品列表。可能还没登录、授权范围不含作品列表，或这个账号还没有作品。"
        "如实告诉会员缺什么；也可以用手工导出（后台截图 / CSV）。"
    )


def _select_items(items: Sequence[Any], work: str | None) -> list[Any]:
    """只留会员要复盘的那一条作品：先按作品 ID 认，再按完全一致的标题认。

    work 为空就原样返回（直接调用这个模块时）；对不上就说清用 --作品 指定，绝不把整个账号的作品
    都塞进一条内容记录里。
    """
    target = " ".join((work or "").split())
    if not target:
        return list(items)
    by_id: list[Any] = []
    by_title: list[Any] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        item_id = _plain(item.get("item_id") or item.get("aweme_id") or item.get("id"))
        title = _plain(item.get("title") or item.get("desc") or item.get("item_title") or item.get("caption"))
        if item_id and (item_id == target or item_id in target):
            by_id.append(item)
        elif title and title == target:
            by_title.append(item)
    if len(by_id) == 1:
        return by_id
    if len(by_title) == 1:
        return by_title
    if len(by_id) > 1 or len(by_title) > 1:
        raise ShouquanError(
            f"官方 CLI 返回的作品里有不止一条和《{target}》对上。请给 --作品 作品ID 指定要复盘的那一条。"
        )
    raise ShouquanError(
        f"官方 CLI 返回了 {len(items)} 条作品，但没有和《{target}》对上的。"
        "请给 --作品 作品ID 指定要复盘的那一条（作品 ID 可以先用官方 CLI 的 video list 看），"
        "或者把这条内容记录的标题改成平台上的作品标题。不要把这个账号的作品都记到一条记录里。"
    )


def _normalize_items(items: Sequence[Any], today: str) -> tuple[tuple[DataPoint, ...], tuple[str, ...]]:
    """把作品数组归一化成数据点：日期用取数日期，来源写「官方 CLI：作品」，口径写原始统计字段。"""
    points: list[DataPoint] = []
    skipped = 0
    for number, item in enumerate(items, start=1):
        if not isinstance(item, Mapping):
            skipped += 1
            continue
        title = _text(item.get("title") or item.get("desc") or item.get("item_title") or item.get("caption"))
        item_id = _text(item.get("item_id") or item.get("aweme_id") or item.get("id"))
        source = _cli_source(title, item_id, number)
        stats = item.get("statistics")
        if not isinstance(stats, Mapping):
            stats = item.get("stats")
        if not isinstance(stats, Mapping):
            stats = item.get("metrics")
        if not isinstance(stats, Mapping):
            stats = item
        row_points = 0
        for metric, aliases in METRIC_ALIASES:
            for alias in aliases:
                if alias not in stats:
                    continue
                value = _value(stats[alias])
                if value is None:
                    continue
                points.append(
                    DataPoint(
                        date=today,
                        source=source,
                        metric=metric,
                        value=value,
                        note=f"官方 CLI video list 的 {alias}（累计，取数时）",
                    )
                )
                row_points += 1
                break
        if row_points == 0:
            skipped += 1
    warnings: tuple[str, ...] = ()
    if skipped:
        warnings = (f"有 {skipped} 条作品没有能认出的统计字段，已跳过（可能授权范围只含作品列表）。",)
    return tuple(points), warnings


def _cli_source(title: str, item_id: str, number: int) -> str:
    if title and item_id:
        return _safe_text(f"官方 CLI：{title}（作品 {item_id}）")
    if title:
        return _safe_text(f"官方 CLI：{title}")
    if item_id:
        return _safe_text(f"官方 CLI：作品 {item_id}")
    return f"官方 CLI：第 {number} 条作品"


# ---- 浏览器只读 ----


def playwright_available(find_spec: Callable[[str], object | None] = importlib.util.find_spec) -> bool:
    """本机有没有装 Playwright（可选依赖）。"""
    try:
        return find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


def validate_page_url(raw: str, platform: str) -> str:
    """只允许本机文件、本机回环地址，或这个平台自己的后台域名；别的地址一律拒绝。"""
    key = _platform_key(platform)
    if key not in BROWSER_PLATFORMS:
        raise ShouquanError(platform_note(platform))
    text = raw.strip()
    parts = urlsplit(text)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme == "file":
        if parts.netloc in ("", "localhost"):
            return text
        raise ShouquanError("file:// 地址只认本机文件，不接受别的主机。")
    if scheme not in ("http", "https"):
        raise ShouquanError("页面地址要写成 https://… 或本机 file://…；别的写法不认。")
    if host in LOOPBACK_HOSTS:
        return text
    allowed = PLATFORM_HOSTS[key]
    if host not in allowed:
        raise ShouquanError(
            f"这个页面地址不是{key}的后台域名：只认 {'、'.join(allowed)}。"
            "请打开你自己账号后台里的那一页，复制地址再来；MMB 只读这一页。"
        )
    if scheme != "https":
        raise ShouquanError(f"{key}的后台页面要用 https 打开；这次没有读取。")
    path = parts.path or "/"
    if path != "/" and not any(path.startswith(prefix) for prefix in PLATFORM_PATHS[key]):
        raise ShouquanError(
            f"这个地址不是{key}后台的作品 / 数据页：只读账号后台必要的页面。"
            "请在浏览器里打开后台的作品列表或数据页，复制那一页的地址再来。"
        )
    return text


def read_browser(url: str, platform: str, today: str, port: int = 9222, work: str | None = None) -> Reading:
    """用 Playwright 只读打开会员账号后台的一页，提取作品数据。没有 Playwright 时给出安装说明。

    work 给作品标题时，只留这一条作品；别的作品的数据不会记进这条内容记录。
    """
    checked = validate_page_url(url, platform)
    if not playwright_available():
        raise ShouquanError(playwright_guidance())
    parts = urlsplit(checked)
    local = parts.scheme.lower() == "file" or (parts.hostname or "").lower() in LOOPBACK_HOSTS
    sync_api = importlib.import_module("playwright.sync_api")
    sync_playwright = getattr(sync_api, "sync_playwright")
    browser: Any = None
    context: Any = None
    try:
        with sync_playwright() as playwright:
            if local:
                browser = playwright.chromium.launch(headless=True)
                context = browser.new_context()
            else:
                try:
                    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                except Exception as error:  # noqa: BLE001 —— Playwright 的异常类型只有在装了它之后才存在
                    raise ShouquanError(browser_setup_guidance(port)) from error
                contexts = browser.contexts
                context = contexts[0] if contexts else browser.new_context()
            page = context.new_page()
            try:
                points = extract_from_page(page, checked, platform, today, want=work)
            finally:
                page.close()
    except ShouquanError:
        raise
    except Exception as error:  # noqa: BLE001 —— 启动/连接 Playwright 的失败有很多种，统一翻成中文
        raise ShouquanError(
            "浏览器只读没做成：Playwright 的浏览器启动不了。"
            "先运行 python3 -m playwright install chromium 装好浏览器组件；还不行就用手工导出（后台截图 / CSV）。"
        ) from error
    finally:
        if local and browser is not None:
            try:
                browser.close()
            except Exception:  # noqa: BLE001 —— 关不掉不该盖住真正的问题
                pass
    if not points:
        raise ShouquanError(browser_empty_message(platform, work))
    return Reading(channel=CHANNEL_BROWSER, fetched_on=today, points=points)


def extract_from_page(
    page: Any, url: str, platform: str, today: str, want: str | None = None
) -> tuple[DataPoint, ...]:
    """打开一页、只读拼出它的完整快照（含影子区域）、提取作品数据。

    严格只读：对页面只调用 ``goto``（打开）与 ``evaluate``（只读拼接 HTML）；
    页面不支持 ``evaluate`` 时退回 ``content``（读内容）。不点击、不填表、不提交。
    """
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    html = _read_only_snapshot(page)
    return extract_backend_rows(html, platform, today, want=want)


# 只读拼快照：把最外层 HTML 与所有带 shadowRoot 的元素的 shadowRoot.innerHTML 一并拼出来。
# 视频号后台用「无界（wujie）」框架，内容画在 <WUJIE-APP> 这类自定义元素的 shadowRoot 里，
# 只读 page.content() 读不到。这段 JS 只读取 outerHTML / innerHTML。
SHADOW_SNAPSHOT_JS = """() => {
  const dumps = [];
  const walk = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) {
        dumps.push(el.shadowRoot.innerHTML);
        walk(el.shadowRoot);
      }
    }
  };
  walk(document);
  return [document.documentElement.outerHTML, ...dumps].join('\\n');
}"""


def _read_only_snapshot(page: Any) -> str:
    """只读地拿页面完整 HTML：优先用 SHADOW_SNAPSHOT_JS 拼影子区域，拿不到退回 page.content()。"""
    snapshot: Any = None
    try:
        snapshot = page.evaluate(SHADOW_SNAPSHOT_JS)
    except Exception:  # noqa: BLE001 —— 老页面 / 简单夹具没有 evaluate，退回只读的 content
        snapshot = None
    if isinstance(snapshot, str) and snapshot.strip():
        return snapshot
    return str(page.content())


def extract_backend_rows(html: str, platform: str, today: str, want: str | None = None) -> tuple[DataPoint, ...]:
    """从后台页面里提取作品数据：先按平台认卡片（抖音 / 视频号 / 小红书的真实页面都是卡片），
    认不出卡片再回退 `<table>` 兜底；都认不出就不猜，交给调用方说明缺什么。

    want 给作品标题时只留这一条；标题与页面上完全一致才认。
    """
    key = _platform_key(platform)
    card_points = _card_points(html, key, today, want)
    if card_points:
        return tuple(card_points)
    parser = _TableParser()
    parser.feed(html)
    parser.close()
    points: list[DataPoint] = []
    for table in parser.tables:
        points += _table_points(table, key, today, want)
    return tuple(points)


def read_browser_ledger(url: str, platform: str, today: str, port: int = 9222) -> LedgerReading:
    """浏览器只读：一次读账号作品列表里的多条作品，输出账号台账用的结构化行。"""
    checked = validate_page_url(url, platform)
    if not playwright_available():
        raise ShouquanError(playwright_guidance())
    parts = urlsplit(checked)
    local = parts.scheme.lower() == "file" or (parts.hostname or "").lower() in LOOPBACK_HOSTS
    sync_api = importlib.import_module("playwright.sync_api")
    sync_playwright = getattr(sync_api, "sync_playwright")
    browser: Any = None
    works: tuple[LedgerWork, ...] = ()
    try:
        with sync_playwright() as playwright:
            if local:
                browser = playwright.chromium.launch(headless=True)
                context = browser.new_context()
            else:
                try:
                    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                except Exception as error:  # noqa: BLE001
                    raise ShouquanError(browser_setup_guidance(port)) from error
                contexts = browser.contexts
                context = contexts[0] if contexts else browser.new_context()
            page = context.new_page()
            try:
                works = extract_ledger_from_page(page, checked, platform, today)
            finally:
                page.close()
    except ShouquanError:
        raise
    except Exception as error:  # noqa: BLE001
        raise ShouquanError(
            "浏览器只读没做成：Playwright 的浏览器启动不了。"
            "先运行 python3 -m playwright install chromium 装好浏览器组件；还不行就用手工导出（后台截图 / CSV）。"
        ) from error
    finally:
        if local and browser is not None:
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass
    if not works:
        raise ShouquanError(browser_empty_message(platform))
    platform_name = _platform_key(platform)
    return LedgerReading(
        channel=CHANNEL_BROWSER,
        platform=platform_name,
        fetched_on=today,
        works=works,
    )


def extract_ledger_from_page(page: Any, url: str, platform: str, today: str) -> tuple[LedgerWork, ...]:
    """打开会员后台的一页，只读拼完整快照并提取账号台账。"""
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    html = _read_only_snapshot(page)
    return extract_ledger_from_html(html, platform, today)


def extract_ledger_from_html(html: str, platform: str, today: str) -> tuple[LedgerWork, ...]:
    """从后台页面里一次提取多条作品：先按平台认卡片，认不出回退 `<table>`；缺的指标留空。"""
    del today  # 台账的取数日期由保存时统一写，不从页面文本里猜
    key = _platform_key(platform)
    if key in BROWSER_PLATFORMS:
        root = _parse_dom(html)
        cards = _parse_cards(root, key)
        works: list[LedgerWork] = []
        for card in cards:
            if not card.title and not card.metrics:
                continue
            converted = _ledger_work_from_card(card, key)
            if converted is not None:
                works.append(converted)
        if works:
            return tuple(works)
    parser = _TableParser()
    parser.feed(html)
    parser.close()
    rows: list[LedgerWork] = []
    for table in parser.tables:
        rows += _ledger_works_from_table(table, key)
    return tuple(rows)


# 卡片上的累计指标名 → 台账的五个指标位置。
LEDGER_CARD_METRICS: dict[str, str] = {
    "播放量": "plays",
    "点赞量": "likes",
    "收藏量": "collects",
    "分享量": "shares",
    "评论量": "comments",
}


def _ledger_work_from_card(card: _Card, platform: str) -> LedgerWork | None:
    title = card.title.strip()
    if not title:
        return None
    metrics: dict[str, str] = {}
    for label, raw in card.metrics:
        canonical = _card_metric(label)
        value = _number(raw)
        if canonical is None or value is None:
            continue
        field = LEDGER_CARD_METRICS.get(canonical)
        if field and field not in metrics:
            metrics[field] = value
    return LedgerWork(
        title=title,
        platform=platform,
        work_id=card.work_id or _work_id_from_link(card.link),
        link=card.link,
        published=card.published or "",
        plays=metrics.get("plays", ""),
        likes=metrics.get("likes", ""),
        collects=metrics.get("collects", ""),
        shares=metrics.get("shares", ""),
        comments=metrics.get("comments", ""),
    )


def _ledger_works_from_table(table: Sequence[Sequence[str]], platform: str) -> list[LedgerWork]:
    header_at = None
    header: Sequence[str] = ()
    for at, row in enumerate(table):
        if any(_is_title_header(cell) for cell in row) and any(_metric_for(cell) for cell in row):
            header_at, header = at, row
            break
    if header_at is None:
        return []
    title_at = next((at for at, cell in enumerate(header) if _is_title_header(cell)), None)
    if title_at is None:
        return []
    id_at = next((at for at, cell in enumerate(header) if " ".join(cell.split()) in ID_HEADERS), None)
    link_at = next((at for at, cell in enumerate(header) if " ".join(cell.split()) in LINK_HEADERS), None)
    date_at = next((at for at, cell in enumerate(header) if " ".join(cell.split()) in DATE_HEADERS), None)
    metric_columns = [(at, metric) for at, cell in enumerate(header) if (metric := _metric_for(cell))]
    works: list[LedgerWork] = []
    for row in table[header_at + 1 :]:
        title = row[title_at].strip() if title_at < len(row) else ""
        if not title:
            continue

        def cell(at: int | None) -> str:
            return row[at].strip() if at is not None and at < len(row) else ""

        metrics: dict[str, str] = {}
        for at, metric in metric_columns:
            field = LEDGER_CARD_METRICS.get(metric)
            if not field or field in metrics or at >= len(row):
                continue
            value = _number(row[at])
            if value is not None:
                metrics[field] = value
        link = cell(link_at)
        works.append(
            LedgerWork(
                title=title,
                platform=platform,
                work_id=cell(id_at) or _work_id_from_link(link),
                link=_safe_text(link) if link else "",
                published=_day(cell(date_at)) or "",
                plays=metrics.get("plays", ""),
                likes=metrics.get("likes", ""),
                collects=metrics.get("collects", ""),
                shares=metrics.get("shares", ""),
                comments=metrics.get("comments", ""),
            )
        )
    return works


ID_HEADERS = ("作品ID", "作品id", "ID", "id", "作品编号")
LINK_HEADERS = ("链接", "发布链接", "作品链接", "原视频链接", "来源链接")
WORK_ID_IN_LINK = re.compile(r"/(?:video|note|explore|short-video|feed)/([A-Za-z0-9_-]+)")
WORK_ID_IN_QUERY = re.compile(r"[?&](?:id|item_id|noteId|modal_id)=([A-Za-z0-9_-]+)")


def _work_id_from_link(link: str) -> str:
    for pattern in (WORK_ID_IN_LINK, WORK_ID_IN_QUERY):
        found = pattern.search(link or "")
        if found:
            return found.group(1)
    return ""


def _card_link(element: _Element) -> str:
    for node in _walk(element):
        if node.tag == "a":
            href = (node.attrs.get("href") or "").strip()
            if href:
                return _safe_text(href)
    return ""


def _card_work_id(element: _Element, link: str) -> str:
    for name in ("data-item-id", "data-aweme-id", "data-work-id", "data-note-id", "data-id"):
        value = (element.attrs.get(name) or "").strip()
        if value:
            return value
    return _work_id_from_link(link)


def browser_empty_message(platform: str, work: str | None = None) -> str:
    """页面打开了但没有数据表：说清可能的原因，并给出降级路线。"""
    if work:
        return (
            f"浏览器只读打开了{platform}后台页面，但没找到标题为《{work}》的作品行。"
            "可能是：标题跟内容记录里写的不完全一样；这一页还没加载出这条作品；或者这个浏览器里还没登录。"
            "先把这一页的数据加载出来，确认作品标题，再运行一次；也可以给 --作品 位置更准的标题。"
            "还是不行就用手工导出（后台截图 / CSV）。"
        )
    return (
        f"浏览器只读打开了{platform}后台页面，但没找到能复盘的作品数据。"
        "可能是：这个浏览器里还没登录；页面结构跟这个版本不一样；账号暂时没有数据；"
        "或者这一页还要往下滚动才加载出作品卡片。"
        "先在这个窗口里确认能正常看到作品数据；"
        "还是不行就用手工导出（后台截图 / CSV）。"
    )


# ---- 三个平台的真实卡片读法（2026-12-13 在真实后台实测 DOM，见 references/authorized.md） ----

# 视频号 post-data 里 5 个 data-item 的固定顺序（页面上只有图标、没有文字标签）。
SHIPINHAO_LABELS = ("浏览", "点赞", "评论", "转发", "推荐")
# 小红书 5 个 note-card__stat 的固定顺序（内联 svg 图标 + 数字，没有文字标签）。
XIAOHONGSHU_LABELS = ("观看", "评论", "点赞", "收藏", "分享")

# 卡片上的文字标签 → 复盘的指标名；五个累计指标用统一的叫法。
CARD_LABELS: dict[str, str] = {
    "播放": "播放量",
    "观看": "播放量",
    "浏览": "播放量",
    "点赞": "点赞量",
    "评论": "评论量",
    "分享": "分享量",
    "转发": "分享量",
    "收藏": "收藏量",
    "推荐": "推荐量",
}


@dataclass(frozen=True)
class _Card:
    """一张作品卡片：标题、发布日、页面上成对的（标签, 原始数值文字），以及链接与作品 ID。"""

    title: str
    published: str | None
    metrics: tuple[tuple[str, str], ...]
    link: str = ""
    work_id: str = ""


def _card_points(html: str, platform: str, today: str, want: str | None) -> list[DataPoint]:
    """按平台认卡片并转成数据点；这个平台没有卡片读法或一张卡片都没有时返回空列表。"""
    if platform not in BROWSER_PLATFORMS:
        return []
    root = _parse_dom(html)
    target = " ".join((want or "").split())
    points: list[DataPoint] = []
    for number, card in enumerate(_parse_cards(root, platform), start=1):
        if target and " ".join(card.title.split()) != target:
            continue
        source = _browser_source(platform, card.title, number)
        seen: set[str] = set()
        for label, raw in card.metrics:
            metric = _card_metric(label)
            value = _number(raw)
            if metric is None or value is None or metric in seen:
                continue
            seen.add(metric)
            note = f"浏览器只读 {platform} 后台作品卡片的「{label}」（取数时）"
            if card.published:
                note += f"；作品发布于 {card.published}"
            if value != raw:
                note += f"；页面原显示 {raw}"
            points.append(DataPoint(date=today, source=source, metric=metric, value=value, note=note))
    return points


def _card_metric(label: str) -> str | None:
    """卡片上的标签翻成复盘的指标名：五个累计指标认别名，率类与其余指标照页面自己的叫法记。"""
    text = " ".join(label.split())
    if not text:
        return None
    if text in CARD_LABELS:
        return CARD_LABELS[text]
    if any(word in text for word in SKIP_WORDS):  # 完播率、2秒跳出率、平均播放占比……原样记
        return text
    for metric, aliases in METRIC_ALIASES:
        if any(alias in text for alias in aliases):
            return metric
    return text


def _parse_cards(root: _Element, platform: str) -> list[_Card]:
    """按平台分派卡片读法；类名带哈希后缀，按前缀认（见各读法上的说明）。"""
    if platform == "抖音":
        return _douyin_cards(root)
    if platform == "视频号":
        return _shipinhao_cards(root)
    if platform == "小红书":
        return _xiaohongshu_cards(root)
    return []


def _douyin_cards(root: _Element) -> list[_Card]:
    """抖音创作者中心的作品卡片：最外层 creator-work-card-*（带哈希后缀、不含 ``__``）。

    标题 creator-work-card__title-*；发布 creator-work-card__publish-*（日期后面可能跟「流量减少」这类
    状态标签，只认其中的日期）；creator-work-card__metrics-* 下成对的 metric-label-* / metric-value-*。
    """
    cards: list[_Card] = []
    for element in _find_by_class(root, "creator-work-card"):
        title = _text_of(element, "creator-work-card__title")
        published = _published_of(element, "creator-work-card__publish")
        metrics: list[tuple[str, str]] = []
        for box in _find_by_class(element, "creator-work-card__metrics"):
            labels = _find_by_class(box, "metric-label")
            values = _find_by_class(box, "metric-value")
            for label, value in zip(labels, values):
                text = _label_text(label)
                raw = " ".join(_inner_text(value).split())
                if text and raw:
                    metrics.append((text, raw))
        link = _card_link(element)
        cards.append(
            _Card(
                title=title,
                published=published,
                metrics=tuple(metrics),
                link=link,
                work_id=_card_work_id(element, link),
            )
        )
    return cards


def _shipinhao_cards(root: _Element) -> list[_Card]:
    """视频号助手的视频卡片 post-feed-item：标题 post-title、时间 time-label，
    post-data 下 5 个 data-item 里的 count（顺序固定：浏览、点赞、评论、转发、推荐）。"""
    cards: list[_Card] = []
    for element in _find_by_class(root, "post-feed-item"):
        title = _text_of(element, "post-title")
        published = _published_of(element, "time-label")
        metrics: list[tuple[str, str]] = []
        items = [item for data in _find_by_class(element, "post-data") for item in _find_by_class(data, "data-item")]
        for label, item in zip(SHIPINHAO_LABELS, items):
            raw = " ".join(_text_of(item, "count").split())
            if raw:
                metrics.append((label, raw))
        link = _card_link(element)
        cards.append(
            _Card(
                title=title,
                published=published,
                metrics=tuple(metrics),
                link=link,
                work_id=_card_work_id(element, link),
            )
        )
    return cards


def _xiaohongshu_cards(root: _Element) -> list[_Card]:
    """小红书创作服务平台的笔记卡片 note-card：标题 note-card__title、时间 note-card__row--time，
    note-card__row--stats 下 5 个 note-card__stat（内联 svg + 数字，顺序固定：观看、评论、点赞、收藏、分享）。"""
    cards: list[_Card] = []
    for element in _find_by_class(root, "note-card"):
        # note-card__title-group 也带这个前缀，标题认精确的那一个。
        titled = _find_by_class(element, "note-card__title")
        exact = next((node for node in titled if "note-card__title" in node.classes), None)
        chosen = exact or (titled[0] if titled else None)
        title = " ".join(_inner_text(chosen).split()) if chosen is not None else ""
        published = _published_of(element, "note-card__row--time")
        metrics: list[tuple[str, str]] = []
        rows = _find_by_class(element, "note-card__row--stats")
        stats = [stat for row in rows for stat in _find_by_class(row, "note-card__stat")]
        for label, stat in zip(XIAOHONGSHU_LABELS, stats):
            raw = " ".join(_inner_text(stat).split())
            if raw:
                metrics.append((label, raw))
        link = _card_link(element)
        cards.append(
            _Card(
                title=title,
                published=published,
                metrics=tuple(metrics),
                link=link,
                work_id=_card_work_id(element, link),
            )
        )
    return cards


def _text_of(element: _Element, base: str) -> str:
    """element 里第一个带这个类前缀的后代的文字；没有就空着。"""
    found = _find_by_class(element, base)
    return " ".join(_inner_text(found[0]).split()) if found else ""


def _published_of(element: _Element, base: str) -> str | None:
    found = _find_by_class(element, base)
    return _day(_inner_text(found[0])) if found else None


def _label_text(element: _Element) -> str:
    """抖音指标的文字标签：优先标签里的文字（span），其次 title 属性。"""
    text = " ".join(_inner_text(element).split())
    if text:
        return text
    return " ".join((element.attrs.get("title") or "").split())


# ---- 最小 DOM 解析（只用标准库）：够认卡片用，不追求完整 HTML5 规范 ----


@dataclass
class _Element:
    """页面里的一个元素：标签、属性、按顺序排着的内容（文字或子元素）。"""

    tag: str
    attrs: dict[str, str]
    content: list[str | _Element]

    @property
    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()


_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
)


class _DomParser(HTMLParser):
    """把一段 HTML 解析成 _Element 树；没闭合的标签容忍（真实页面常有不规范的写法）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Element("#root", {}, [])
        self._stack: list[_Element] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = _Element(tag, {name: value or "" for name, value in attrs}, [])
        self._stack[-1].content.append(element)
        if tag not in _VOID_TAGS:
            self._stack.append(element)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._stack[-1].content.append(_Element(tag, {name: value or "" for name, value in attrs}, []))

    def handle_endtag(self, tag: str) -> None:
        for at in range(len(self._stack) - 1, 0, -1):
            if self._stack[at].tag == tag:
                del self._stack[at:]
                return

    def handle_data(self, data: str) -> None:
        self._stack[-1].content.append(data)


def _parse_dom(html: str) -> _Element:
    parser = _DomParser()
    parser.feed(html)
    parser.close()
    return parser.root


def _walk(element: _Element) -> Iterator[_Element]:
    """按文档顺序走一遍所有后代元素。"""
    for item in element.content:
        if isinstance(item, _Element):
            yield item
            yield from _walk(item)


def _find_by_class(element: _Element, base: str) -> list[_Element]:
    """所有带这个类前缀的后代：token 等于 base，或等于 base-<哈希后缀>（真实页面的类名带哈希）。"""
    return [node for node in _walk(element) if any(_is_class(token, base) for token in node.classes)]


def _is_class(token: str, base: str) -> bool:
    return token == base or token.startswith(base + "-")


def _inner_text(element: _Element) -> str:
    """元素里所有后代文字拼起来（不插空格；由调用方按需压空白）。"""
    parts: list[str] = []

    def gather(node: _Element) -> None:
        for item in node.content:
            if isinstance(item, str):
                parts.append(item)
            else:
                gather(item)

    gather(element)
    return "".join(parts)


class _TableParser(HTMLParser):
    """把页面里的 <table> 拆成一行一行的单元格文字；嵌套表格各归各的。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._stack: list[list[list[str]]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._stack.append([])
        elif tag == "tr" and self._stack:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._stack:
            if self._row:
                self._stack[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._stack:
            table = self._stack.pop()
            if table:
                self.tables.append(table)

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _table_points(
    table: Sequence[Sequence[str]], platform: str, today: str, want: str | None = None
) -> list[DataPoint]:
    """一张表：找到表头行，把每个指标列变成数据点。want 给标题时只留这一条作品。"""
    header_at = None
    header: Sequence[str] = ()
    for at, row in enumerate(table):
        if any(_metric_for(cell) for cell in row):
            header_at, header = at, row
            break
    if header_at is None:
        return []
    target = " ".join((want or "").split())
    title_at = next((at for at, cell in enumerate(header) if _is_title_header(cell)), None)
    date_at = next((at for at, cell in enumerate(header) if " ".join(cell.split()) in DATE_HEADERS), None)
    metric_columns = [(at, metric) for at, cell in enumerate(header) if (metric := _metric_for(cell))]
    points: list[DataPoint] = []
    for offsets, row in enumerate(table[header_at + 1 :], start=1):
        title = row[title_at] if title_at is not None and title_at < len(row) else ""
        if target and " ".join(title.split()) != target:
            continue
        source = _browser_source(platform, title, offsets)
        published = _day(row[date_at]) if date_at is not None and date_at < len(row) else None
        seen: set[str] = set()
        for at, metric in metric_columns:
            if metric in seen or at >= len(row):
                continue
            raw = row[at].strip()
            value = _number(raw)
            if value is None:
                continue
            seen.add(metric)
            note = f"浏览器只读 {platform} 后台作品列表的「{header[at]}」（取数时）"
            if published:
                note += f"；作品发布于 {published}"
            if value != raw:
                note += f"；页面原显示 {raw}"
            points.append(DataPoint(date=today, source=source, metric=metric, value=value, note=note))
    return points


def _is_title_header(cell: str) -> bool:
    return " ".join(cell.split()) in TITLE_HEADERS


def _metric_for(cell: str) -> str | None:
    """这个表头是不是某个累计指标；带「率」「平均」「时长」的列不是。"""
    text = " ".join(cell.split())
    if not text or any(word in text for word in SKIP_WORDS):
        return None
    for metric, names in METRIC_HEADERS:
        if any(name in text for name in names):
            return metric
    return None


def _browser_source(platform: str, title: str, number: int) -> str:
    clean = _text(title)
    if clean:
        return _safe_text(f"浏览器只读：{platform}「{clean}」")
    return f"浏览器只读：{platform} 第 {number} 行"


# ---- 小工具 ----


def _platform_key(platform: str) -> str:
    """把内容记录里的平台写法归到三个认识的名字上；认不出就原样返回。"""
    text = " ".join(platform.split())
    if "抖音" in text:
        return "抖音"
    if "小红书" in text:
        return "小红书"
    if "视频号" in text or "微信" in text:
        return "视频号"
    return text


def _safe_text(text: str) -> str:
    """标题这类会落盘的文字：剪掉网址的查询串，再过 redact（token、Cookie 一律不落到输出里）。"""
    flattened = " ".join(text.split())
    return redact.redact(URL_QUERY.sub(r"\1", flattened))


def _plain(raw: Any) -> str:
    """比对标题 / 作品 ID 用：只压空白，不做脱敏（脱敏会把要比对的字也换掉）。"""
    if isinstance(raw, str):
        return " ".join(raw.split())
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return str(raw)
    return ""


def _text(raw: Any) -> str:
    if isinstance(raw, str):
        return _safe_text(raw)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return str(raw)
    return ""


def _value(raw: Any) -> str | None:
    """统计字段的值：数字与数字字符串转成不带千分位的写法；认不出就不猜。"""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return str(raw)
    if isinstance(raw, float):
        return str(int(raw)) if raw.is_integer() else str(raw)
    if isinstance(raw, str):
        return _number(raw)
    return None


def _number(raw: str) -> str | None:
    """把「1,200」「1.2万」「21%」写成可比较的字符串；认不出返回 None。"""
    text = "".join(raw.split()).replace(",", "").replace("，", "")
    if not text:
        return None
    found = NUMBER.fullmatch(text)
    if found is None:
        return None
    number, unit, percent = found.groups()
    if unit:
        factor = 10000 if unit == "万" else 100000000
        scaled = float(number) * factor
        return f"{int(round(scaled))}{percent}"
    return f"{number}{percent}"


def _short_error(stderr: str) -> str:
    """CLI 的错误输出压成一行、抹掉凭据、截短；没有输出就说「没有说明」。"""
    text = redact.scrub(stderr or "", 200)
    return text or "CLI 没有说明原因"


def _day(raw: str) -> str | None:
    """从一段文字里认出发布日期：中文的「2026年12月09日」，或 2026-12-10 / 2026/12/10 / 2026.12.10。
    后面跟着时间（19:14）或「流量减少」这类状态标签没关系，只认其中的日期；认不出不猜。"""
    text = " ".join(raw.split())
    for pattern in (CN_DATE, PLAIN_DATE):
        found = pattern.search(text)
        if found is None:
            continue
        year, month, day = (int(part) for part in found.groups())
        try:
            return datetime(year, month, day).date().isoformat()
        except ValueError:
            return None
    return None


def _show_path(path: Path) -> str:
    """摆一个路径给会员看；家目录缩成 ~。"""
    try:
        return "~/" + str(path.expanduser().relative_to(Path.home()))
    except ValueError:
        return str(path)
