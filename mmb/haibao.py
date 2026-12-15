"""海报：为活动与嘉宾做宣传海报——3:4 竖版 1080×1440，人物是主角，统一系列版式。

同一个 skill（``mmb-haibao``）管两种海报：

- ``嘉宾``：一位嘉宾一张。人物照片在上半版，姓名是主要视觉层级，下面是角色抬头、2–3 项硬成绩
  与一句话观点。
- ``活动``：一张活动总海报。活动标题是主要视觉层级，下面是时间、地点与嘉宾阵容；可以带一张人物
  照片，也可以纯排版（纯字版）。

字永远是程序排的：人物帧/照片当底图，HTML/CSS 排版，无头浏览器截成 PNG。不用生图模型——
字不会画错，会员的人脸不出本机。**排版源文件（HTML/CSS）随交付物一起保存**，改文案用 ``rewrite``
重渲染，不重新取帧；旧的一版一个字节不动。

- ``frames <视频>``：ffmpeg 抽候选帧（镜头切换点 + 均匀采样），拼一张联系单。**挑帧是 agent 的活**：
  海报取景更偏肖像——头部完整、留出文字区但不压脸。
- ``render``：照挑好的帧（或者会员直接给的照片）出海报，写成交付物「海报页」。
- ``rewrite``：照海报页里记着的那张照片与版式重出一版，不重新取帧。

原始素材只读；过程文件不进交付。排版与出图都在本机完成。只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path
from string import Template
from typing import Any

from . import atomic, brain, deliverable, jianji, theme
from .links import show
from .zhuizigao import Name, Risk, account_tables, spans

SKILL = "mmb-haibao"

# 这一类交付物的名字：工作台按它分菜单。
TYPE = "海报页"
ENTRY = "index.html"

# 海报页目录里随页带的东西：出好的 PNG、取帧/照片的原图、可编辑的排版源文件。
POSTER = "海报.png"
PHOTO = "照片.jpg"
SOURCE = "源.html"

# 两张海报：嘉宾与活动。
GUEST, ACTIVITY = "嘉宾", "活动"
KINDS = (GUEST, ACTIVITY)

# 海报工程里的文件（过程文件，不进交付）。
CANDIDATES_FILE = "candidates.json"
FRAMES_DIR = "frames"
SHEET_FILE = "联系单.jpg"
OUTPUT_DIR = "出图"
CHECK_DIR = "检查"
CHECK_FILE = "检查.png"

# 版式：人物在上、文字在下；活动海报没照片时用纯字版。系列一致，所以只认这两个。
PHOTO_LAYOUT, TEXT_LAYOUT = "下图", "纯字"
GUEST_LAYOUTS = (PHOTO_LAYOUT,)
ACTIVITY_LAYOUTS = (PHOTO_LAYOUT, TEXT_LAYOUT)

# 抽帧：与封面同一套参数（海报取景更偏肖像，挑帧时看得更严）。
SCENE_THRESHOLD = 0.3
SCENE_SETTLE = 0.12
UNIFORM_SAMPLES = 9
CANDIDATE_MAX = 12
CANDIDATE_GAP = 0.75

# 主标题/姓名怎么排：最多几行、缩到基准字号的几成就不缩了、缩成一行时最小缩到几成。
MAX_LINES = 3
MIN_SCALE = 0.5
ONE_LINE_SCALE = 0.62


class PosterError(Exception):
    """这一趟海报做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- 统一系列：所有海报共用同一套画布、边距、品牌位、配色与字号 ----


@dataclass(frozen=True)
class Series:
    """一整套海报的版式语言：固定画布、边距、面板高度、字号与配色。

    嘉宾不同、活动不同，这一套不变——看起来才是一个系列。产品负责人要改风格，改这里的一处。
    """

    name: str
    width: int
    height: int
    ratio: str
    margin_x: int
    top: int
    bottom: int
    photo_h: int
    panel_h: int
    name_size: int
    activity_size: int
    role_size: int
    fact_size: int
    quote_size: int
    meta_size: int
    brand_size: int
    ink: str
    panel: str
    paper: str
    accent: str
    muted: str

    @property
    def size(self) -> str:
        return f"{self.width}×{self.height}"

    @property
    def safe_width(self) -> int:
        return self.width - 2 * self.margin_x


SERIES = Series(
    name="mmb-haibao-系列一",
    width=1080,
    height=1440,
    ratio="3:4",
    margin_x=72,
    top=56,
    bottom=44,
    photo_h=780,
    panel_h=660,
    name_size=104,
    activity_size=88,
    role_size=34,
    fact_size=34,
    quote_size=30,
    meta_size=26,
    brand_size=26,
    ink="#141210",
    panel="#1c1815",
    paper="#f3ede2",
    accent="#e4572e",
    muted="#b9aea0",
)

# 排版用的字体：思源黑体 / Noto Sans CJK 在前，找不到就落到各系统自带的中文字体。字体文件不随包分发。
FONT_STACK = (
    '"Noto Sans CJK SC","Source Han Sans SC","Source Han Sans CN","思源黑体",'
    '"PingFang SC","Hiragino Sans GB","Microsoft YaHei","WenQuanYi Micro Hei","Droid Sans Fallback",sans-serif'
)


# ---- 文字怎么量、怎么断行（汉字一个字占一个字宽，字母数字窄一些） ----

# 这些不落在一行的开头（跟着上一行走），那些不留在一行的末尾（带到下一行去）。
NO_START = "，。、；：？！）」』》】〉”’…%,.!?:;)"
NO_END = "（「『《【〈“‘("


def _em(char: str) -> float:
    """一个字占几个字宽：汉字与全角符号是 1，字母、数字窄一些。估得偏宽一点，宁可早断行、不溢出。"""
    code = ord(char)
    if code >= 0x2E80:
        return 1.0
    if char == " " or char in ".,:;!|'`":
        return 0.3
    if char in "iljI[](){}-/1":
        return 0.38
    if char.isdigit() or char.isupper():
        return 0.64
    if char.isalpha():
        return 0.56
    return 0.6


def text_width(text: str, size: int, bold: int | None = None) -> int:
    """一行字排出来大概多宽：字宽之和，加上字重多出来的那一点。bold 不写就按字号的 5% 算。"""
    thick = max(4, round(size * 0.05)) if bold is None else bold
    return round(sum(_em(char) for char in text) * size) + thick


def _wrap(text: str, size: int, width: int) -> list[str]:
    """按宽度把一行字断成几行：标点不落行首、括号不留行尾，末行只剩一个字时从前一行匀一个过来。"""
    lines: list[str] = []
    current = ""
    for char in text:
        if not current or text_width(current + char, size) <= width:
            current += char
        elif char in NO_START:
            lines.append(current + char)  # 标点跟着上一行走
            current = ""
        elif len(current) > 1 and current[-1] in NO_END:
            lines.append(current[:-1])  # 左括号带到下一行去
            current = current[-1] + char
        else:
            lines.append(current)
            current = char
    if current:
        lines.append(current)
    if len(lines) >= 2 and len(lines[-1]) == 1 and len(lines[-2]) > 2:
        lines[-1] = lines[-2][-1] + lines[-1]
        lines[-2] = lines[-2][:-1]
    return lines


def fit_title(title: str, width: int, base: int) -> tuple[list[str], int]:
    """主标题/姓名怎么排：返回（每一行的字，字号）。

    写了竖线（|）就照着断；没写时——基准字号一行放得下就一行；缩到六成多还能放一行就缩成一行；
    再长就按基准字号断行，超过三行再一点点缩小。无论怎么排，每一行都不超出给它的宽度。
    """
    text = " ".join(title.split())
    if not text:
        return [], base
    given = [line.strip() for line in text.split("|") if line.strip()]
    if len(given) > 1:
        size = base
        while size > round(base * MIN_SCALE) and any(text_width(line, size) > width for line in given):
            size -= 2
        return [piece for line in given for piece in (_wrap(line, size, width) if text_width(line, size) > width else [line])], size
    if text_width(text, base) <= width:
        return [text], base
    size = round(base * ONE_LINE_SCALE)
    while size < base and text_width(text, size + 2) <= width:
        size += 2
    if text_width(text, size) <= width:
        return [text], size
    size = base
    lines = _wrap(text, size, width)
    while len(lines) > MAX_LINES and size > round(base * MIN_SCALE):
        size -= 4
        lines = _wrap(text, size, width)
    return lines, size


def fit_block(text: str, width: int, base: int, max_lines: int, min_scale: float = 0.8) -> tuple[list[str], int]:
    """一段话怎么排：先按基准字号断行；超过 max_lines 就一点点缩小，缩到 min_scale 为止。"""
    text = " ".join(text.split())
    if not text:
        return [], base
    size = base
    while size > round(base * min_scale):
        lines = _wrap(text, size, width)
        if len(lines) <= max_lines:
            return lines, size
        size -= 2
    return _wrap(text, round(base * min_scale), width), round(base * min_scale)


def num(seconds: float) -> str:
    """秒数写成 12.3 的样子（最多三位小数，尾零去掉）。"""
    text = f"{seconds:.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


# ---- 环境：ffmpeg、浏览器、中文字体 ----

BROWSER_NAMES = ("google-chrome", "google-chrome-stable", "chrome", "chromium", "chromium-browser", "microsoft-edge", "microsoft-edge-stable", "msedge")
LINUX_BROWSERS = (
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/microsoft-edge",
    "/usr/bin/microsoft-edge-stable",
    "/snap/bin/chromium",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def find_browser() -> Path | None:
    """能用来出图的浏览器：按系统先找 Chrome，再找 Edge（Windows 自带的就行），都没有再看 PATH 上有没有。"""
    candidates: list[Path] = []
    if sys.platform == "darwin":
        candidates += [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path.home() / "Applications" / "Google Chrome.app" / "Contents" / "MacOS" / "Google Chrome",
        ]
    elif sys.platform == "win32":
        for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            root = os.environ.get(variable)
            if root:
                candidates += [
                    Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe",
                    Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                ]
    else:
        candidates += [Path(place) for place in LINUX_BROWSERS]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    for name in BROWSER_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def browser_advice() -> str:
    return "\n".join(
        [
            "这台机器上没找到能用来出图的浏览器（Chrome 或 Edge）。装一个，再把 AI 软件关了重开，然后重新运行刚才的命令：",
            "  Windows：一般自带 Microsoft Edge（在开始菜单搜 Edge 就能找到），不用另装；没有就从微软官网下载 Edge，或者装 Google Chrome。",
            "  macOS：装 Google Chrome（https://www.google.com/chrome/），拖进「应用程序」文件夹。",
            "  Ubuntu / Debian：sudo apt install chromium（或先从 Google 装一次 google-chrome-stable）。",
            "MMB 只用它把排好版的一页截成图片，打开的只是你自己电脑上的一页，不上网。",
        ]
    )


def font_advice() -> str:
    return "\n".join(
        [
            "这台机器上没找到中文字体，海报的字会显示成一个个方框。装一个（思源黑体 / Noto Sans CJK，免费，可以随便用）：",
            "  Ubuntu / Debian：sudo apt install fonts-noto-cjk（下载约 60 MB，装进系统的字体目录 /usr/share/fonts/）。",
            "  其他 Linux：自己下载 Noto Sans CJK SC 或者思源黑体 SC（Source Han Sans SC，单个字重约 8–9 MB），"
            "放进 ~/.local/share/fonts/（只给自己用）或 /usr/share/fonts/（这台电脑谁都用），再运行 fc-cache -f 刷新。",
            "  macOS：一般自带苹方，不用装。",
            "  Windows：一般自带微软雅黑，不用装。",
            "可以让 AI 直接帮你下载安装；装到系统字体目录或只给自己的字体目录都行。",
        ]
    )


def ffmpeg_advice(missing: list[str]) -> str:
    return "\n".join(
        [
            f"这台机器上还没有 {' 和 '.join(missing)}（从视频里取帧要用的程序）。它不随 MMB 一起装，按你的系统装一下：",
            "  Ubuntu / Debian：sudo apt update && sudo apt install ffmpeg",
            "  macOS：先装 Homebrew（https://brew.sh），再 brew install ffmpeg",
            "  Windows：winget install ffmpeg；装完把 AI 软件关了重开，让它找得到。",
            "装完再运行一次刚才的命令。",
        ]
    )


def require_ffmpeg() -> None:
    missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]
    if missing:
        raise PosterError(ffmpeg_advice(missing))


LABEL_FONTS = {
    "darwin": ["/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc"],
    "win32": ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf"],
}
LABEL_FONTS_LINUX = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
]

CJK_FILE = re.compile(r"notosanscjk|notoserifcjk|sourcehan|wqy|wenquanyi|droidsansfallback|sarasa", re.IGNORECASE)
FONT_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts", "~/.local/share/fonts", "~/.fonts")
MAC_FONTS = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/CorePingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
)


def find_cjk_font() -> str | None:
    """这台机器上有没有能写中文的字体：有就说叫什么，没有返回 None。只找，不装、不下载。"""
    if sys.platform == "win32":
        if Path(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "msyh.ttc").is_file():
            return "微软雅黑（系统自带）"
    elif sys.platform == "darwin":
        if any(Path(place).is_file() for place in MAC_FONTS):
            return "苹方（系统自带）"
    else:
        found = shutil.which("fc-list")
        if found:
            try:
                done = subprocess.run([found, ":lang=zh", "family"], capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=20)
            except (OSError, subprocess.SubprocessError):
                done = None
            families = sorted({name.strip() for line in (done.stdout if done else "").splitlines() for name in line.split(",") if name.strip()})
            if families:
                return next((name for name in families if "CJK SC" in name or "Han Sans" in name), families[0])
        for folder in FONT_DIRS:
            root = Path(folder).expanduser()
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*")):
                if path.is_file() and CJK_FILE.search(path.name):
                    return path.stem
    return None


def environment() -> list[str]:
    """环境检查的几行：每一项在不在、缺了怎么办（细节在各命令的报错里）。"""
    lines: list[str] = []
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg and ffprobe:
        lines.append(f"  - ffmpeg / ffprobe：在（{jianji.ffmpeg_version()}）")
    else:
        missing = [name for name, found in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not found]
        lines.append(f"  - {' 和 '.join(missing)}：没有。" + ffmpeg_advice(missing).split("\n", 1)[1])
    browser = find_browser()
    lines.append(f"  - 浏览器（出图用）：在（{browser.name}）" if browser else "  - 浏览器（出图用）：没有。" + browser_advice().split("\n", 1)[1])
    font = find_cjk_font()
    lines.append(f"  - 中文字体：在（{font}）" if font else "  - 中文字体：没有。" + font_advice().split("\n", 1)[1])
    return lines


def browser_or_die() -> Path:
    """出图要的浏览器：没有就用中文说清怎么装，不往后走。"""
    browser = find_browser()
    if browser is None:
        raise PosterError("出图没做成。" + browser_advice())
    return browser


# ---- 账号档案里跟海报有关的口径 ----


@dataclass(frozen=True)
class Policy:
    """账号档案里跟海报有关的口径：品牌名、专名表与禁用词。"""

    brand: str
    names: tuple[Name, ...]
    banned: tuple[Risk, ...]


def read_policy(root: Path) -> Policy:
    """从账号档案读海报口径；没写的用默认值。"""
    account = root / brain.ACCOUNT_PAGE
    brand = (brain.read_field(account, "品牌名") or "").strip()
    names, banned = account_tables(root)
    return Policy(brand, tuple(names), tuple(banned))


def copy_problems(texts: Sequence[str], policy: Policy) -> list[str]:
    """文案里照账号档案不该出现的写法：专名写错了、带了会员自己禁的词。会员坚持就照写（--照写）。"""
    joined = " ".join(texts)
    problems: list[str] = []
    for name in policy.names:
        problems += [f"「{wrong}」写错了，正确写法是「{name.right}」（账号档案的专名表）。" for wrong in name.wrong if wrong in joined]
    for risk in policy.banned:
        if spans(joined, risk.word, risk.except_for):
            problems.append(f"「{risk.word}」不能用：{risk.group}（会员自己在账号档案里禁的）。")
    return problems


def brand_problem(brand: str, policy: Policy) -> str:
    """海报上的品牌名要跟账号档案一致（历史错误：Jack 的账号上写了「野蛮姐」）。没写品牌就不管。"""
    if brand and policy.brand and brand != policy.brand:
        return f"海报上的品牌名要跟账号档案一致：档案里写的是「{policy.brand}」，这里是「{brand}」。"
    return ""


def guard_copy(texts: Sequence[str], policy: Policy, force: bool, brand: str = "") -> None:
    """文案里照账号档案不该出现的写法（专名错写、会员自己禁的词、品牌写错）：拦下来，除非会员坚持（--照写）。"""
    problems = copy_problems(texts, policy)
    wrong_brand = brand_problem(brand, policy)
    if wrong_brand:
        problems.append(wrong_brand)
    if problems and not force:
        raise PosterError("文案有问题，没有出图：\n" + "\n".join(f"  - {problem}" for problem in problems) + "\n会员坚持要这样写（他给的字以他为准），加 --照写。")


def name_note(name: str) -> str:
    """姓名不在 2–6 字里时的一句提醒（会员给的字照出，只提醒）。"""
    count = len(name.replace("|", "").replace(" ", ""))
    if 2 <= count <= 6:
        return ""
    return f"姓名「{name}」数出来是 {count} 个字，不在 2–6 字里：手机上可能挤或小。会员给的字照出，这是提醒。"


def activity_note(title: str) -> str:
    """活动标题不在 6–16 字里时的一句提醒。"""
    count = len(title.replace("|", "").replace(" ", ""))
    if 6 <= count <= 16:
        return ""
    return f"活动标题「{title}」数出来是 {count} 个字，不在 6–16 字里：缩略图上要么小得看不清、要么挤成好几行。会员给的字照出，这是提醒。"


def item_notes(items: Sequence[str], label: str, limit: int) -> list[str]:
    return [f"{label}第 {index} 条「{item}」超过了 {limit} 个字，手机缩略图上会挤。" for index, item in enumerate(items, start=1) if len(item) > limit]


def fact_note(facts: Sequence[str]) -> str:
    """嘉宾海报建议 2–3 项硬成绩；不在这个数里只提醒，会员给的字照出。"""
    if 2 <= len(facts) <= 3:
        return ""
    return f"硬成绩有 {len(facts)} 项；嘉宾海报建议 2–3 项。会员给的字照出，这是提醒。"


# ---- 一张海报的页面：照片 → 统一系列的文字面板 ----


@dataclass(frozen=True)
class Copy:
    """一张海报上要排的字，和排法。"""

    kind: str
    name: str
    role: str = ""
    point: str = ""
    facts: tuple[str, ...] = ()
    activity: str = ""
    subtitle: str = ""
    date: str = ""
    place: str = ""
    lineup: tuple[str, ...] = ()
    brand: str = ""
    focus: str = "50% 0%"
    layout: str = ""


@dataclass(frozen=True)
class Laid:
    """排好的一张海报：这一页的 HTML，和清单里要记的几样。"""

    html: str
    lines: tuple[str, ...]
    size: int
    layout: str
    focus: str


LAYOUT_CSS = Template(
    """html,body{margin:0;width:${W}px;height:${H}px;overflow:hidden;background:${INK}}
*{box-sizing:border-box}
.poster{position:relative;width:${W}px;height:${H}px;overflow:hidden;font-family:${FONT};background:${INK}}
.photo{position:absolute;left:0;top:0;width:100%;height:${PHOTO_H}px;object-fit:cover;object-position:${FOCUS}}
.fade{position:absolute;left:0;top:${FADE_TOP}px;width:100%;height:${FADE_H}px;background:linear-gradient(180deg,rgba(20,18,16,0),${INK})}
.mark{position:absolute;right:-190px;top:-190px;width:560px;height:560px;border:64px solid ${ACCENT};border-radius:50%;opacity:.22}
.plate{position:absolute;top:${TOP}px;left:${LEFT}px;background:${PAPER};color:${INK};font-size:${BRAND}px;font-weight:700;letter-spacing:2px;padding:10px 18px;border-radius:2px}
.event{position:absolute;top:${TOP}px;right:${LEFT}px;background:${INK};color:${PAPER};font-size:${EVENT}px;font-weight:700;padding:10px 18px;border-radius:2px;opacity:.92}
.panel{position:absolute;left:0;bottom:0;width:100%;height:${PANEL_H}px;background:${PANEL};border-top:6px solid ${ACCENT};padding:${PAD_T}px ${LEFT}px ${PAD_B}px;display:flex;flex-direction:column}
.poster.text .panel{top:0;height:100%;border-top:none;background:transparent;justify-content:center;padding:110px ${LEFT}px}
.kicker{color:${ACCENT};font-size:${ROLE}px;font-weight:700;letter-spacing:5px;margin-bottom:10px}
.role{color:${ACCENT};font-size:${ROLE}px;font-weight:700;margin-bottom:12px}
.name{color:${PAPER};font-weight:800;line-height:1.06;margin:0 0 18px;white-space:nowrap}
.rule{width:120px;height:6px;background:${ACCENT};margin:0 0 22px}
.facts{list-style:none;margin:0;padding:0}
.facts li{position:relative;padding-left:30px;color:${PAPER};font-size:${FACT}px;line-height:1.4;margin:0 0 12px}
.facts li:before{content:"";position:absolute;left:0;top:16px;width:14px;height:14px;background:${ACCENT}}
.quote{color:${MUTED};font-size:${QUOTE}px;line-height:1.45;margin:6px 0 0;font-weight:600}
.meta{color:${MUTED};font-size:${META}px;letter-spacing:1px;margin:12px 0 0}
.meta.bottom{margin-top:auto}
.meta b{color:${PAPER}}
.lineup{list-style:none;margin:18px 0 0;padding:0}
.lineup li{position:relative;color:${PAPER};font-size:${FACT}px;line-height:1.4;margin:0 0 10px;padding-left:28px}
.lineup li:before{content:"";position:absolute;left:0;top:15px;width:13px;height:13px;background:${ACCENT}}
.lineup b{font-weight:800}
"""
)


def _aligned(lines: Sequence[str]) -> str:
    """几行姓名/标题：用 <br> 断行，字号由 fit_title 算好，不会出安全区。"""
    return "<br>".join(escape(line) for line in lines)


def lay_out(copy: Copy, series: Series, photo_url: str, has_photo: bool) -> Laid:
    """把一张海报的字排到画布上，返回这一页的 HTML。会员与 agent 写的每一个字都转义过。"""
    guest = copy.kind == GUEST
    layout = copy.layout or (PHOTO_LAYOUT if has_photo else TEXT_LAYOUT)
    if guest and not has_photo:
        raise PosterError("嘉宾海报要有人物照片：从工程里取一帧（--帧 N），或者用 --照片 直接给一张。")
    if guest and layout != PHOTO_LAYOUT:
        raise PosterError(f"嘉宾海报只有「{PHOTO_LAYOUT}」这一种版式（人物在上、文字在下）；现在是「{layout}」。")
    if not guest and layout not in ACTIVITY_LAYOUTS:
        raise PosterError(f"活动海报可以写：{'、'.join(ACTIVITY_LAYOUTS)}；现在是「{layout}」。")
    if not guest and layout == TEXT_LAYOUT and has_photo:
        raise PosterError(f"「{TEXT_LAYOUT}」是不带照片的排版；要带照片就用「{PHOTO_LAYOUT}」（默认）。")
    if not guest and layout == PHOTO_LAYOUT and not has_photo:
        raise PosterError(f"「{PHOTO_LAYOUT}」要有人物照片；没有照片就用「{TEXT_LAYOUT}」（默认）。")
    base = series.name_size if guest else series.activity_size
    lines, size = fit_title(copy.name, series.safe_width, base)
    if not lines:
        raise PosterError("海报的主标题/姓名是空的。给一句话（嘉宾姓名或活动标题）。")

    blocks: list[str] = []
    if guest:
        blocks.append(f'<div class="name" style="font-size:{size}px">{_aligned(lines)}</div>')
        if copy.role:
            blocks.append(f'<div class="role">{escape(copy.role)}</div>')
        blocks.append('<div class="rule"></div>')
        if copy.facts:
            blocks.append('<ul class="facts">' + "".join(f"<li>{escape(item)}</li>" for item in copy.facts) + "</ul>")
        if copy.point:
            point, point_size = fit_block(f"「{copy.point}」", series.safe_width, series.quote_size, 2)
            blocks.append(f'<div class="quote" style="font-size:{point_size}px">{"<br>".join(escape(line) for line in point)}</div>')
        meta = " · ".join(part for part in (f"<b>{escape(copy.date)}</b>" if copy.date else "", escape(copy.place) if copy.place else "") if part)
        blocks.append(f'<div class="meta bottom">{meta}</div>' if meta else '<div class="meta bottom"></div>')
    else:
        blocks.append('<div class="kicker">活动</div>')
        blocks.append(f'<div class="name" style="font-size:{size}px">{_aligned(lines)}</div>')
        if copy.subtitle:
            blocks.append(f'<div class="role">{escape(copy.subtitle)}</div>')
        meta = " · ".join(part for part in (f"<b>{escape(copy.date)}</b>" if copy.date else "", escape(copy.place) if copy.place else "") if part)
        if meta:
            blocks.append(f'<div class="meta">{meta}</div>')
        if copy.lineup:
            blocks.append('<ul class="lineup">' + "".join(f"<li>{escape(item)}</li>" for item in copy.lineup) + "</ul>")
        if copy.point:
            point, point_size = fit_block(f"「{copy.point}」", series.safe_width, series.quote_size, 2)
            blocks.append(f'<div class="quote" style="font-size:{point_size}px">{"<br>".join(escape(line) for line in point)}</div>')

    photo = f'<img class="photo" src="{escape(photo_url, quote=True)}" alt="">' if has_photo else ""
    fade = f'<div class="fade"></div>' if has_photo else '<div class="mark"></div>'
    plate = f'<div class="plate">{escape(copy.brand)}</div>' if copy.brand else ""
    event = f'<div class="event">{escape(copy.activity)}</div>' if copy.activity and copy.activity != copy.name else ""
    values: dict[str, object] = {
        "W": series.width,
        "H": series.height,
        "FONT": FONT_STACK,
        "INK": series.ink,
        "PANEL": series.panel,
        "PAPER": series.paper,
        "ACCENT": series.accent,
        "MUTED": series.muted,
        "PHOTO_H": series.photo_h,
        "FOCUS": copy.focus,
        "FADE_TOP": series.photo_h - 120,
        "FADE_H": 160,
        "TOP": series.top,
        "LEFT": series.margin_x,
        "BRAND": series.brand_size,
        "EVENT": round(series.brand_size * 0.92),
        "PANEL_H": series.panel_h,
        "PAD_T": 46,
        "PAD_B": series.bottom,
        "ROLE": series.role_size,
        "FACT": series.fact_size,
        "QUOTE": series.quote_size,
        "META": series.meta_size,
    }
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>海报</title>
<style>
{LAYOUT_CSS.substitute(values)}
</style>
</head>
<body>
<div class="poster{' text' if not has_photo else ''}">
{photo}
{fade}
{plate}
{event}
<div class="panel">
{chr(10).join(blocks)}
</div>
</div>
</body>
</html>
"""
    return Laid(html, tuple(lines), size, layout, copy.focus)


# ---- 出图：无头浏览器把一页截成 PNG ----

# 浏览器启动参数：不碰会员自己的浏览器配置（用一次性的临时配置），不联网（域名解析全部封死），只开本机上的一页。
BROWSER_FLAGS = (
    "--hide-scrollbars",
    "--force-device-scale-factor=1",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--disable-extensions",
    "--metrics-recording-only",
    "--no-pings",
    "--host-resolver-rules=MAP * ~NOTFOUND",
)


def browser_env() -> dict[str, str]:
    """起浏览器时用的环境变量：去掉代理设置——出图只开本机上的一页，不走任何代理。"""
    return {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}


def png_size(path: Path) -> tuple[int, int]:
    """读 PNG 的文件头量尺寸。不是 PNG 就抛 PosterError。"""
    try:
        head = path.read_bytes()[:24]
    except OSError as error:
        raise PosterError(f"读不出 {show(path)}（{error.strerror or error}）。") from error
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        raise PosterError(f"{path.name} 不是一张 PNG 图片。")
    return struct.unpack(">II", head[16:24])


def screenshot(browser: Path, page: Path, out: Path, width: int, height: int, work: Path) -> None:
    """用无头浏览器把 page 这一页截成 out（宽×高，一个像素不差）。

    先用新的无头模式；截不成或者尺寸不对，换旧的写法再试一次（老一点的 Chrome、Edge，或者不允许沙箱的机器）。
    浏览器用一次性的临时配置，不碰会员自己的；域名解析封死，它连不出去。
    """
    profile = work / ".browser-profile"
    env = browser_env()
    attempts = (
        ["--headless=new", *BROWSER_FLAGS],
        ["--headless", "--no-sandbox", *BROWSER_FLAGS],
    )
    said = ""
    for flags in attempts:
        shutil.rmtree(profile, ignore_errors=True)
        command = [str(browser), *flags, f"--window-size={width},{height}", f"--screenshot={out}", f"--user-data-dir={profile}", page.resolve().as_uri()]
        try:
            done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=120, env=env)
        except subprocess.TimeoutExpired:
            said = "浏览器过了两分钟还没出图"
            continue
        except OSError as error:
            raise PosterError(f"出图没做成：浏览器启动不了（{error.strerror or error}）。运行 env 看一眼浏览器在不在。") from error
        shutil.rmtree(profile, ignore_errors=True)
        if out.is_file():
            try:
                got = png_size(out)
            except PosterError as error:
                said = str(error)
                out.unlink(missing_ok=True)
                continue
            if got == (width, height):
                return
            said = f"浏览器截出来的图是 {got[0]}×{got[1]}，要的是 {width}×{height}"
            out.unlink(missing_ok=True)
        else:
            tail = [line.strip() for line in (done.stderr or "").splitlines() if line.strip() and "dbus" not in line.lower()][-3:]
            said = "；".join(tail) or f"浏览器什么也没说就退出了（退出码 {done.returncode}）"
    raise PosterError(f"出图没做成（{said}）。运行 env 看一眼浏览器在不在、是不是 Chrome 或 Edge；太旧的版本升一下再试。")


def paint(browser: Path, series: Series, copy: Copy, photo: bytes | None, stem: str, work: Path) -> tuple[Path, Path, Laid]:
    """排一张海报并截成 PNG：排好的页面、取帧/照片的原图与 PNG 都留在 work（想手改样式，改的就是那个页面）。"""
    has_photo = photo is not None
    if photo is not None:
        atomic.write(work / PHOTO, photo)
    laid = lay_out(copy, series, PHOTO, has_photo)
    page = work / SOURCE
    atomic.write(page, laid.html.encode("utf-8"))
    png = work / f"{stem}.png"
    screenshot(browser, page, png, series.width, series.height, work)
    return png, page, laid


# ---- 工程：候选帧与联系单 ----


def default_project(video: Path) -> Path:
    """海报工程默认放在视频旁边（<名字>_海报/）；在交付物目录里时放到 ~/.mmb/haibao-work/ 下。"""
    home = Path.home()
    try:
        inside = deliverable.folder(home).resolve() in video.parent.resolve().parents
    except OSError:
        inside = False
    if not inside:
        return video.parent / f"{video.stem}_海报"
    digest = hashlib.sha1(str(video).encode("utf-8")).hexdigest()[:8]
    return home / ".mmb" / "haibao-work" / f"{video.stem}-{digest}"


def require_project(given: str) -> Path:
    """海报工程：有 candidates.json 才算。"""
    folder = Path(given).expanduser()
    if not (folder / CANDIDATES_FILE).is_file():
        raise PosterError(f"{given} 还不是一个海报工程（里面没有 {CANDIDATES_FILE}）。先给视频抽候选帧：\n  {entry_name()} frames <视频>")
    return folder


def load_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise PosterError(f"找不到 {path.name}（{what}）。照工序来：上一步没做。") from error
    except ValueError as error:
        raise PosterError(f"{path.name} 不是合法的 JSON（{error}）。它被改坏了——照工序把这一步重跑。") from error


def save_json(path: Path, data: Any) -> None:
    atomic.write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def probe(video: Path) -> jianji.Probe:
    """量一条视频：时长、尺寸、方向。海报只取画面，视频有没有声音都不要紧。"""
    try:
        return jianji.probe_video(video, need_sound=False)
    except jianji.EditError as error:
        raise PosterError(f"这条视频量不出来：{error}") from error


def scene_times(video: Path) -> list[float]:
    """视频里镜头切换的时间（先缩小了再算，快）。算不出来就当没有切换，靠均匀采样。"""
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(video), "-vf", f"scale=320:-2,select='gt(scene,{SCENE_THRESHOLD})',showinfo", "-an", "-f", "null", "-"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        return []
    return sorted({round(float(found), 3) for found in re.findall(r"pts_time: ([\d.]+)", done.stderr or "")})


def candidate_times(duration: float, scenes: Sequence[float]) -> list[tuple[float, str]]:
    """候选帧取在哪几处：每个镜头切换点之后一点，加上均匀采样的几处；离得太近的合并，最多留 CANDIDATE_MAX 张。"""
    picks: list[tuple[float, str]] = [(max(0.0, min(at + SCENE_SETTLE, duration - 0.05)), "场景切换") for at in scenes]
    step = duration / UNIFORM_SAMPLES
    picks += [(round((index + 0.5) * step, 3), "均匀采样") for index in range(UNIFORM_SAMPLES)]
    picks.sort()
    kept: list[tuple[float, str]] = []
    for at, kind in picks:
        if kept and at - kept[-1][0] < CANDIDATE_GAP:
            if kind == "场景切换" and kept[-1][1] == "均匀采样":
                kept[-1] = (at, kind)  # 切换点优先，旁边那张均匀采样的让掉
            continue
        kept.append((at, kind))
    if len(kept) > CANDIDATE_MAX:
        spread = [kept[round(index * (len(kept) - 1) / (CANDIDATE_MAX - 1))] for index in range(CANDIDATE_MAX)]
        kept = list(dict.fromkeys(spread))
    return kept


# 这台机器的 ffmpeg 带不带 drawtext 滤镜。有的打包版（比如 GitHub macOS 运行器上 Homebrew 装的）
# 编进去时没带 libfreetype，drawtext 整个没有——拼联系单不能因此整张失败，退回不写字的纯图片。
_DRAWTEXT_SUPPORTED: bool | None = None


def ffmpeg_has_drawtext() -> bool:
    """ffmpeg 支不支持 drawtext 滤镜：查一次 `ffmpeg -filters`，结果缓存在进程里。"""
    global _DRAWTEXT_SUPPORTED
    if _DRAWTEXT_SUPPORTED is not None:
        return _DRAWTEXT_SUPPORTED
    try:
        done = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        _DRAWTEXT_SUPPORTED = False
        return _DRAWTEXT_SUPPORTED
    _DRAWTEXT_SUPPORTED = done.returncode == 0 and "drawtext" in (done.stdout or "")
    return _DRAWTEXT_SUPPORTED


def label_font() -> str | None:
    for place in [*LABEL_FONTS.get(sys.platform, []), *LABEL_FONTS_LINUX]:
        if Path(place).is_file():
            return place
    return None


def contact_sheet(project: Path, count: int) -> Path:
    """把候选帧拼成一张联系单，每张左上角标着它的编号（从左到右、从上到下）。"""
    columns = 4 if count > 6 else 3
    rows = max(1, math.ceil(count / columns))
    chain = ["scale=360:-2"]
    font = label_font() if ffmpeg_has_drawtext() else None
    if font:
        chain.append(
            "drawtext=fontfile='" + font.replace(":", "\\:") + "'"
            ":text='%{eif\\:n+1\\:d}':x=12:y=12:fontsize=64:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=14"
        )
    chain.append(f"tile={columns}x{rows}:padding=8:margin=8:color=white")
    target = project / SHEET_FILE
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", "1", "-i", str(project / FRAMES_DIR / "%03d.jpg"), "-vf", ",".join(chain), "-frames:v", "1", "-q:v", "3", str(target)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0 or not target.is_file():
        raise PosterError(f"联系单没拼成（ffmpeg 说：{(done.stderr or '').strip()[-200:]}）。单张候选帧都在 {show(project / FRAMES_DIR)} 里，一张一张看也行。")
    return target


def frames(given: str, project_dir: str | None, redo: bool) -> str:
    """给一条视频抽候选帧、拼联系单。原始视频只读；挑帧是 agent 的活。"""
    require_ffmpeg()
    video = Path(given).expanduser()
    if not video.is_file():
        raise PosterError(f"找不到这条视频：{given}。把它的位置原样给我（可以拖拽文件到对话里）。")
    video = video.resolve()
    folder = Path(project_dir).expanduser() if project_dir else default_project(video)
    if (folder / CANDIDATES_FILE).is_file() and not redo:
        raise PosterError(f"这条视频的候选帧已经抽过了（{show(folder)}）。看联系单挑帧就行；确实要重抽（比如视频换了一版），加 --重抽。")
    probed = probe(video)
    if redo:
        shutil.rmtree(folder / FRAMES_DIR, ignore_errors=True)
    picks = candidate_times(probed.duration, scene_times(video))
    (folder / FRAMES_DIR).mkdir(parents=True, exist_ok=True)
    candidates: list[dict[str, Any]] = []
    for at, kind in picks:
        target = folder / FRAMES_DIR / f"{len(candidates) + 1:03d}.jpg"
        done = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{at:.3f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(target)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if done.returncode == 0 and target.is_file():
            candidates.append({"编号": len(candidates) + 1, "时间": round(at, 3), "来源": kind, "文件": f"{FRAMES_DIR}/{target.name}"})
    if not candidates:
        raise PosterError("一张候选帧都没抽出来（ffmpeg 取帧没做成）。看看这条视频是不是坏的。")
    save_json(
        folder / CANDIDATES_FILE,
        {
            "版本": 1,
            "视频": str(video),
            "时长": probed.duration,
            "宽": probed.display_width,
            "高": probed.display_height,
            "方向": probed.orientation,
            "候选": candidates,
            "说明": "联系单上从左到右、从上到下就是第 1 到第 N 张；单张原图在 frames/ 里。挑帧是人（agent）的活：看眼睛、表情、脸和头部。",
        },
    )
    sheet = contact_sheet(folder, len(candidates))
    listed = "、".join(f"{pick['编号']} 号 {num(pick['时间'])} 秒（{pick['来源']}）" for pick in candidates)
    no_labels = "" if ffmpeg_has_drawtext() else "（这台机器的 ffmpeg 不带文字滤镜，联系单没有编号标签，按位置对号即可）"
    return "\n".join(
        [
            f"候选帧抽好了：{show(folder)}（视频只读，没动它）",
            f"  视频：{probed.display_width}×{probed.display_height} {probed.orientation}，{probed.duration:.1f} 秒",
            f"  候选 {len(candidates)} 张；联系单：{show(sheet)}（从左到右、从上到下就是第 1 到第 {len(candidates)} 张；单张原图在 frames/ 里，看不清就单看）{no_labels}",
            f"  位置：{listed}",
            "",
            "接下来是你的活（脚本替不了）：亲眼看联系单，挑帧——",
            "- 海报取景更偏肖像：眼睛睁开、表情自然，**脸和头部完整**（没被画面边裁掉、没转过去、没糊）；闭眼的、说到一半咧嘴的不要。",
            "- 人物要在画面里占得够大（海报上半版是人物，太小会像证据照）；头顶不要贴边，给文字区留出余地但不压脸。",
            "- 记下第几号，交给 render（--帧 N）。也可以直接给一张照片：render --照片 <图片>。",
        ]
    )


# ---- 照片尺寸：直接给的照片不走 ffmpeg，自己读文件头 ----


def image_size(path: Path) -> tuple[int, int]:
    """量一张 PNG/JPEG 的宽高。别的格式让 ffprobe 试试；都不行就说清换一张。"""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise PosterError(f"读不出这张照片 {show(path)}（{error.strerror or error}）。") from error
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                index += 1
                continue
            marker = data[index + 1]
            if marker in (0xD8, 0xD9):
                index += 2
                continue
            length = int.from_bytes(data[index + 2 : index + 4], "big")
            if length < 2:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                height = int.from_bytes(data[index + 5 : index + 7], "big")
                width = int.from_bytes(data[index + 7 : index + 9], "big")
                return width, height
            index += 2 + length
    raise PosterError(f"{path.name} 不是 PNG 或 JPEG 图片。海报的底图要一张 PNG/JPEG 照片；别的格式先转成 JPEG 再给。")


def upscale(photo_w: int, photo_h: int, series: Series) -> float:
    """把这张照片裁成人物区比例之后，要放大几倍才铺得满：大于 1 就是在放大，会软。"""
    ratio = series.width / series.photo_h
    if photo_w <= 0 or photo_h <= 0:
        return 1.0
    if photo_w / photo_h > ratio:
        visible_w, visible_h = photo_h * ratio, float(photo_h)
    else:
        visible_w, visible_h = float(photo_w), photo_w / ratio
    return max(series.width / visible_w, series.photo_h / visible_h)


# ---- render：出海报与海报页 ----


@dataclass(frozen=True)
class Order:
    """这一趟要出什么：哪一种海报、哪张照片/第几号帧、什么字、怎么排。"""

    kind: str
    name: str = ""
    role: str = ""
    point: str = ""
    facts: tuple[str, ...] = ()
    activity: str = ""
    subtitle: str = ""
    date: str = ""
    place: str = ""
    lineup: tuple[str, ...] = ()
    brand: str = ""
    photo: str = ""
    frame: int | None = None
    focus: str = ""
    layout: str = ""
    force: bool = False


def versions_of(home: Path, serial: str) -> list[int]:
    """同一个编号已经出过哪几版。"""
    root = deliverable.folder(home) / SKILL
    found = []
    if root.is_dir():
        for folder in root.glob(f"{serial}-v*"):
            tail = folder.name.split("-v", 1)[1]
            if tail.isdigit():
                found.append(int(tail))
    return sorted(found)


def next_serial(home: Path) -> str:
    """下一份海报页的编号：现有最大的加一，至少从 001 起。"""
    root = deliverable.folder(home) / SKILL
    numbers = []
    if root.is_dir():
        for folder in root.glob("*-v*"):
            head = folder.name.split("-v", 1)[0]
            if head.isdigit():
                numbers.append(int(head))
    return f"{max(numbers, default=0) + 1:03d}"


def page_html(title: str, serial: str, version: int, copy: Copy, lines: Sequence[str], layout: str, entry: Mapping[str, Any]) -> str:
    """海报页：把这一版的海报摆出来（原样、缩略图），底下写清它是怎么来的。自包含；海报图是同一个目录里的文件。"""
    shown = "".join(lines) or copy.name
    kind = copy.kind
    details = [
        f"<b>{kind}海报</b> {SERIES.size}（{SERIES.ratio}）· {escape(layout)}",
        f"姓名/标题：{escape(shown)}",
    ]
    if copy.role:
        details.append(f"抬头：{escape(copy.role)}")
    if copy.facts:
        details.append("硬成绩：" + "；".join(escape(item) for item in copy.facts))
    if copy.lineup:
        details.append("嘉宾阵容：" + "；".join(escape(item) for item in copy.lineup))
    if copy.point:
        details.append(f"观点：{escape(copy.point)}")
    if copy.date or copy.place:
        details.append("时间地点：" + " · ".join(part for part in (copy.date, copy.place) if part))
    frame = entry.get("取帧时间")
    source = str(entry.get("取帧源", ""))
    if not source:
        origin = "纯排版（没有照片）"
    elif isinstance(frame, (int, float)):
        origin = f"取帧 {num(float(frame))} 秒 · 来源：{escape(Path(source).name)}"
    else:
        origin = f"直接用的照片 · 来源：{escape(Path(source).name)}"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{theme.logo_data_uri()}">
<title>{escape(title)}</title>
<style>{theme.css(True)}{PAGE_CSS}</style>
</head>
<body>
<header class="dlv-bar"><div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">
<b>Make Money Buddy</b><em>海报</em></div><div class="spacer"></div>
<span class="meta">第 {version} 版 · {brain.today()}</span></header>
<main class="wrap">
<header class="page-head">
<p class="eyebrow">海报</p>
<h1>{escape(title)}</h1>
<p class="meta">第 {version} 版 · {brain.today()} · {kind}海报 · {SERIES.size}（{SERIES.ratio}）</p>
<p class="meta">海报图已经准备好，发活动、做嘉宾介绍时直接用。想改字：回到对话里说一声，不用从头重做。</p>
</header>
<section class="block">
<h2>这一版的海报</h2>
<figure class="one"><img src="{POSTER}" alt="{escape(title)}"><figcaption>{chr(10).join(details)}<br>{origin}</figcaption></figure>
</section>
<section class="block">
<h2>缩到手机上看</h2>
<div class="tiny">
<div class="s"><img src="{POSTER}" alt=""></div>
<div class="m"><img src="{POSTER}" alt=""></div>
</div>
<p class="meta">左≈消息列表里的小缩略图，右≈信息流半屏。姓名/标题与关键数字要认得出来。</p>
</section>
<section class="notes">
<h2>这张海报是怎么来的</h2>
<ul>
<li><b>字是自动排上去的，不是手画的</b>：人物照片在上半版，统一系列的文字面板在下半版；字号、边距、品牌位与配色跟同系列其他海报一样。</li>
<li><b>文字可编辑</b>：打开<a href="{SOURCE}">排版源稿</a>可以手改样式；要改文案，回对话里说一声，它会用新文案重出一版——不重新取帧，旧的一版一个字节不动。</li>
<li><b>人物是主角</b>：脸和头部完整，文字面板不压脸；手机缩略图上姓名/标题仍然清楚。</li>
</ul>
</section>
</main>
</body>
</html>
"""


PAGE_CSS = """
main.wrap{max-width:1080px;margin:0 auto;padding:30px 32px 64px}
.page-head{margin:0 0 26px}
.page-head .eyebrow{margin:0 0 8px}
h1{margin:4px 0 8px;font-size:clamp(30px,4vw,42px);line-height:1.1}
h2{margin:0 0 14px;font-size:23px;line-height:1.25}
.meta{margin:6px 0 0;color:var(--muted);font-size:13.5px;line-height:1.7}
.block{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);padding:22px 24px;margin:0 0 22px;box-shadow:var(--shadow-hard)}
figure{margin:0}
.one img{display:block;height:600px;width:auto;max-width:100%;background:#141210;border:1.5px solid var(--line-strong);border-radius:12px;box-shadow:var(--shadow-hard)}
figcaption{margin-top:10px;font-size:13.5px;color:var(--muted);max-width:520px;line-height:1.7}
figcaption b{color:var(--ink)}
.tiny{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-start}
.tiny .s,.tiny .m{display:inline-block;vertical-align:bottom}
.tiny img{display:block;width:100%;height:auto;background:#141210;border:1.5px solid var(--line-strong);border-radius:6px;box-shadow:var(--shadow-hard)}
.tiny .s{width:160px}
.tiny .m{width:320px}
.notes{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);padding:22px 24px;box-shadow:var(--shadow-hard)}
.notes ul{margin:0;padding-left:22px}
.notes li{margin:7px 0;line-height:1.75}
.notes b{color:var(--ink)}
@media (max-width:760px){main.wrap{padding:20px 16px 44px}.one img{height:auto;max-height:600px}.block,.notes{padding:18px 16px}}
"""


CHECK_CSS = Template(
    """html,body{margin:0;background:#f6f8fa;font-family:${FONT}}
*{box-sizing:border-box}
.page{position:relative;width:${W}px;height:${H}px}
.cell,.win,.thumbs{position:absolute}
.win{overflow:hidden;background:#141210;outline:2px solid #d0d7de}
.win img{display:block}
.band{position:absolute;background:rgba(255,0,0,.34);border:1px dashed rgba(255,0,0,.8)}
.tag{position:absolute;left:0;bottom:-34px;font-size:20px;line-height:26px;color:#24292f;white-space:nowrap}
.thumbs{white-space:nowrap;font-size:0}
.thumbs img{display:inline-block;vertical-align:top;background:#141210;border:1px solid #d0d7de}
"""
)


def check_page(name: str, series: Series) -> tuple[str, int, int]:
    """自查图：海报按一半大小摆开，安全区之外标红；下面一排是 160/320 像素宽的缩略图。给 agent 亲眼看的，不进交付。"""
    scale = 0.5
    gap, pad, label = 24, 24, 40
    cell_w, cell_h = round(series.width * scale), round(series.height * scale)
    thumb_w, thumb_h = round(320 * series.height / series.width), 320
    width = pad + max(cell_w, 160 + 16 + thumb_w) + pad
    height = pad + cell_h + label + gap + thumb_h + label + pad
    left, top, bottom = round(series.margin_x * scale), round(series.top * scale), round(series.bottom * scale)
    parts = [
        f'<div class="cell" style="left:{pad}px;top:{pad}px;width:{cell_w}px;height:{cell_h}px">'
        f'<div class="win" style="left:0;top:0;width:{cell_w}px;height:{cell_h}px">'
        f'<img src="{escape(name, quote=True)}" style="width:{series.width}px;height:{series.height}px;transform:scale({scale});transform-origin:0 0">'
        f'<i class="band" style="left:0;top:0;right:0;height:{top}px"></i>'
        f'<i class="band" style="left:0;bottom:0;right:0;height:{bottom}px"></i>'
        f'<i class="band" style="left:0;top:{top}px;bottom:{bottom}px;width:{left}px"></i>'
        f'<i class="band" style="right:0;top:{top}px;bottom:{bottom}px;width:{left}px"></i>'
        f'</div><span class="tag">海报 {series.size} · 安全区之外标红</span></div>'
    ]
    small_h = round(160 * series.height / series.width)
    parts.append(
        f'<div class="thumbs" style="left:{pad}px;top:{pad + cell_h + label + gap}px;width:{160 + 16 + thumb_w}px;height:{thumb_h}px">'
        f'<img src="{escape(name, quote=True)}" style="width:160px;height:{small_h}px">'
        f'<img src="{escape(name, quote=True)}" style="width:{thumb_w}px;height:{thumb_h}px;margin-left:16px">'
        f'<span class="tag">缩略图：左≈消息列表，右≈信息流半屏</span></div>'
    )
    css = CHECK_CSS.substitute(FONT=FONT_STACK, W=width, H=height)
    return f'<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"><style>{css}</style></head><body><div class="page">{"".join(parts)}</div></body></html>', width, height


def source_for(home: Path, order: Order, given_project: str | None) -> tuple[bytes | None, Path, dict[str, Any]]:
    """这一趟用的照片从哪来：直接给的照片，或者工程里挑好的那一帧。返回（照片字节，工作目录，清单字段）。"""
    if order.photo:
        photo = Path(order.photo).expanduser()
        if not photo.is_file():
            raise PosterError(f"找不到这张照片：{order.photo}。把它的位置原样给我（可以拖拽文件到对话里）。")
        photo = photo.resolve()
        photo_w, photo_h = image_size(photo)
        digest = hashlib.sha1(str(photo).encode("utf-8")).hexdigest()[:8]
        work = home / ".mmb" / "haibao-work" / f"{photo.stem}-{digest}"
        work.mkdir(parents=True, exist_ok=True)
        try:
            data = photo.read_bytes()
        except OSError as error:
            raise PosterError(f"读不出这张照片 {show(photo)}（{error.strerror or error}）。") from error
        return data, work, {"取帧源": str(photo), "取帧时间": None, "候选帧": None, "宽": photo_w, "高": photo_h}
    if not given_project:
        if order.kind == ACTIVITY:
            # 活动海报可以纯排版：没有照片，也没有工程。
            digest = hashlib.sha1(f"{order.name}|{order.date}|{order.place}".encode("utf-8")).hexdigest()[:8]
            work = home / ".mmb" / "haibao-work" / f"活动-{digest}"
            work.mkdir(parents=True, exist_ok=True)
            return None, work, {"取帧源": "", "取帧时间": None, "候选帧": None, "宽": 0, "高": 0}
        raise PosterError("render 要告诉我去哪拿人物：给一个抽过帧的工程（frames 的输出），或者用 --照片 <图片> 直接给一张。")
    project = require_project(given_project)
    if order.frame is None:
        raise PosterError("要从工程里取帧就得先挑一帧：看联系单，用 --帧 N 告诉我用第几号。")
    data = load_json(project / CANDIDATES_FILE, "候选帧")
    picks = {int(pick["编号"]): pick for pick in data.get("候选", []) if isinstance(pick, dict)}
    if order.frame not in picks:
        raise PosterError(f"没有第 {order.frame} 号候选帧（一共 {len(picks)} 张）。照联系单上的编号写 --帧。")
    pick = picks[order.frame]
    photo_file = project / str(pick["文件"])
    try:
        frame = photo_file.read_bytes()
    except OSError as error:
        raise PosterError(f"候选帧 {show(photo_file)} 读不出来（{error.strerror or error}）。重新运行 frames --重抽。") from error
    return frame, project / OUTPUT_DIR, {
        "取帧源": str(data.get("视频", "")),
        "取帧时间": pick["时间"],
        "候选帧": order.frame,
        "宽": int(data.get("宽", 0)),
        "高": int(data.get("高", 0)),
    }


def build_copy(order: Order) -> Copy:
    """把命令里的字变成排版的 Copy；缺的用空。"""
    kind = order.kind
    name = order.name.strip()
    if not name:
        if kind == GUEST:
            raise PosterError("嘉宾海报要带上 --姓名（嘉宾的名字，2–6 个字；会员给了字就用会员的）。")
        raise PosterError("活动海报要带上 --活动（活动标题，6–16 个字；会员给了字就用会员的）。")
    return Copy(
        kind=kind,
        name=name,
        role=order.role,
        point=order.point,
        facts=order.facts,
        activity=order.activity,
        subtitle=order.subtitle,
        date=order.date,
        place=order.place,
        lineup=order.lineup,
        brand=order.brand,
        focus=order.focus or "50% 0%",
        layout=order.layout,
    )


def guard_poster(copy: Copy, policy: Policy, force: bool) -> None:
    """海报上会出现的每一个字都照账号档案查一遍（专名、禁用词、品牌名）。"""
    guard_copy([copy.name, copy.role, copy.point, *copy.facts, copy.activity, copy.subtitle, *copy.lineup], policy, force, copy.brand)


def poster_entry(copy: Copy, laid: Laid, origin: Mapping[str, Any], has_photo: bool) -> dict[str, Any]:
    """海报清单里的一条：这一版排了什么、照片从哪来、源文件叫什么。render 与 rewrite 共用。"""
    return {
        "类型": copy.kind,
        "姓名/标题": copy.name,
        "抬头": copy.role,
        "观点": copy.point,
        "成绩": list(copy.facts),
        "活动": copy.activity,
        "副标题": copy.subtitle,
        "日期文字": copy.date,
        "地点": copy.place,
        "嘉宾名单": list(copy.lineup),
        "品牌": copy.brand,
        "版式": laid.layout,
        "取景": laid.focus,
        "标题行": list(laid.lines),
        "字号": laid.size,
        "路径": POSTER,
        "取帧": PHOTO if has_photo else "",
        "取帧源": origin.get("取帧源", ""),
        "取帧时间": origin.get("取帧时间"),
        "候选帧": origin.get("候选帧"),
        "尺寸": SERIES.size,
        "比例": SERIES.ratio,
        "系列": SERIES.name,
        "源文件": SOURCE,
    }


def render(home: Path, given_project: str | None, order: Order) -> str:
    """照挑好的帧（或直接给的照片）和文案出海报，写成交付物「海报页」，顺手记工作日志。"""
    copy = build_copy(order)
    frame, work, origin = source_for(home, order, given_project)
    if copy.kind == GUEST and frame is None:
        raise PosterError("嘉宾海报要有人物照片：从工程里取一帧（--帧 N），或者用 --照片 直接给一张。")
    policy = read_policy(brain.folder(home))
    guard_poster(copy, policy, order.force)
    browser = browser_or_die()
    work.mkdir(parents=True, exist_ok=True)
    png, page, laid = paint(browser, SERIES, copy, frame, Path(POSTER).stem, work)

    notes = [note for note in (name_note(copy.name) if copy.kind == GUEST else activity_note(copy.name), fact_note(copy.facts) if copy.kind == GUEST else "") if note]
    notes += item_notes(copy.facts, "硬成绩", 24)
    notes += item_notes(copy.lineup, "嘉宾阵容", 24)
    source_w, source_h = int(origin.get("宽") or 0), int(origin.get("高") or 0)
    if frame is not None and source_w and source_h:
        zoom = upscale(source_w, source_h, SERIES)
        if zoom > 1.15:
            notes.append(f"这张照片要裁出来再放大（约 {zoom:.1f} 倍），会有一点软：换一张更大、更清楚的照片，或者挑人物在画面里占得大的那一帧。")

    serial = next_serial(home)
    version = 1
    title = f"《{copy.name.replace('|', '')}》{copy.kind}海报"
    html = page_html(title, serial, version, copy, laid.lines, laid.layout, origin)
    entry = poster_entry(copy, laid, origin, frame is not None)
    manifest: dict[str, Any] = {
        "标题": title,
        "类型": TYPE,
        "日期": brain.today(),
        "入口文件": ENTRY,
        "skill": SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": [],
        "摘要": f"{copy.kind}海报：{copy.name.replace('|', '')}",
        "系列": SERIES.name,
        "源文件": SOURCE,
        "海报": [entry],
    }
    files: dict[str, Path] = {POSTER: png, SOURCE: page}
    if frame is not None:
        files[PHOTO] = work / PHOTO
    try:
        placed = deliverable.write(home, SKILL, f"{serial}-v{version}", manifest, html, files=files)
    except deliverable.DeliverableError as error:
        raise PosterError(str(error)) from error

    check_note = check_image(browser, work, placed / POSTER, serial)
    log_note = log_entry(home, copy, serial, version)
    shown = f"  - {copy.kind}海报 {SERIES.size}（{SERIES.ratio}）：{origin_line(entry)}，版式 {laid.layout}"
    checks = (
        [
            "- 人物是主角：脸和头部完整、没被裁掉，文字面板没压脸；换一张照片或挪 --取景 重出一版。",
            "- 手机缩略图：缩到 160 像素宽，姓名/标题与关键数字还认得出来；认不出就把字改短、改大。",
        ]
        if frame is not None
        else [
            "- 纯字版：标题是主要视觉层级，时间、地点、嘉宾阵容层级清楚、不挤；没有大片无意义留白。",
            "- 手机缩略图：缩到 160 像素宽，活动标题与关键信息还认得出来；认不出就把字改短、改大。",
        ]
    )
    return "\n".join(
        [
            f"海报出好了：{title}，第 {version} 版",
            f"  海报页：{show(placed)}（运行 python3 install.py workbench 打开工作台，左边菜单的「海报页」里就是；海报图是目录里的 PNG）",
            shown,
            f"  源文件：{show(placed / SOURCE)}（HTML/CSS，文字可编辑；改文案用 rewrite，不重新取帧）",
            check_note,
            *([log_note] if log_note else []),
            *[f"  注意：{note}" for note in notes],
            "",
            "接下来是你的活（脚本替不了）——亲眼看图，过了才给会员：",
            *checks,
            "- 字一个没错（专名照账号档案），没有「待定」这类占位；同系列的海报放在一起看，品牌位、配色、字号一致。",
            "会员要改字：rewrite <海报页目录> --姓名 …（不重新取帧，旧的一版不动）。",
        ]
    )


def origin_line(entry: Mapping[str, Any]) -> str:
    """清单里那张照片的来历，写成一句话。"""
    if not entry.get("取帧源"):
        return "纯排版（没有照片）"
    frame = entry.get("取帧时间")
    if isinstance(frame, (int, float)):
        return f"取第 {entry.get('候选帧')} 号候选帧（{num(float(frame))} 秒）"
    return f"用的是照片《{Path(str(entry.get('取帧源', ''))).name}》"


def check_image(browser: Path, work: Path, poster: Path, serial: str) -> str:
    """自查图：安全区标红 + 缩略图。它只是给 agent 看的，出不来不该挡住已经交出去的海报。"""
    try:
        check_dir = work.parent / CHECK_DIR if work.name == OUTPUT_DIR else work / CHECK_DIR
        check_dir.mkdir(parents=True, exist_ok=True)
        markup, width, height = check_page(str(poster), SERIES)
        check_file = check_dir / f"检查-{serial}.html"
        check_file.write_text(markup, encoding="utf-8")
        screenshot(browser, check_file, check_dir / CHECK_FILE, width, height, check_dir)
        return f"  自查图：{show(check_dir / CHECK_FILE)}（安全区之外标了红；下一排是缩略图）"
    except (PosterError, OSError) as error:
        return f"  注意：自查图没出成（{error}）。那就直接看每一张 PNG。"


def log_entry(home: Path, copy: Copy, serial: str, version: int) -> str:
    """做完一趟完整的工序，在工作日志里留一条。留痕是顺手的一步，记不上也不挡住正事。"""
    try:
        brain.log(home, "海报", f"给「{copy.name.replace('|', '')}」做了{copy.kind}海报，海报页第 {version} 版（编号 {serial}）")
    except brain.BrainError as error:
        return f"  注意：工作日志没记上（{error}），不影响海报；跟会员说一声，问问就看不到「最近做了海报」这一条。"
    return ""


# ---- rewrite：改文案不重做 ----


def resolve_page(home: Path, given: str) -> Path:
    """要改的是哪一版海报页：给目录就是它；只给编号（如 001）就是那个编号最新的一版。"""
    root = deliverable.folder(home) / SKILL
    if re.fullmatch(r"\d{3,}", given.strip()):
        latest = max(versions_of(home, given.strip()), default=0)
        if not latest:
            raise PosterError(f"没有编号 {given.strip()} 的海报页（{show(root)} 里没找到）。把 render 打印的「海报页」位置原样给我，或者只给它的编号。")
        return root / f"{given.strip()}-v{latest}"
    target = Path(given).expanduser()
    data: Any = None
    if (target / "manifest.json").is_file():
        try:
            data = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
    if not isinstance(data, dict) or data.get("skill") != SKILL:
        raise PosterError(
            f"{given} 不是海报页（里面没有这一页的清单，或者它不是 {SKILL} 做的）。"
            "把 render 打印的「海报页」位置原样给我，或者只给它的编号（如 001）。"
        )
    return target


def rewrite(home: Path, given: str, order: Order) -> str:
    """改文案不重做：照海报页里记着的照片、版式、取景重出一版。不重新取帧，旧的一版一个字节不动。"""
    base = resolve_page(home, given)
    manifest = load_json(base / "manifest.json", "海报清单")
    if not isinstance(manifest, dict):
        raise PosterError(f"{show(base / 'manifest.json')} 的内容应该是一个对象。它被改坏了——照工序重新 render。")
    entries = [entry for entry in manifest.get("海报", []) if isinstance(entry, dict)]
    if not entries:
        raise PosterError(f"这个海报页的清单里没记着海报（没有「海报」一栏），改不了。照工序重新 render。")
    old = entries[0]
    changes: dict[str, Any] = {}
    for name, value in (
        ("姓名/标题", order.name),
        ("抬头", order.role),
        ("观点", order.point),
        ("活动", order.activity),
        ("副标题", order.subtitle),
        ("日期文字", order.date),
        ("地点", order.place),
        ("品牌", order.brand),
        ("版式", order.layout),
        ("取景", order.focus),
    ):
        if value:
            changes[name] = value
    if order.facts:
        changes["成绩"] = list(order.facts)
    if order.lineup:
        changes["嘉宾名单"] = list(order.lineup)
    if not changes:
        raise PosterError("rewrite 要至少改一样：--姓名 / --抬头 / --观点 / --成绩 / --活动 / --日期 / --地点 / --品牌 / --版式 / --取景。只说「重做」不算改。")
    kind = str(old.get("类型", GUEST))
    if kind not in KINDS:
        raise PosterError(f"清单里的海报类型「{kind}」看不懂（认「嘉宾」「活动」）。它被改坏了——照工序重新 render。")
    if kind == ACTIVITY and order.activity:
        changes["姓名/标题"] = order.activity  # 活动海报的主标题就是活动名
    layout = str(changes.get("版式") or old.get("版式") or PHOTO_LAYOUT)
    allowed = GUEST_LAYOUTS if kind == GUEST else ACTIVITY_LAYOUTS
    if layout not in allowed:
        raise PosterError(f"{kind}海报的版式可以写：{'、'.join(allowed)}；现在是「{layout}」。")
    frame: bytes | None = None
    photo_name = str(old.get("取帧") or "")
    if photo_name:
        photo_file = base / photo_name
        try:
            frame = photo_file.read_bytes()
        except OSError as error:
            raise PosterError(f"这一版海报页里的照片 {show(photo_file)} 读不出来（{error.strerror or error}）。照片没了就只能重新 render 挑一张。") from error
    copy = Copy(
        kind=kind,
        name=str(changes.get("姓名/标题", old.get("姓名/标题", ""))),
        role=str(changes.get("抬头", old.get("抬头", ""))),
        point=str(changes.get("观点", old.get("观点", ""))),
        facts=tuple(str(item) for item in (changes.get("成绩") or old.get("成绩") or [])),
        activity=str(changes.get("活动", old.get("活动", ""))),
        subtitle=str(changes.get("副标题", old.get("副标题", ""))),
        date=str(changes.get("日期文字", old.get("日期文字", ""))),
        place=str(changes.get("地点", old.get("地点", ""))),
        lineup=tuple(str(item) for item in (changes.get("嘉宾名单") or old.get("嘉宾名单") or [])),
        brand=str(changes.get("品牌", old.get("品牌", ""))),
        focus=str(changes.get("取景", old.get("取景", ""))) or "50% 0%",
        layout=str(changes.get("版式", old.get("版式", ""))),
    )
    if not copy.name.strip():
        raise PosterError("改完之后姓名/标题是空的。给一个名字或标题。")
    policy = read_policy(brain.folder(home))
    guard_poster(copy, policy, order.force)
    browser = browser_or_die()
    serial = str(manifest.get("编号", base.name.split("-v", 1)[0]))
    version = max(versions_of(home, serial), default=0) + 1
    work = Path(tempfile.mkdtemp(prefix="mmb-haibao-"))
    try:
        png, page, laid = paint(browser, SERIES, copy, frame, Path(POSTER).stem, work)
        title = f"《{copy.name.replace('|', '')}》{kind}海报"
        origin = {
            "取帧源": old.get("取帧源", ""),
            "取帧时间": old.get("取帧时间"),
            "候选帧": old.get("候选帧"),
            "宽": 0,
            "高": 0,
        }
        html = page_html(title, serial, version, copy, laid.lines, laid.layout, origin)
        entry = {**old, **poster_entry(copy, laid, origin, frame is not None)}
        changed = [f"{key}「{_value(old.get(key, ''))}」→「{_value(value)}」" for key, value in changes.items()]
        fresh: dict[str, Any] = {
            **manifest,
            "标题": title,
            "日期": brain.today(),
            "版本": version,
            "摘要": f"{kind}海报：{copy.name.replace('|', '')}",
            "海报": [entry],
            "改过": {"上一版": int(manifest.get("版本", 0)), "改了": changed},
        }
        files: dict[str, Path] = {POSTER: png, SOURCE: page}
        if frame is not None:
            files[PHOTO] = work / PHOTO
        placed = deliverable.write(home, SKILL, f"{serial}-v{version}", fresh, html, files=files)
    except deliverable.DeliverableError as error:
        raise PosterError(str(error)) from error
    finally:
        shutil.rmtree(work, ignore_errors=True)

    log_note = ""
    try:
        brain.log(home, "海报", f"把{kind}海报改成《{copy.name.replace('|', '')}》，海报页第 {version} 版（编号 {serial}）")
    except brain.BrainError as error:
        log_note = f"  注意：工作日志没记上（{error}），不影响海报页。"
    return "\n".join(
        [
            f"海报改好了（没有重新取帧）：{title}，第 {version} 版",
            f"  海报页：{show(placed)}（上一版 {show(base)} 原样留着）",
            "  改了：" + "；".join(changed),
            f"  - {kind}海报 {SERIES.size}（{SERIES.ratio}）：{origin_line(entry)}，版式 {laid.layout}",
            *([log_note] if log_note else []),
            "",
            "还是要亲眼看图：字变了，长短就变了——看一眼人物头部完不完整、文字压没压脸、缩略图读不读得出。",
        ]
    )


def _value(value: Any) -> str:
    if isinstance(value, list):
        return "、".join(str(item) for item in value)
    return str(value)


# ---- 不带参数 / env ----


def brief(home: Path, skill: Path) -> str:
    """不带参数：把环境、账号档案的口径与统一系列的规范摆出来，告诉 agent 接下来怎么做。"""
    root = brain.folder(home)
    policy = read_policy(root)
    layouts = f"嘉宾：{'、'.join(GUEST_LAYOUTS)}（人物在上、文字在下）；活动：{'、'.join(ACTIVITY_LAYOUTS)}（有照片用「{PHOTO_LAYOUT}」，没有用「{TEXT_LAYOUT}」）"
    lines = [
        "MMB 海报：为活动与嘉宾做 3:4 竖版宣传海报（1080×1440），人物是主角，统一系列版式。",
        "字由程序排（人物帧/照片 → HTML/CSS 排版 → 无头浏览器截图），不用生图模型；原始素材只读，过程文件不进交付。",
        "",
        "环境：",
        *environment(),
        "",
        f"账号档案（{show(root / brain.ACCOUNT_PAGE)}）的海报口径：",
        f"  - 品牌名：{policy.brand or '（还没填）'}" + ("（海报左上角的品牌位照它写：--品牌）" if policy.brand else "（海报上暂时不写牌子）"),
        f"  - 专名表：{'、'.join(name.right for name in policy.names) or '（空的）'}（文案里写错了会被拦下；会员坚持就 --照写）",
        "",
        "统一系列（所有海报共用，别每张改一套）：",
        f"  - 画布 {SERIES.size}（{SERIES.ratio}）；左右各留 {SERIES.margin_x} 像素，顶上留 {SERIES.top}、底下留 {SERIES.bottom}。",
        f"  - 品牌位：左上角固定的浅色小牌（{SERIES.brand_size} 号）；活动名放右上角。",
        f"  - 配色：墨黑 {SERIES.ink}、面板 {SERIES.panel}、米白 {SERIES.paper}、强调 {SERIES.accent}、次要 {SERIES.muted}。",
        f"  - 字号：嘉宾姓名 {SERIES.name_size}、活动标题 {SERIES.activity_size}、抬头/成绩 {SERIES.role_size}、观点 {SERIES.quote_size}、时间地点 {SERIES.meta_size}。",
        f"  - 版式：{layouts}",
        f"  - 规范、文案规则与自查清单的全文：{show(skill / 'references' / 'poster-spec.md')}",
        "",
        "接下来（照 SKILL.md 的工序做）：",
        "- frames <视频>：抽候选帧、拼联系单（镜头切换点 + 均匀采样）。也可以直接给一张照片：render --照片 <图片>。",
        "- 你亲眼看联系单挑帧：海报取景更偏肖像——眼睛睁开、表情自然、脸和头部完整；头顶不贴边。",
        "- 定文案：会员给了字以会员为准。嘉宾海报要姓名（2–6 字）、角色抬头、2–3 项硬成绩、一句话观点；活动海报要活动标题（6–16 字）、时间、地点、嘉宾阵容。",
        "- render <工程> --帧 N --姓名 …（嘉宾）或 --活动 …（活动）；版式与取景都能调。",
        "- 亲眼看图自查过了才交给会员：头部完整、不压脸、手机缩略图读得出、字一个没错、同系列一致。",
        "- 会员要改字：rewrite <海报页目录> --姓名 …（不重新取帧，旧的一版不动）。",
    ]
    return "\n".join(lines)


def env() -> str:
    """只查环境。"""
    return "\n".join(["MMB 海报：环境检查。", "", *environment(), "", "都齐了就能做海报；缺什么照上面说的装，装完再运行一次。"])


# ---- 命令行 ----

PROGRAM = "python3 haibao.py"


def entry_name() -> str:
    """给会员看的命令名：实际跑的是哪个启动脚本就写哪个。"""
    name = Path(sys.argv[0]).name
    return f"python3 {name}" if name.endswith(".py") else PROGRAM


def usage_text(entry: str) -> str:
    return f"""用法：{entry}                        开始做海报：把环境、账号档案的口径和统一系列的规范摆出来
      {entry} env                    只查环境：ffmpeg、浏览器、中文字体，缺了说怎么装
      {entry} frames 视频 [--工程 目录] [--重抽]
                                                   抽候选帧、拼联系单（视频只读；挑帧是你的活）
      {entry} render 工程 --帧 N --姓名 名字 [选项]
                                                   出嘉宾海报与海报页
      {entry} render --照片 图片 --姓名 名字 [选项]
                                                   直接用一张照片出嘉宾海报
      {entry} render --活动 标题 [选项]
                                                   出活动海报（可带 --照片，也可纯排版）
      {entry} rewrite 海报页目录 [--姓名 文字] [选项]
                                                   改文案不重做：照海报页里记着的照片重出一版

出海报的选项：
  --类型 嘉宾|活动             默认按参数认：给了 --活动 就是活动海报，否则是嘉宾
  --姓名 文字                  嘉宾的名字（2–6 字）；活动标题用 --活动
  --抬头 文字                  嘉宾角色抬头（一行，如「智子 Agent 联合创始人」）
  --成绩 一,二,三              嘉宾的硬成绩，逗号隔开，2–3 条，每条 24 字以内
  --观点 文字                  嘉宾对活动主题的一句话观点
  --活动 文字                  活动名；活动海报里它是主标题
  --副标题 文字                活动副标题（一行）
  --日期 文字                  时间（如「12 月 20 日 14:00」）
  --地点 文字                  地点（如「上海 · 静安」）
  --嘉宾名单 一,二,三          活动海报的嘉宾阵容，逗号隔开
  --品牌 文字                  左上角品牌位：照账号档案的品牌名写（不写就不出现）
  --帧 N                       从工程里用第几号候选帧（联系单上的编号）
  --照片 图片                  直接给一张 PNG/JPEG 照片，不用抽帧
  --取景 X% Y%                 照片在人物区里的位置，如 50% 0%；默认 50% 0%（保头部）
  --版式 名字                  嘉宾：下图；活动：下图 / 纯字
  --照写                       专名、禁用词照会员给的写，不拦

选项：
  -h, --help                   看这份用法说明
"""


def _parser(entry: str) -> Any:
    from .usage import Parser

    return Parser(prog=entry, usage_text=usage_text(entry), entry=entry)


def _percent(value: str, name: str) -> str:
    matched = re.fullmatch(r"(\d{1,3})%\s+(\d{1,3})%", value.strip())
    if matched is None or any(int(part) > 100 for part in matched.groups()):
        raise PosterError(f"{name} 要写成「50% 0%」（横着、竖着各一个百分比，都不超过 100），现在是：{value}。")
    return f"{int(matched.group(1))}% {int(matched.group(2))}%"


def _items(value: str) -> tuple[str, ...]:
    items = tuple(part.strip() for part in re.split(r"[,，、]", value) if part.strip())
    if not items:
        raise PosterError(f"清单里一条都没有：{value}。写成「一,二,三」这个样子。")
    return items[:5]


def _kind(value: str) -> str:
    if value.strip() in KINDS:
        return value.strip()
    raise PosterError(f"--类型 只认「嘉宾」或「活动」，现在是：{value}。")


def _number(value: str, name: str) -> int:
    if not value.strip().isdigit() or int(value) < 1:
        raise PosterError(f"{name} 要写一个从 1 起的整数（联系单上的编号），现在是：{value}。")
    return int(value)


def _copy_options(parser: Any) -> None:
    parser.add_argument("--类型", default=None, help="嘉宾 或 活动（默认嘉宾）")
    parser.add_argument("--姓名", default=None, help="嘉宾的名字（2–6 字）")
    parser.add_argument("--抬头", default=None, help="嘉宾角色抬头（一行）")
    parser.add_argument("--成绩", default=None, help="嘉宾的硬成绩，逗号隔开，2–3 条")
    parser.add_argument("--观点", default=None, help="嘉宾对活动主题的一句话观点")
    parser.add_argument("--活动", default=None, help="活动名；活动海报里它是主标题")
    parser.add_argument("--副标题", default=None, help="活动副标题（一行）")
    parser.add_argument("--日期", default=None, help="时间（如 12 月 20 日 14:00）")
    parser.add_argument("--地点", default=None, help="地点（如 上海 · 静安）")
    parser.add_argument("--嘉宾名单", default=None, help="活动海报的嘉宾阵容，逗号隔开")
    parser.add_argument("--品牌", default=None, help="左上角品牌位，照账号档案的品牌名写")
    parser.add_argument("--取景", default=None, help="照片在人物区里的位置，如 50%% 0%%")
    parser.add_argument("--版式", default=None, help="嘉宾：下图；活动：下图 / 纯字")
    parser.add_argument("--照写", action="store_true", help="专名、禁用词照会员给的写，不拦")


def _order(args: Any, with_source: bool) -> Order:
    name = str(getattr(args, "姓名") or "").strip()
    activity = str(getattr(args, "活动") or "").strip()
    explicit = getattr(args, "类型", None)
    if explicit:
        kind = _kind(str(explicit))
    elif with_source and activity and not name:
        kind = ACTIVITY  # render --活动 标题：没写 --类型 也认得出是活动海报
    else:
        kind = GUEST
    if kind == ACTIVITY and activity:
        name = activity  # 活动海报的主标题就是活动名（--姓名 只给嘉宾用）
    photo = str(getattr(args, "照片", "") or "")
    frame = getattr(args, "帧", None)
    frame_number = _number(str(frame), "--帧") if frame is not None else None
    return Order(
        kind=kind,
        name=name,
        role=str(getattr(args, "抬头") or ""),
        point=str(getattr(args, "观点") or ""),
        facts=_items(str(getattr(args, "成绩"))) if getattr(args, "成绩") else (),
        activity=activity,
        subtitle=str(getattr(args, "副标题") or ""),
        date=str(getattr(args, "日期") or ""),
        place=str(getattr(args, "地点") or ""),
        lineup=_items(str(getattr(args, "嘉宾名单"))) if getattr(args, "嘉宾名单") else (),
        brand=str(getattr(args, "品牌") or ""),
        photo=photo if with_source else "",
        frame=frame_number if with_source else None,
        focus=_percent(str(getattr(args, "取景")), "--取景") if getattr(args, "取景") else "",
        layout=str(getattr(args, "版式") or ""),
        force=bool(getattr(args, "照写", False)),
    )


def parse_args(argv: Sequence[str], entry: str = PROGRAM) -> tuple[str, Any]:
    """海报的参数：第一个词是工序名，后面跟着它的参数。写错时的提示也是中文的。"""
    if not argv:
        return "brief", None
    command, rest = argv[0], list(argv[1:])
    if command in ("brief", "env"):
        _parser(entry).parse_args(rest)
        return command, None
    if command == "frames":
        parser = _parser(entry)
        parser.add_argument("视频")
        parser.add_argument("--工程", default=None, help="工程放哪个目录（默认在视频旁边的 <名字>_海报/）")
        parser.add_argument("--重抽", action="store_true", help="候选帧已经抽过时也重抽一遍")
        args = parser.parse_args(rest)
        return command, (str(getattr(args, "视频")), getattr(args, "工程"), bool(getattr(args, "重抽")))
    if command == "render":
        parser = _parser(entry)
        parser.add_argument("工程", nargs="?", default=None)
        parser.add_argument("--帧", default=None, help="用第几号候选帧（联系单上的编号）")
        parser.add_argument("--照片", default=None, help="直接用一张 PNG/JPEG 照片")
        _copy_options(parser)
        args = parser.parse_args(rest)
        order = _order(args, with_source=True)
        if order.kind == GUEST and not order.name:
            raise PosterError("嘉宾海报要带上 --姓名（嘉宾的名字，2–6 个字；会员给了字就用会员的）。")
        if order.kind == ACTIVITY and not order.activity:
            raise PosterError("活动海报要带上 --活动（活动标题，6–16 个字；会员给了字就用会员的）。")
        return command, (getattr(args, "工程"), order)
    if command == "rewrite":
        parser = _parser(entry)
        parser.add_argument("海报页")
        _copy_options(parser)
        args = parser.parse_args(rest)
        order = _order(args, with_source=False)
        return command, (str(getattr(args, "海报页")), order)
    raise PosterError(f"没有「{command}」这个用法。照这样写：\n{usage_text(entry)}")


def run(skill: Path, home: Path, argv: Sequence[str]) -> int:
    """海报的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        command, payload = parse_args(argv, entry_name())
        if command == "env":  # 只查环境，不读大脑：MMB 还没初始化的会员也该看得到缺什么
            said = env()
        elif not brain.initialized(home):
            said = (
                "MMB 海报：大脑还没初始化——海报要照这位会员的账号口径（品牌名、专名表）来，现在还没有。\n"
                "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共十问），做完再来做海报。\n"
                "现在不要替他建大脑。"
            )
        elif command == "brief":
            said = brief(home, skill)
        elif command == "frames":
            said = frames(payload[0], payload[1], payload[2])
        elif command == "render":
            said = render(home, payload[0], payload[1])
        else:
            said = rewrite(home, payload[0], payload[1])
    except PosterError as error:
        print(f"问题：{error}")
        return 1
    except brain.BrainError as error:
        print(f"问题：读写大脑时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except OSError as error:
        print(f"问题：读写文件时出了问题（{error.strerror or error}）。看看视频、照片、工程所在的文件夹是不是有读写权限。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：做海报出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
