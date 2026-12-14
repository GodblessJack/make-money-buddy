"""自动发布：把成片发到抖音、小红书、视频号，最后一步留给会员亲手点。

能力矩阵照实写，不夸大（2026-12 核对 `douyin-open-cli` 的全部命令）：

- **抖音官方 CLI（douyin-open-cli）**：只有授权（auth login/status/logout）、作品读取
  （video list/text/parse）、收藏查询（user favorites）、版本更新（self update）与 help，
  **没有发布 / 上传子命令**。所以本版三平台都走浏览器辅助；哪天 CLI 的 help 里真的出现发布命令，
  脚本会照实说「可以交给 CLI」，具体参数以它当次的 help 为准，MMB 不猜。
- **浏览器辅助发布（三平台通用）**：用 Playwright 连接会员自己登录着的浏览器（本机调试端口），
  打开平台创作者后台上传页，自动填标题、正文、标签并选好视频文件；**「发布」按钮留给会员亲手点**。
  全自动发出去有风控与审核的不可预期性，最后一击留给人最稳。会员明确说「直接发」且 CLI 支持时，
  才交给 CLI 全自动。
- **发布之后**：会员点完发布、把作品链接发回来，运行本脚本 ``--记录发布``——阶段推进「已发布」、
  链接写进 ``brain/shipin/`` 的内容记录，时间线留一条，问问与复盘读得到。

本模块只做确定性的那几步：能力矩阵、上传页地址、文案 JSON → 填表参数、Playwright 填表封装、
内容记录阶段推进。网页上的选择器会随平台改版而变化，填不上的项逐条如实说，由 agent 看着页面补齐。

只用 Python 标准库；Playwright 是可选外部依赖，缺了给出安装说明。提示全部是中文。
"""

from __future__ import annotations

import argparse
import importlib
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import brain, fabuwenan, shipin, shouquan, tools, xiangmu
from .links import show

# 这个 skill 的名字；日志与给会员看的位置按它写。
SKILL = "mmb-fabu"

# 工作日志与时间线里的「谁」。
LOG_ACTOR = "发布"

DOUYIN = "抖音"
XIAOHONGSHU = "小红书"
SHIPINHAO = "视频号"
PLATFORMS = (DOUYIN, XIAOHONGSHU, SHIPINHAO)

# 官方 CLI 的名字与安装说明（跟复盘的授权读取用同一份，会员只需要认一个名字）。
CLI_NAME = shouquan.CLI_NAME
CLI_INSTALL_URL = shouquan.CLI_INSTALL_URL

# 三个平台的创作者后台上传页：浏览器辅助发布从这里开始。
UPLOAD_PAGES: dict[str, str] = {
    DOUYIN: "https://creator.douyin.com/creator-micro/content/upload",
    XIAOHONGSHU: "https://creator.xiaohongshu.com/publish/publish",
    SHIPINHAO: "https://channels.weixin.qq.com/platform/post/create",
}

# CLI 的 help 里出现这些词，才认为它这一版支持发布 / 上传。
PUBLISH_WORDS = ("publish", "upload", "发布", "上传")

# 各平台发布标题的常见上限（行业经验值，不是平台官方公布的硬规则）；超过了先提醒，不替会员截断。
TITLE_LIMITS: dict[str, int] = {XIAOHONGSHU: 20, DOUYIN: 55}

# 上传页上填表用的选择器：按顺序试，第一个找得到的就用。平台一改版就可能失效——
# 填不上会逐条说清，由 agent 看着页面补齐；这里不猜、也不点「发布」。
SELECTORS: dict[str, dict[str, tuple[str, ...]]] = {
    DOUYIN: {
        "file": ('input[type="file"]',),
        "title": (
            'input[placeholder*="标题"]',
            'textarea[placeholder*="标题"]',
            'input[placeholder*="作品名称"]',
        ),
        "body": (
            'div[contenteditable="true"]',
            'textarea[placeholder*="作品描述"]',
            'textarea[placeholder*="描述"]',
        ),
    },
    XIAOHONGSHU: {
        "file": ('input[type="file"]',),
        "title": (
            'input[placeholder*="标题"]',
            'textarea[placeholder*="标题"]',
        ),
        "body": (
            'div[contenteditable="true"]',
            'textarea[placeholder*="正文"]',
            'textarea[placeholder*="描述"]',
        ),
    },
    SHIPINHAO: {
        "file": ('input[type="file"]',),
        "title": (
            'input[placeholder*="标题"]',
            'input[placeholder*="短标题"]',
        ),
        "body": (
            'div[contenteditable="true"]',
            'textarea[placeholder*="描述"]',
            'textarea[placeholder*="正文"]',
        ),
    },
}


class FabuError(Exception):
    """这一趟发布做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- 能力矩阵 ----

@dataclass(frozen=True)
class Capability:
    """这台电脑上官方 CLI 的情况：找没找到、它的 help 里有没有发布命令。"""

    cli: str | None
    cli_publishes: bool


def help_mentions_publish(text: str) -> bool:
    """CLI 的 help 里有没有发布 / 上传相关的命令。"""
    lowered = text.lower()
    return any(word in lowered for word in PUBLISH_WORDS)


def read_cli_help(cli: str) -> str:
    """跑一次 `<cli> --help` 取它的帮助文字（help 不访问网络）。

    跑不起来、超时、没装，一律当「读不到」，不挡发布：返回空字符串。
    """
    try:
        done = subprocess.run(
            [cli, "--help"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return f"{done.stdout}\n{done.stderr}"


def capability(
    find_tool: Callable[[str], str | None] | None = None,
    help_reader: Callable[[str], str] | None = None,
) -> Capability:
    """探测官方 CLI：先找本机有没有 douyin-open-cli，再看它的 help 里有没有发布命令。

    find_tool / help_reader 可以注入，测试全离线；默认用 mmb/tools.find_tool 与真实子进程。
    """
    finder = find_tool or tools.find_tool
    reader = help_reader or read_cli_help
    cli = finder(CLI_NAME)
    if not cli:
        return Capability(cli=None, cli_publishes=False)
    return Capability(cli=cli, cli_publishes=help_mentions_publish(reader(cli)))


def capability_lines(cap: Capability) -> list[str]:
    """把能力矩阵写成会员和 agent 看得懂的中文。照实说，不夸大。"""
    lines = [
        "MMB 自动发布：三个平台各怎么发（能力矩阵照实写）。",
        "",
        "官方 CLI 的现状（2026-12 核对 `交接文档/参考/抖音CLI/` 的全部说明）：",
        f"  命令只有 auth login/status/logout、video list/text/parse、user favorites、self update、help——",
        "  没有 publish / upload 这种发布命令，也读不到「发布作品」的接口。",
        "",
    ]
    if cap.cli:
        lines.append(f"  本机：找到了 {CLI_NAME}（{show(Path(cap.cli))}）。")
        if cap.cli_publishes:
            lines.append(
                "  它的 --help 里出现了发布 / 上传命令：抖音可以交给官方 CLI 发；"
                "扫码授权由 CLI 自己引导。具体子命令与参数以 `" + CLI_NAME + " help <命令>` 当次实际输出为准，MMB 不猜。"
            )
        else:
            lines.append("  但它这一版没有发布 / 上传命令：抖音也走浏览器辅助。")
    else:
        lines.append(f"  本机：没找到 {CLI_NAME}。安装说明：{CLI_INSTALL_URL}")
        lines.append("  装不装都不影响发布：三个平台都可以走浏览器辅助。")
    lines += ["", "三个平台怎么发："]
    for platform in PLATFORMS:
        if platform == DOUYIN and cap.cli_publishes:
            lines.append(f"- {DOUYIN}：官方 CLI 支持发布，可以交给它；想自己看着发也可以走浏览器辅助。")
        else:
            lines.append(f"- {platform}：浏览器辅助发布——{UPLOAD_PAGES[platform]}")
        lines.append("  用会员自己登录着的浏览器打开上传页，自动填标题 / 正文 / 标签并选好视频文件；")
        lines.append("  最后「发布」按钮留给会员亲手点（全自动发出去有风控与审核的不可预期性）。")
    lines += [
        "",
        "文案来源：mmb-fabuwenan 那份文案文件（同一份 JSON，小红书 / 抖音各一版；视频号没有单独一版时沿用抖音版）。",
    ]
    return lines


def platform_key(raw: str) -> str:
    """把平台的各种写法归到三个认识的名字上；认不出就说清只认哪三个。"""
    text = " ".join(str(raw).split())
    if "抖音" in text:
        return DOUYIN
    if "小红书" in text:
        return XIAOHONGSHU
    if "视频号" in text or "微信" in text:
        return SHIPINHAO
    raise FabuError(f"不认识的平台「{raw}」：只认 {'、'.join(PLATFORMS)}。")


def upload_url(platform: str) -> str:
    """这个平台的创作者后台上传页。"""
    return UPLOAD_PAGES[platform_key(platform)]


# ---- 文案 JSON → 填表参数 ----

@dataclass(frozen=True)
class FillParams:
    """要填进上传页的一版文案：标题、正文、标签，外加置顶评论与 CTA 供参考。"""

    platform: str
    title: str
    body: str
    tags: tuple[str, ...]
    pinned: tuple[str, ...] = ()
    cta: str = ""
    source: str = ""
    warnings: tuple[str, ...] = ()

    @property
    def caption(self) -> str:
        """正文与标签连起来的样子：标签以 #话题 写在正文末尾。"""
        tags = " ".join(f"#{tag}" for tag in self.tags)
        return f"{self.body.rstrip()}\n\n{tags}".strip()


def params_from_copy(copy: fabuwenan.Copy, platform: str) -> FillParams:
    """从 mmb-fabuwenan 的文案里取这个平台的一版，转成填表参数。

    视频号没有单独一版时，沿用抖音版并如实说一句；别的平台没有对应版本就报错。
    """
    key = platform_key(platform)
    chosen = next((version for version in copy.versions if version.platform.name == key), None)
    warnings: list[str] = []
    if chosen is None and key == SHIPINHAO:
        chosen = next((version for version in copy.versions if version.platform.name == DOUYIN), None)
        if chosen is not None:
            warnings.append("文案里没有视频号单独的一版，这次沿用抖音版的标题、正文与标签；发布前请会员看一眼。")
    if chosen is None:
        raise FabuError(f"文案里没有{key}这一版：发布文案要写小红书与抖音两版；视频号没有单独一版时沿用抖音版。")
    return FillParams(
        platform=key,
        title=chosen.title,
        body=chosen.body,
        tags=chosen.tags,
        pinned=chosen.pinned,
        cta=copy.cta,
        source=copy.title,
        warnings=tuple(warnings),
    )


def read_params(given: str, platform: str) -> FillParams:
    """读会员手上那份文案文件（就是 mmb-fabuwenan --save 用的同一份 JSON），取一个平台的一版。"""
    try:
        copy = fabuwenan.read_copy(given)
    except fabuwenan.CopyError as error:
        raise FabuError(f"发布文案文件读不出来：{error}") from error
    return params_from_copy(copy, platform)


def param_notes(params: FillParams) -> list[str]:
    """填表前的提醒：标题长度、平台口径、填不上时怎么办。"""
    notes: list[str] = []
    limit = TITLE_LIMITS.get(params.platform)
    if limit is not None and len(params.title.strip()) > limit:
        notes.append(
            f"{params.platform}标题现在 {len(params.title.strip())} 字，超过常见的 {limit} 字上限；"
            "照会员的来，或者回到发布文案改短再发。"
        )
    notes += list(params.warnings)
    if params.pinned:
        notes.append("置顶评论发布后要另外去评论区置顶；上传页填不了它，这里只把它随身带着。")
    return notes


# ---- 浏览器辅助：Playwright 填表（最后一步不点） ----

@dataclass(frozen=True)
class FillReport:
    """一次浏览器辅助的结果：停在哪个页面、填上了什么、还差什么。"""

    platform: str
    url: str
    video: str
    filled: tuple[str, ...]
    missing: tuple[str, ...]
    warnings: tuple[str, ...] = ()


def _first(page: Any, selectors: Sequence[str]) -> Any | None:
    """页面上第一个找得到的元素；都找不到返回 None。选择器失效不该把整件事打断。"""
    for selector in selectors:
        try:
            element = page.query_selector(selector)
        except Exception:  # noqa: BLE001 —— 页面还没加载完、选择器非法，都当没找到
            element = None
        if element is not None:
            return element
    return None


def _attempt(label: str, action: Callable[[], None], filled: list[str], missing: list[str]) -> None:
    """做一步填表：成了记进 filled，没成记进 missing，不把异常甩给会员。"""
    try:
        action()
    except Exception as error:  # noqa: BLE001 —— Playwright 的异常类型只有装了它之后才存在
        missing.append(f"{label}（没填上：{type(error).__name__}）")
        return
    filled.append(label)


def fill_form(page: Any, params: FillParams, video: Path) -> FillReport:
    """打开这个平台的上传页，填好标题、正文与标签，选好视频文件——**不点发布**。

    只调用 goto（打开页面）、query_selector（找元素）、fill（填字）、set_input_files（选文件）；
    对页面上的按钮不看不点，尤其不碰「发布」。
    """
    if not video.is_file():
        raise FabuError(f"找不到要发布的视频文件：{show(video)}。先确认成片路径，再运行一次。")
    key = platform_key(params.platform)
    url = upload_url(key)
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    selectors = SELECTORS[key]
    filled: list[str] = []
    missing: list[str] = []

    file_input = _first(page, selectors["file"])
    if file_input is None:
        missing.append("视频文件（没找到上传控件）")
    else:
        _attempt("视频文件", lambda: file_input.set_input_files(str(video)), filled, missing)

    title = _first(page, selectors["title"])
    if title is None:
        missing.append("标题（没找到标题输入框）")
    else:
        _attempt("标题", lambda: title.fill(params.title), filled, missing)

    body = _first(page, selectors["body"])
    if body is None:
        missing.append("正文与标签（没找到正文输入框）")
    else:
        _attempt("正文与标签", lambda: body.fill(params.caption), filled, missing)

    warnings = list(params.warnings)
    if missing:
        warnings.append(
            "平台页面跟脚本里的选择器对不上时会有填不上的项：照上面「没填上」的清单，"
            "在那个已经打开的页面上手动补齐，再交给会员检查。"
        )
    return FillReport(
        platform=key,
        url=url,
        video=str(video),
        filled=tuple(filled),
        missing=tuple(missing),
        warnings=tuple(warnings),
    )


@contextmanager
def playwright_page(port: int) -> Iterator[Any]:
    """连接会员自己登录着的浏览器（本机调试端口），开一个页面交给填表；不关页面、不关浏览器。

    连接方式与复盘的授权读取同一套（mmb/shouquan.py）：只连本机，不经外网。
    """
    if not shouquan.playwright_available():
        raise FabuError(shouquan.playwright_guidance())
    sync_api = importlib.import_module("playwright.sync_api")
    sync_playwright = getattr(sync_api, "sync_playwright")
    try:
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            except Exception as error:  # noqa: BLE001 —— Playwright 的异常类型只有装了它之后才存在
                raise FabuError(shouquan.browser_setup_guidance(port)) from error
            contexts = browser.contexts
            context = contexts[0] if contexts else browser.new_context()
            page = context.new_page()
            yield page
            # 这里故意不关页面：会员要在这一页上检查并亲手点发布。
    except FabuError:
        raise
    except Exception as error:  # noqa: BLE001 —— 启动/连接 Playwright 的失败有很多种，统一翻成中文
        raise FabuError(
            "浏览器辅助发布没做成：Playwright 起不来或上传页打不开。"
            "先运行 python3 -m playwright install chromium 装好浏览器组件；还不行就看下面的浏览器启动说明。\n"
            + shouquan.browser_setup_guidance(port)
        ) from error


def open_and_fill(
    params: FillParams,
    video: Path,
    port: int = 9222,
    launcher: Callable[[int], AbstractContextManager[Any]] | None = None,
) -> FillReport:
    """在会员的浏览器里打开上传页并填好表；测试里可以注入一个假的 launcher，全离线。"""
    make = launcher or playwright_page
    with make(port) as page:
        return fill_form(page, params, video)


def fill_guidance(report: FillReport) -> str:
    """填完之后对会员说的话：停在哪一步、填了什么、下一步怎么点。"""
    lines = [
        f"已经在浏览器里打开{report.platform}的上传页：{report.url}",
        f"  视频文件：{report.video}",
        "  已经填好：" + ("、".join(report.filled) if report.filled else "（一项都没填上）"),
    ]
    if report.missing:
        lines.append("  没填上：" + "、".join(report.missing))
    for warning in report.warnings:
        lines.append(f"  提醒：{warning}")
    lines += [
        "",
        "页面停在发布前的最后一步：请会员亲眼看一遍标题、正文、标签、封面与视频，确认没问题后自己点「发布」。",
        "MMB 不替会员点最后一下：全自动发出去有风控与审核的不可预期性，最后一击留给人最稳。",
        "会员点完发布、把作品链接发回来之后，运行本脚本 --记录发布 <编号> --平台 <平台> --链接 <链接>，",
        "把阶段推进「已发布」并写进内容记录；问问与复盘读得到。",
    ]
    return "\n".join(lines)


# ---- 发布之后：阶段推进与链接 ----

def record_publish(home: Path, serial: str, platform: str, link: str = "", project: str = "") -> str:
    """会员亲手点了发布之后：把内容记录推进到「已发布」，写进链接与时间线，工作日志留一条。

    阶段只前进不倒退：已经走到「复盘」的记录保持「复盘」，不拽回来。
    """
    digits = " ".join(str(serial).split())
    if not digits.isdigit():
        raise FabuError(f"记录编号要写成数字，例如 001；收到的是「{serial}」。")
    number = f"{int(digits):03d}"
    path = shipin.page_path(home, number)
    if not path.is_file():
        raise FabuError(
            f"大脑里没有编号 {number} 的内容记录（{show(path)}）。"
            "内容记录是剪口播 / 发布文案时关联的那一条；先确认编号，再运行一次。"
        )
    key = platform_key(platform)
    clean_link = " ".join(str(link).split())
    today = brain.today()
    title = brain.read_field(path, "标题") or f"第 {number} 条"
    current = brain.read_field(path, "阶段") or ""

    chosen = project.strip() or (brain.read_field(path, "项目") or "")
    try:
        claimed = xiangmu.claim(home, project=chosen, title=title, platform=key)
    except xiangmu.XiangmuError as error:
        raise FabuError(str(error)) from error
    project_serial = claimed.serial if claimed is not None else ""

    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise FabuError(f"内容记录 {show(path)} 读不出来（{error.strerror or error}）。") from error
    duplicate = bool(clean_link) and clean_link in text and f"{LOG_ACTOR}：" in text

    fields: dict[str, str] = {}
    advanced = False
    if current not in shipin.STAGES or shipin.STAGES.index(current) <= shipin.STAGES.index(shipin.PUBLISHED):
        if current != shipin.PUBLISHED:
            fields["阶段"] = shipin.PUBLISHED
            advanced = True
    if clean_link:
        fields["发布链接"] = clean_link
    if project_serial and (brain.read_field(path, "项目") or "") != project_serial:
        fields["项目"] = project_serial

    entry = f"{today} {LOG_ACTOR}：已在{key}发布"
    entry += f"，链接 {clean_link}。" if clean_link else "；链接还没拿到，拿到后补。"
    entries: list[str] = [] if duplicate else [entry]
    if not fields and not entries:
        return f"这条已经记过了：内容记录 {number}《{title}》在{key}发布，阶段「{current or '没标'}」，链接 {clean_link}。"

    try:
        shipin.update(path, fields, entries)
    except shipin.ShipinError as error:
        raise FabuError(str(error)) from error
    if project_serial:
        try:
            xiangmu.attach(home, project_serial, brain_page=f"brain/shipin/{number}.md")
        except xiangmu.XiangmuError as error:
            raise FabuError(f"发布记录写好了，但项目页没更新：{error}") from error

    unlogged = ""
    try:
        brain.log(home, LOG_ACTOR, f"《{title}》已在{key}发布" + (f"，链接 {clean_link}" if clean_link else ""))
    except brain.BrainError as error:
        unlogged = f"（工作日志没记上：{error}；不影响内容记录）"

    before = current or "没标"
    after = brain.read_field(path, "阶段") or "没标"
    stage_line = f"阶段：{before} → {after}" if advanced else f"阶段：保持「{after}」"
    lines = [
        f"已记录发布：内容记录 {number}《{title}》，平台{key}。",
        f"  {stage_line}",
        f"  发布链接：{clean_link or '（还没给，拿到后运行 --记录发布 再补一次）'}",
        f"  时间线：{entry}",
        "  问问与复盘读得到这个阶段。",
    ]
    if unlogged:
        lines.append(f"  {unlogged}")
    return "\n".join(lines)


# ---- 不带参数：能力矩阵与下一步 ----

def brief() -> str:
    """不带参数时摆出能力矩阵，并告诉 agent 接下来怎么做。"""
    cap = capability()
    lines = capability_lines(cap)
    lines += [
        "",
        "接下来（照 SKILL.md 做）：",
        "- 成片剪好、发布文案写好后，拿那份文案文件与成片路径运行：",
        "  python3 <本 skill 的目录>/scripts/fabu.py --打开 <平台> --视频 <成片> --文案 <文案文件> [--记录 编号] [--端口 9222]",
        "  它打开平台上上传页、填好标题 / 正文 / 标签并选好视频，停在发布前最后一步；「发布」留给会员亲手点。",
        "- 浏览器要能连上：用带调试端口的 Chrome 打开平台后台并登录（脚本连不上时会打印启动方法）。",
        "- 会员点完发布后：fabu.py --记录发布 <编号> --平台 <平台> --链接 <作品链接>。",
        "- 平台上的选择器会改版；填表时没填上的项脚本会逐条说，你看着页面手动补齐再交给会员。",
    ]
    return "\n".join(lines)


# ---- 入口 ----

USAGE = (
    "用法：python3 fabu.py                       看三个平台怎么发（能力矩阵）与下一步\n"
    "      python3 fabu.py --能力                同上\n"
    "      python3 fabu.py --打开 平台 --视频 成片 --文案 文案文件 [--记录 编号] [--端口 9222]\n"
    "                                            浏览器辅助：打开上传页、填好表单，停在发布前；发布留给会员点\n"
    "      python3 fabu.py --记录发布 编号 --平台 平台 [--链接 作品链接]\n"
    "                                            会员点完发布后：阶段推进「已发布」，链接写进内容记录\n"
    "\n"
    "选项：\n"
    "  --打开 平台       抖音 / 小红书 / 视频号\n"
    "  --视频 路径       要发布的成片文件\n"
    "  --文案 路径       发布文案文件（mmb-fabuwenan 用的同一份 JSON）\n"
    "  --记录 编号       关联的内容记录（brain/shipin/ 的编号）\n"
    "  --端口 端口       本机浏览器的调试端口，默认 9222\n"
    "  --记录发布 编号   发布后回写内容记录\n"
    "  --平台 平台       发布到哪个平台\n"
    "  --链接 链接       作品发布后的链接\n"
    "  --项目 项目编号   显式挂到哪个项目（例如 p001）；不写就按内容记录/标题认领\n"
    "  -h, --help        看这份用法说明\n"
    "\n"
    "官方 CLI（douyin-open-cli）现在只有授权与作品读取，没有发布命令；三平台都走浏览器辅助。\n"
)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """自动发布脚本的参数；写错参数时的提示也是中文的。"""
    from .usage import Parser

    parser = Parser(prog="python3 fabu.py", usage_text=USAGE, entry="python3 fabu.py")
    parser.add_argument("--能力", dest="capability", action="store_true", help="看能力矩阵")
    parser.add_argument("--打开", dest="open_platform", metavar="平台", default="", help="浏览器辅助发布")
    parser.add_argument("--视频", dest="video", metavar="路径", default="", help="成片文件")
    parser.add_argument("--文案", dest="copy", metavar="路径", default="", help="发布文案文件")
    parser.add_argument("--记录", dest="record", metavar="编号", default="", help="内容记录编号")
    parser.add_argument("--端口", dest="port", type=int, default=9222, help="本机浏览器调试端口")
    parser.add_argument("--记录发布", dest="publish_record", metavar="编号", default="", help="发布后回写")
    parser.add_argument("--平台", dest="platform", metavar="平台", default="", help="发布到哪个平台")
    parser.add_argument("--链接", dest="link", metavar="链接", default="", help="作品发布后的链接")
    parser.add_argument("--项目", dest="project", metavar="项目编号", default="", help="显式挂到哪个项目（例如 p001）")
    args = parser.parse_args(argv)
    if args.publish_record and args.open_platform:
        parser.error("--打开 与 --记录发布 一次只能给一个：先打开填表，会员点了发布之后再回写。")
    if args.publish_record and not args.platform:
        parser.error("--记录发布 要带上 --平台 抖音 / 小红书 / 视频号。")
    if args.open_platform and not (args.video and args.copy):
        parser.error("--打开 要同时给 --视频 成片路径与 --文案 文案文件。")
    return args


def _run_open(args: argparse.Namespace) -> str:
    """--打开：读文案、开浏览器、填表，返回给会员看的话。"""
    key = platform_key(args.open_platform)
    params = read_params(args.copy, key)
    video = Path(args.video).expanduser()
    if not video.is_file():
        raise FabuError(f"找不到要发布的视频文件：{show(video)}。先确认成片路径，再运行一次。")
    notes = param_notes(params)
    report = open_and_fill(params, video, port=args.port)
    lines = [fill_guidance(report)]
    if notes:
        lines += ["", "填表前的提醒：", *[f"  - {note}" for note in notes]]
    return "\n".join(lines)


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """自动发布的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    del repo, skill  # 启动脚本已经找回仓库与 skill 目录；能力矩阵与文案来源不依赖它们
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if args.publish_record:
            said = record_publish(home, args.publish_record, args.platform, args.link, str(args.project or ""))
        elif args.open_platform:
            said = _run_open(args)
        else:
            said = brief()
    except FabuError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, shipin.ShipinError, xiangmu.XiangmuError, OSError) as error:
        print(f"问题：读写大脑或文件时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不甩 traceback
        print(f"问题：自动发布出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0


def main(home: Path | None = None, argv: Sequence[str] | None = None) -> int:
    """给测试与直接调用用的入口：默认读真实家目录与命令行参数。"""
    return run(Path.cwd(), Path.cwd(), home or Path.home(), list(argv if argv is not None else sys.argv[1:]))


__all__ = [
    "CLI_NAME",
    "Capability",
    "FabuError",
    "FillParams",
    "FillReport",
    "PLATFORMS",
    "UPLOAD_PAGES",
    "capability",
    "capability_lines",
    "fill_form",
    "fill_guidance",
    "help_mentions_publish",
    "main",
    "open_and_fill",
    "param_notes",
    "params_from_copy",
    "platform_key",
    "read_params",
    "record_publish",
    "run",
    "upload_url",
]


if __name__ == "__main__":
    raise SystemExit(main())
