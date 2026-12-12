"""复盘的授权读取通道：只读会员自己账号后台的数据，喂给 ticket 14 的复盘管道。

两条通道，纪律相同（ADR-0001 与它的修正段）：

- **官方 CLI（主力，目前只有抖音）**：检测 ``douyin-open-cli``，登录交给 CLI 自己
  （扫码 OAuth，MMB 不碰凭据），调 ``video list`` 取本账号作品与统计，归一化成数据点。
- **浏览器只读（补充，小红书 / 视频号）**：Playwright 连接会员本机已登录的浏览器，
  只打开会员账号后台的一页、只读页面内容；不发任何写请求，不点按钮、不填表、不提交。

硬纪律：

- **默认关闭、逐次同意**：没有当次的 ``--同意``，这个模块一个字节都不读（不跑 CLI、不开浏览器）。
- **只读**：只做查询与页面读取；不发布、不修改、不点赞、不评论、不关注、不删除。
- **凭据不落盘、不输出**：不导出 Cookie / 会话 / 令牌；不打印带 token 的直链；落盘前过 ``mmb/redact.py``。
- **不绕过**：验证码、滑块、风控挑战一律不碰；读不到就如实说缺什么，并给出改用手工导出的路线。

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
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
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

# 浏览器只读只认这些平台后台域名；抖音走官方 CLI，不走浏览器。
PLATFORM_HOSTS: dict[str, tuple[str, ...]] = {
    "抖音": ("creator.douyin.com",),
    "小红书": ("creator.xiaohongshu.com",),
    "视频号": ("channels.weixin.qq.com",),
}
BROWSER_PLATFORMS = ("小红书", "视频号")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

# 账号后台里放作品数据的那几段路径；别的页面不打开（只读必要页面，不逛后台）。
PLATFORM_PATHS: dict[str, tuple[str, ...]] = {
    "小红书": ("/creator/", "/new/creator/"),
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


# ---- 给会员和 agent 看的中文说明 ----


def risk_notice(channel: str) -> str:
    """同意之前必须让会员看到的话：能读什么、风险、失败怎么办、不想授权怎么办。"""
    if channel == CHANNEL_CLI:
        return "\n".join(
            [
                "【授权读取 · 抖音官方 CLI】",
                "能读什么：只读你自己抖音账号的作品列表（标题、发布时间，以及平台返回的播放、点赞、评论、分享、收藏这类统计）。",
                "          不读别人的账号；不发布、不修改、不点赞、不评论、不关注、不删除。",
                "要先同意：一次同意只对这一次读取有效，MMB 不会记住，也不会自动再读。会员在对话里明确说同意后，",
                "          agent 才加 --同意 运行；没有 --同意，脚本只打印这段说明，什么都不读。",
                "风险：即使走官方 CLI，平台也可能把自动化访问当成异常，限制账号或让登录失效。",
                "      读取本身不改你的内容，但账号会怎么判由平台决定；不同意就完全不用读。",
                "读取失败怎么办：CLI 没装会给出官方安装说明；没登录会引导你扫码授权；没有权限或没有数据，",
                "                会如实说缺什么；验证码与风控一律不绕。",
                "不想授权怎么办：用手工导出——你自己从抖音后台导出截图或 CSV，交给复盘（会员交付通道，零授权、零风险）。",
            ]
        )
    if channel == CHANNEL_BROWSER:
        return "\n".join(
            [
                "【授权读取 · 浏览器只读（小红书 / 视频号）】",
                "能读什么：只打开你自己账号后台的一个页面，读页面上已经显示的作品数据（标题、播放、点赞、评论这类统计）。",
                "          只读页面，不点按钮、不填表、不提交；不发布、不修改、不点赞、不评论、不关注、不删除。",
                "要先同意：每次读取都要重新同意，只对当次有效，MMB 不会记住。会员明确说同意后，agent 才加 --同意 运行。",
                "风险：平台可能把自动化访问当成异常，限制账号、弹验证码或滑块。MMB 不碰验证码、不绕风控；",
                "      一旦被挡住就停下来告诉你，绝不硬闯。",
                "读取失败怎么办：没装 Playwright 会给安装说明；连不上已登录的浏览器会给启动方法；",
                "                页面里没有数据表会如实说缺什么。",
                "不想授权怎么办：用手工导出——把后台截图或 CSV 交给复盘（会员交付通道，零授权、零风险）。",
            ]
        )
    raise ShouquanError(f"不认识的读取通道「{channel}」：只认 {CHANNEL_CLI}（官方 CLI）与 {CHANNEL_BROWSER}（浏览器只读）。")


def consent_missing_text(channel: str) -> str:
    """没有 --同意 时的输出：先讲清楚，再说明怎么同意。"""
    return "\n".join(
        [
            risk_notice(channel),
            "",
            "还没有同意：本次没有读取任何东西（没有运行 CLI、没有打开浏览器）。",
            "把上面的说明用大白话讲给会员；他明确说「同意这一次」后，再加 --同意 重新运行。",
        ]
    )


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
        f"  {CLI_NAME} auth login --begin    （登录流程见下；MMB 不替你扫码、不碰凭据）",
        "",
        "MMB 不替你下载、不替你安装，也不替你登录。装不上不影响复盘：",
        "改用手工导出通道——你自己从抖音后台导出截图或 CSV，交给复盘，零授权、零风险。",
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
            "登录交给 CLI 自己管：MMB 不打印、不保存、不转发 token 与私钥。不想授权就用手工导出（截图 / CSV）。",
        ]
    )


def playwright_guidance() -> str:
    """本机没有 Playwright 时的中文说明。"""
    return "\n".join(
        [
            "浏览器只读要在你这台电脑上装 Playwright（可选依赖，MMB 不替你装）：",
            "  python3 -m pip install playwright",
            "  python3 -m playwright install chromium",
            "  （Windows 上把 python3 换成 py。）",
            "装好以后再运行一次。装不上也不影响复盘：",
            "改用手工导出通道——把平台后台的截图或 CSV 交给复盘，零授权、零风险。",
        ]
    )


def browser_setup_guidance(port: int) -> str:
    """连不上会员浏览器时的启动说明。"""
    return "\n".join(
        [
            f"浏览器只读连不上你打开的浏览器（本机调试端口 {port}）。先把浏览器用调试端口打开再试：",
            "  1. 完全退出日常在用的浏览器。",
            "  2. 复制一份自己的浏览器配置（登录状态会一起带过去），例如~/.mmb/browser-profile；",
            "     MMB 不读、不导出里面的 Cookie，只是让浏览器自己带着登录状态启动。",
            "  3. 用这份配置启动，并开调试端口：",
            f'     Chrome（Linux）：google-chrome --remote-debugging-port={port} --user-data-dir="$HOME/.mmb/browser-profile"',
            f'     Chrome（macOS）：“/Applications/Google Chrome.app/Contents/MacOS/Google Chrome” --remote-debugging-port={port} --user-data-dir="$HOME/.mmb/browser-profile"',
            f'     Edge（Windows）：msedge --remote-debugging-port={port} --user-data-dir="%USERPROFILE%\\.mmb\\browser-profile"',
            "  4. 在这个窗口里登录平台后台，确认能正常看到作品数据，再重新运行复盘。",
            "只读：MMB 只打开这一页读内容，不点按钮、不提交表单、不改你的内容；不碰验证码、不绕风控。",
        ]
    )


def platform_note(platform: str) -> str:
    """这个平台该走哪条通道。"""
    key = _platform_key(platform)
    if key == "抖音":
        return "抖音走官方 CLI（主力通道）；浏览器只读不用于抖音，CLI 做不到时请改用手工导出。"
    if key in BROWSER_PLATFORMS:
        return f"{key}走浏览器只读（补充通道）：需要本机装 Playwright，并且每次读取前会员明确同意当次。"
    return f"「{platform or '没写平台'}」不在授权读取的覆盖范围：只覆盖抖音（官方 CLI）与小红书、视频号（浏览器只读）。请用手工导出。"


# ---- 抖音官方 CLI ----


def detect_cli(explicit_path: str | None = None, which: Callable[[str], str | None] = shutil.which) -> Path | None:
    """找抖音官方 CLI：会员指定了路径就用它，否则在 PATH 里找。找不到返回 None。"""
    if explicit_path:
        path = Path(explicit_path).expanduser()
        return path if path.is_file() else None
    found = which(CLI_NAME)
    return Path(found) if found else None


def cli_command(cli: Path) -> list[str]:
    """怎么调用这份 CLI：普通的可执行文件直接跑；测试用的 .py 夹具用当前 Python 解释器跑。"""
    if cli.suffix.lower() == ".py":
        return [sys.executable, str(cli)]
    return [str(cli)]


def read_cli(cli: Path, platform: str, today: str, count: int = 20, work: str | None = None) -> Reading:
    """经官方 CLI 读本账号作品，归一化成数据点。不碰凭据、不写平台。

    work 给作品 ID 或与平台一致的作品标题时，只复盘这一条；不给就返回这次读到的全部作品。
    """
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
    items = _items(payload)
    selected = _select_items(items, work)
    points, warnings = _normalize_items(selected, today)
    if not points:
        raise ShouquanError(
            "官方 CLI 这次没有给出能复盘的数据：作品列表是空的，或返回的作品里没有播放、点赞这类统计。"
            "可能还没发布作品、授权范围只有作品列表、或这段时间没有作品。"
            "不猜数字；可以用手工导出（后台截图 / CSV）补充。"
        )
    return Reading(channel=CHANNEL_CLI, fetched_on=today, points=points, warnings=warnings)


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
    if key == "抖音":
        raise ShouquanError("抖音走官方 CLI，不用浏览器通道。CLI 做不到时请改用手工导出，不要偷偷切浏览器。")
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
    """打开一页、读它的 HTML、提取作品数据。对页面只调用 goto 与 content，只读。"""
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    html = page.content()
    return extract_backend_rows(str(html), platform, today, want=want)


def extract_backend_rows(html: str, platform: str, today: str, want: str | None = None) -> tuple[DataPoint, ...]:
    """从后台页面的表格里提取作品数据。认不出表格就不猜，交给调用方说明缺什么。

    want 给作品标题时只留这一条；标题与页面上完全一致才认。
    """
    parser = _TableParser()
    parser.feed(html)
    parser.close()
    key = _platform_key(platform)
    points: list[DataPoint] = []
    for table in parser.tables:
        points += _table_points(table, key, today, want)
    return tuple(points)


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
        f"浏览器只读打开了{platform}后台页面，但页面里没找到能复盘的数据表。"
        "可能是：这个浏览器里还没登录；页面结构跟这个版本不一样；账号暂时没有数据。"
        "MMB 不碰验证码、不绕风控。先在这个窗口里确认能正常看到作品数据；"
        "还是不行就用手工导出（后台截图 / CSV）。"
    )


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
    """认 2026-12-10 / 2026/12/10 / 2026.12.10 这几种日期写法；认不出不猜。"""
    text = " ".join(raw.split())
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    return None


def _show_path(path: Path) -> str:
    """摆一个路径给会员看；家目录缩成 ~。"""
    try:
        return "~/" + str(path.expanduser().relative_to(Path.home()))
    except ValueError:
        return str(path)
