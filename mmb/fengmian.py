"""封面：默认同时产出竖版和横版；旧的平台入口只做兼容转发。

公开入口是 mmb-fengmian。截图加工继续由本引擎用 HTML/CSS 和浏览器出图；默认的 Arc CLI
生图规范在统一 skill 里，生好的图再交回这里存成交付物。旧平台键继续保留，是为了让历史页面
和未迁移的工程还能打开，不再代表三套规则。

截图加工这条链路里，字永远是程序排的：取成片里的一帧当底图，HTML/CSS 排版（蒙版、大字描边、勾选清单、贴纸都是 CSS 与 SVG），
无头浏览器把这一页截成 PNG。这条截图加工链路不用生图模型——字不会画错，会员的人脸也不出本机。

- ``frames 成片``：ffmpeg 抽候选帧（场景切换点 + 均匀采样），拼一张联系单。**挑帧是 agent 的活**——
  脚本不认眼睛睁没睁开，它只负责把候选摆出来给 agent 亲眼看。
- ``render 工程``：照 agent 挑的帧和文案出封面，写成交付物「封面页」。交付物的清单里带着封面清单
  （取帧源、取帧时间、标题、路径、尺寸），顺手更新内容记录的「封面」与工作日志。
- ``rewrite 封面页``：改文案不重做——照封面页里记着的取帧与版式重出一版，不重新取帧，旧的一版不动。
- ``generate``：把已经完成的生图存成封面页；统一入口也可以用它生成轻量提示词页。

三层结构「人物帧 → 黑色半透明蒙版 → 文字」默认开着，账号档案可以关。原始视频只读；过程文件不进交付。
只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import base64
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
from dataclasses import dataclass, field, replace
from html import escape
from pathlib import Path
from string import Template
from typing import Any

from . import atomic, brain, deliverable, jianji, shipin, theme, xiangmu
from .links import show
from .tools import RESTART, find_tool
from .usage import entry_command
from .zhuizigao import Name, Risk, account_tables, spans

# 平台键 → skill 名。统一入口是公开入口；旧键仅供历史工程与兼容壳打开。
SKILLS = {
    "fengmian": "mmb-fengmian",
    "douyin": "mmb-fengmian-douyin",
    "xiaohongshu": "mmb-fengmian-xiaohongshu",
    "shipinhao": "mmb-fengmian-shipinhao",
}

# 这一类交付物的名字：工作台按它分菜单。
TYPE = "封面页"
ENTRY = "index.html"

# 封面工程里的文件（过程文件，不进交付）。候选帧与联系单是 frames 抽的，出图是 render 排的页面与 PNG。
CANDIDATES_FILE = "candidates.json"
FRAMES_DIR = "frames"
SHEET_FILE = "联系单.jpg"
OUTPUT_DIR = "出图"
CHECK_DIR = "检查"
CHECK_FILE = "检查.png"

# 两个方向：竖版在前（各平台主要的那一张），横版在后。
UPRIGHT, FLAT = "竖", "横"
DIRECTIONS = (UPRIGHT, FLAT)
MAIN = "主"  # 封面清单里：主标题的那几张；候选标题的叫「候选2」「候选3」

# 抽帧：场景切换的门槛、切过去之后停多久再取、均匀采样取几处、最多留几张、两张之间至少隔多久。
SCENE_THRESHOLD = 0.3
SCENE_SETTLE = 0.12
UNIFORM_SAMPLES = 9
CANDIDATE_MAX = 12
CANDIDATE_GAP = 0.75

# 主标题：最多几行、缩到基准字号的几成就不缩了、缩成一行时最小缩到几成。
MAX_LINES = 3
MIN_SCALE = 0.5
ONE_LINE_SCALE = 0.62

PLAIN, POSTER = "plain", "poster"  # 两种风格：素色大字（抖音、视频号）与大字报（小红书）


class CoverError(Exception):
    """这一趟封面做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- 平台的规范：全是数据 ----


@dataclass(frozen=True)
class Paper:
    """一张封面的纸面：尺寸、安全区、字号与默认蒙版，都是像素。

    安全区是经验值：抖音 3:4 来自团队交接里量过的参考封面（540×720 的样本乘二：左右 x≈80–1000、
    最下方的字不低于 y≈1240）；9:16 两个平台的上下留白是估计值，没对着平台各入口的实际裁切逐个核实——
    所以出图之后必须亲眼看自查图。各平台的出处在它的参考资料里写着。
    """

    direction: str  # 竖 / 横
    width: int
    height: int
    ratio: str  # 比例的说法，例如 3:4
    use: str  # 这一张用在哪
    margin_x: int  # 左右各留多少
    top: int  # 顶上留多少
    bottom: int  # 底下留多少
    base: int  # 主标题的基准字号
    outline: int  # 描边宽度（露出字外面的那一段）
    mask: int  # 默认的蒙版深浅（百分比）
    layouts: tuple[str, ...]
    default: str  # 默认版式

    @property
    def size(self) -> str:
        return f"{self.width}×{self.height}"

    @property
    def safe_width(self) -> int:
        return self.width - 2 * self.margin_x


@dataclass(frozen=True)
class Palette:
    """一个平台的默认配色。"""

    title: str  # 主标题的填色
    emphasis: str  # 强调词、大数字的填色
    sticker: str  # 贴纸的底色
    on_sticker: str  # 贴纸上的字色
    check: str  # 勾选清单的绿


@dataclass(frozen=True)
class Platform:
    """一个平台的封面规范：叫什么、哪个 skill、什么风格、几张纸、一句话讲究什么。"""

    key: str
    name: str
    skill: str
    style: str
    palette: Palette
    pitch: str
    reference: str  # 这个 skill 目录 references/ 下的规范与风格资料
    papers: tuple[Paper, ...]

    def paper(self, direction: str) -> Paper:
        for paper in self.papers:
            if paper.direction == direction:
                return paper
        raise CoverError(f"{self.name}封面没有「{direction}」这个方向，只有：{'、'.join(paper.direction for paper in self.papers)}。")


PLATFORMS: dict[str, Platform] = {
    "fengmian": Platform(
        "fengmian", "主视觉", SKILLS["fengmian"], POSTER,
        Palette("#FFF59B", "#FF8A3D", "#FFF59B", "#111111", "#2FB344"),
        "默认同时交付 3:4 竖版和 4:3 横版；不按内容平台拆规则，也不再问用户要选哪个方向。",
        "cover-design.md",
        (
            Paper(UPRIGHT, 1080, 1440, "3:4", "竖版发布封面", 70, 150, 180, 150, 14, 32, ("大字压顶", "巨字拆分", "清单", "大数字", "底部"), "大字压顶"),
            Paper(FLAT, 1440, 1080, "4:3", "横版发布封面", 110, 90, 110, 150, 16, 32, ("大字压顶", "巨字拆分", "清单", "大数字", "分栏", "底部"), "分栏"),
        ),
    ),
    "douyin": Platform(
        "douyin", "抖音", SKILLS["douyin"], PLAIN,
        Palette("#FFFFFF", "#FFD23F", "#FFD23F", "#111111", "#2FB344"),
        "抖音作品列表里看到的是竖版 3:4 那一张，标题、人物和品牌都放在中央安全区；另配一张 4:3 横版。",
        "douyin-spec.md",
        (
            # 竖版的默认版式是「底部」：口播的脸通常在上半部，标题贴着下方安全区最不容易压脸（压没压脸要亲眼看）。
            Paper(UPRIGHT, 1080, 1440, "3:4", "作品列表里看到的就是这一张", 80, 150, 200, 150, 14, 45, ("压顶", "居中", "胸口", "底部"), "底部"),
            # 横版：横屏素材裁成 4:3 后人脸在中间，标题放左栏、人物略偏右——中央安全区的规矩只管作品列表那张竖版。
            Paper(FLAT, 1440, 1080, "4:3", "横屏那条或别的位置用", 120, 90, 110, 140, 14, 45, ("分栏", "压顶", "居中", "胸口", "底部"), "分栏"),
        ),
    ),
    "xiaohongshu": Platform(
        "xiaohongshu", "小红书", SKILLS["xiaohongshu"], POSTER,
        Palette("#FFF59B", "#FF8A3D", "#FFF59B", "#111111", "#2FB344"),
        "小红书是 9:16 竖版的大字报：超大标题、粗黑描边、绿色勾选清单、贴纸感；另配一张 4:3 横版。",
        "xiaohongshu-style.md",
        (
            Paper(UPRIGHT, 1080, 1920, "9:16", "信息流里全屏看到的那一张", 70, 200, 420, 190, 18, 32, ("大字压顶", "巨字拆分", "清单", "大数字", "底部"), "大字压顶"),
            Paper(FLAT, 1440, 1080, "4:3", "横屏那条或图文里用", 110, 90, 110, 150, 16, 32, ("大字压顶", "巨字拆分", "清单", "大数字", "分栏", "底部"), "分栏"),
        ),
    ),
    "shipinhao": Platform(
        "shipinhao", "视频号", SKILLS["shipinhao"], PLAIN,
        Palette("#FFFFFF", "#FFD23F", "#FFD23F", "#111111", "#2FB344"),
        "视频号是 9:16 竖版，「人物帧 → 黑色半透明蒙版 → 文字」三层是默认；另配一张 4:3 横版。",
        "shipinhao-spec.md",
        (
            # 竖版默认「胸口」：三商业号 006 遇到「正中」与「不遮脸」冲突时，标题实际下移到胸口（口径待产品负责人最终拍板）。
            Paper(UPRIGHT, 1080, 1920, "9:16", "信息流里全屏看到的那一张", 80, 200, 420, 160, 14, 45, ("居中", "胸口", "压顶", "底部"), "胸口"),
            Paper(FLAT, 1440, 1080, "4:3", "横屏那条或别的位置用", 110, 90, 110, 140, 14, 45, ("分栏", "压顶", "底部"), "分栏"),
        ),
    ),
}

# 版式落在画面的哪一段：贴着安全区的顶、正中、胸口、贴底；横版另有左右分栏（字在左、人物在右）。
TOP_LAYOUTS = ("压顶", "大字压顶", "巨字拆分", "清单", "大数字")
COLUMN_LAYOUT = "分栏"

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


def num(seconds: float) -> str:
    """秒数写成 12.3 的样子（最多三位小数，尾零去掉）。"""
    text = f"{seconds:.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


def text_width(text: str, size: int, outline: int = 0, bold: int | None = None) -> int:
    """一行字排出来大概多宽：字宽之和，加上描边露在两头的那一点。bold 不写就按字号的 5% 算。"""
    thick = max(4, round(size * 0.05)) if bold is None else bold
    return round(sum(_em(char) for char in text) * size) + thick + 2 * outline


def _wrap(text: str, size: int, width: int, outline: int) -> list[str]:
    """按宽度把一行字断成几行：标点不落行首、括号不留行尾，末行只剩一个字时从前一行匀一个过来。"""
    lines: list[str] = []
    current = ""
    for char in text:
        if not current or text_width(current + char, size, outline) <= width:
            current += char
        elif char in NO_START:
            lines.append(current + char)  # 标点跟着上一行走：稍微出一点头也不要紧，量宽度时给描边留了余量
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


def fit_title(title: str, width: int, base: int, outline: int) -> tuple[list[str], int]:
    """主标题怎么排：返回（每一行的字，字号）。

    写了竖线（|）就照着断；没写时——基准字号一行放得下就一行；缩到六成多还能放一行就缩成一行；
    再长就按基准字号断行，超过三行再一点点缩小。无论怎么排，每一行都不超出给它的宽度。
    """
    text = " ".join(title.split())
    if not text:
        return [], base
    given = [line.strip() for line in text.split("|") if line.strip()]
    if len(given) > 1:
        size = base
        while size > round(base * MIN_SCALE) and any(text_width(line, size, outline) > width for line in given):
            size -= 2
        return [piece for line in given for piece in (_wrap(line, size, width, outline) if text_width(line, size, outline) > width else [line])], size
    if text_width(text, base, outline) <= width:
        return [text], base
    size = round(base * ONE_LINE_SCALE)
    while size < base and text_width(text, size + 2, outline) <= width:
        size += 2
    if text_width(text, size, outline) <= width:
        return [text], size
    size = base
    lines = _wrap(text, size, width, outline)
    while len(lines) > MAX_LINES and size > round(base * MIN_SCALE):
        size -= 4
        lines = _wrap(text, size, width, outline)
    return lines, size


def _spans(line: str, emphasis: str, emphasis_fill: str) -> str:
    """一行字的 SVG 内容：要强调的那个词换个颜色。每一个字都转义过。"""
    if emphasis and emphasis in line:
        head, _, tail = line.partition(emphasis)
        return f"{escape(head)}<tspan fill=\"{emphasis_fill}\">{escape(emphasis)}</tspan>{escape(tail)}"
    return escape(line)


def _anchor(align: str) -> str:
    return {"left": "start", "right": "end"}.get(align, "middle")


def text_svg(
    lines: Sequence[str],
    size: int,
    line_h: int,
    outline: int,
    bold: int,
    width: int,
    aligns: Sequence[str],
    fill: str,
    emphasis: str = "",
    emphasis_fill: str = "",
) -> str:
    """几行带描边的大字排成一张 SVG：底下黑色描边一层，上面填色一层（填色那层再描一圈同色细边，字显得更粗）。

    aligns 是每一行的对齐（center / left / right）。描边用 SVG 的 paint-order，露在字外面、不啃笔画；
    字形由字体画，程序只管位置——所以字一定是对的。
    """
    ascent = round(size * 0.9)
    height = line_h * len(lines) + 2 * outline
    pad = outline + bold // 2 + 2
    outlined: list[str] = []
    filled: list[str] = []
    for index, line in enumerate(lines):
        anchor = _anchor(aligns[index])
        x = {"start": pad, "end": width - pad}.get(anchor, width / 2)
        place = f'x="{x:g}" y="{outline + index * line_h + ascent}" text-anchor="{anchor}"'
        body = _spans(line, emphasis, emphasis_fill)
        outlined.append(f"<text {place}>{body}</text>")
        filled.append(f"<text {place}>{body}</text>")
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<g font-size="{size}" font-weight="700" stroke-linejoin="round" paint-order="stroke">'
        f'<g fill="#000000" stroke="#000000" stroke-width="{2 * outline + bold}">{"".join(outlined)}</g>'
        f'<g fill="{fill}" stroke="{fill}" stroke-width="{bold}">{"".join(filled)}</g></g></svg>'
    )


def _number_svg(copy: Copy, base: int, outline: int, bold: int, width: int, left: bool, palette: Palette) -> str:
    """大数字（测评、榜单用）：数字很大，后面跟着一行小字说明。"""
    size, note = round(base * 1.2), round(base * 0.4)
    height = round(size * 1.2) + 2 * outline
    anchor = "start" if left else "middle"
    x = outline + bold // 2 + 2 if left else width / 2
    place = f'x="{x:g}" y="{outline + round(size * 0.9)}" text-anchor="{anchor}"'
    body = escape(copy.number) + (f'<tspan font-size="{note}" dx="{round(note * 0.4)}">{escape(copy.number_note)}</tspan>' if copy.number_note else "")
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<g font-size="{size}" font-weight="700" stroke-linejoin="round" paint-order="stroke">'
        f'<g fill="#000000" stroke="#000000" stroke-width="{2 * outline + bold}"><text {place}>{body}</text></g>'
        f'<g fill="{palette.emphasis}" stroke="{palette.emphasis}" stroke-width="{bold}">'
        f'<text {place}>{escape(copy.number)}'
        + (f'<tspan font-size="{note}" dx="{round(note * 0.4)}" fill="{palette.title}">{escape(copy.number_note)}</tspan>' if copy.number_note else "")
        + f"</text></g></g></svg>"
    )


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


# 各系统上拿来给联系单标数字的字体（只要认得数字就行）；找不到就不标，靠位置对号。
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


def font_advice() -> str:
    return "\n".join(
        [
            "这台机器上没找到中文字体，封面的字会显示成一个个方框。装一个（思源黑体 / Noto Sans CJK，免费，可以随便用）：",
            "  Ubuntu / Debian：sudo apt install fonts-noto-cjk（下载约 60 MB，装进系统的字体目录 /usr/share/fonts/）。",
            "  其他 Linux：自己下载 Noto Sans CJK SC 或者思源黑体 SC（Source Han Sans SC，单个字重约 8–9 MB），"
            "放进 ~/.local/share/fonts/（只给自己用）或 /usr/share/fonts/（这台电脑谁都用），再运行 fc-cache -f 刷新。",
            "  macOS：一般自带苹方，不用装。",
            "  Windows：一般自带微软雅黑，不用装。",
        ]
    )


def ffmpeg_advice(missing: list[str]) -> str:
    return "\n".join(
        [
            f"这台机器上还没有 {' 和 '.join(missing)}（从成片里取帧要用的程序）。它不随 MMB 一起装，按你的系统装一下：",
            "  Ubuntu / Debian：sudo apt update && sudo apt install ffmpeg",
            "  macOS：先装 Homebrew（https://brew.sh），再 brew install ffmpeg",
            "  Windows：winget install ffmpeg",
            f"{RESTART}；然后重新运行一次刚才的命令。",
        ]
    )


def require_ffmpeg() -> None:
    missing = [name for name in ("ffmpeg", "ffprobe") if find_tool(name) is None]
    if missing:
        raise CoverError(ffmpeg_advice(missing))


def environment() -> list[str]:
    """环境检查的几行：每一项在不在、缺了怎么办（细节在各命令的报错里）。"""
    lines: list[str] = []
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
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


# ---- 账号档案里跟封面有关的口径 ----

# 「封面三层」这一栏：写着关、不、停的意思就是关；其余要写明「开」。
LAYERS_OFF = re.compile(r"关|不|停|去掉|取消")
LAYERS_ON = re.compile(r"开|要|是|启用|保留|盖")


@dataclass(frozen=True)
class Policy:
    """账号档案里跟封面有关的口径：三层结构开不开、品牌名、专名表与禁用词。"""

    layers: bool
    brand: str
    names: tuple[Name, ...]
    banned: tuple[Risk, ...]
    notes: tuple[str, ...]


def read_policy(root: Path) -> Policy:
    """从账号档案读封面口径；没写、写错的用默认值（三层开），并在说明里讲清。"""
    account = root / brain.ACCOUNT_PAGE
    notes: list[str] = []
    layers_text = (brain.read_field(account, "封面三层") or "").strip()
    layers = True
    if layers_text:
        if LAYERS_OFF.search(layers_text):
            layers = False
        elif not LAYERS_ON.search(layers_text):
            notes.append(f"账号档案里的「封面三层」看不懂（{layers_text}），按开处理。要写就写「开」或「关」。")
    brand = (brain.read_field(account, "品牌名") or "").strip()
    names, banned = account_tables(root)
    return Policy(layers, brand, tuple(names), tuple(banned), tuple(notes))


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


def title_note(title: str) -> str:
    """主标题不在 4–10 字里时的一句提醒（会员给的字照出，只提醒）。"""
    count = len(title.replace("|", "").replace(" ", ""))
    if 4 <= count <= 10:
        return ""
    return f"主标题「{title}」数出来是 {count} 个字，不在 4–10 字里：缩略图上要么小得看不清、要么挤成好几行。会员给的字照出，这是提醒。"


def item_notes(items: Sequence[str]) -> list[str]:
    return [f"清单第 {index} 条「{item}」超过了 6 个字，缩略图上会挤。" for index, item in enumerate(items, start=1) if len(item) > 6]


# ---- 一张封面的页面：人物帧 → 蒙版 → 文字 ----


@dataclass(frozen=True)
class Copy:
    """一张封面上要排的字，和排法。"""

    title: str
    subtitle: str = ""
    items: tuple[str, ...] = ()
    number: str = ""
    number_note: str = ""
    emphasis: str = ""
    brand: str = ""
    layout: str = ""
    focus: str = "50% 30%"
    mask: int | None = None


@dataclass(frozen=True)
class Laid:
    """排好的一张封面：这一页的 HTML，和清单里要记的几样。"""

    html: str
    lines: tuple[str, ...]
    size: int
    layout: str
    mask: int


# 蒙版之上再压的一层渐变：字在哪一段，哪一段就再深一点（素色风格用；大字报靠粗描边，不压）。
SHADES = {
    "压顶": "linear-gradient(180deg,rgba(0,0,0,.40),rgba(0,0,0,0) 58%)",
    "底部": "linear-gradient(0deg,rgba(0,0,0,.45),rgba(0,0,0,0) 55%)",
    "居中": "linear-gradient(180deg,rgba(0,0,0,0) 18%,rgba(0,0,0,.36) 42%,rgba(0,0,0,.36) 58%,rgba(0,0,0,0) 82%)",
    "胸口": "linear-gradient(180deg,rgba(0,0,0,0) 36%,rgba(0,0,0,.42) 56%,rgba(0,0,0,.42) 78%,rgba(0,0,0,0) 96%)",
    COLUMN_LAYOUT: "linear-gradient(90deg,rgba(0,0,0,.55),rgba(0,0,0,.15) 55%,rgba(0,0,0,0))",
}

COVER_CSS = Template(
    """html,body{margin:0;width:${W}px;height:${H}px;overflow:hidden;background:#000}
*{box-sizing:border-box}
.cover{position:relative;width:${W}px;height:${H}px;overflow:hidden;font-family:${FONT}}
.frame{position:absolute;left:0;top:0;width:100%;height:100%;object-fit:cover;object-position:${FOCUS}}
.mask,.shade{position:absolute;left:0;top:0;width:100%;height:100%}
.block{position:absolute;left:${LEFT}px;top:${TOP}px;width:${BW}px;text-align:${ALIGN}}
svg{display:block;overflow:visible}
svg text{font-family:${FONT}}
.sticker{display:inline-block;font-weight:700;line-height:${SLH}px;padding:${SPV}px ${SPH}px;color:${ON};background:${BG};border:5px solid #000;border-radius:999px;box-shadow:8px 8px 0 #000;transform:rotate(-3deg)}
.check{list-style:none;margin:0;padding:0;display:flex;flex-direction:${CDIR};justify-content:${CJUST};align-items:${CALIGN};gap:${CGAP}px}
.check li{display:inline-flex;align-items:center;gap:${CIG}px;background:${CBG};color:#fff;font-weight:700;font-size:${CFS}px;line-height:${CLH}px;padding:${CPV}px ${CPH}px;border:5px solid #000;border-radius:999px;box-shadow:8px 8px 0 #000;white-space:nowrap}
.check i{flex:none;display:block;width:${CCW}px;height:${CCH}px;border-right:${CBW}px solid #fff;border-bottom:${CBW}px solid #fff;transform:rotate(45deg);margin-top:-${CMT}px}
"""
)


def lay_out(paper: Paper, platform: Platform, copy: Copy, layers: bool, frame_url: str) -> Laid:
    """把一张封面的字排到纸面上，返回这一页的 HTML。会员与 agent 写的每一个字都转义过。"""
    height, margin = paper.height, paper.margin_x
    outline = paper.outline
    safe = paper.safe_width
    layout = copy.layout or paper.default
    check_layout(paper, platform, layout)
    poster = platform.style == POSTER
    palette = platform.palette
    base = round(paper.base * 0.78) if layout == "清单" else paper.base
    column = layout == COLUMN_LAYOUT
    block_width = round(safe * 0.56) if column else safe  # 分栏时字只占左边一栏，右边留给人物
    lines, size = fit_title(copy.title, block_width, base, outline)
    if not lines:
        raise CoverError("主标题是空的。给一句话当主标题（4–10 字）。")
    bold = max(4, round(size * 0.05))
    line_h = round(size * 1.16)
    centered = not column and layout != "巨字拆分"
    aligns = [("right" if index % 2 else "left") if layout == "巨字拆分" else ("left" if column else "center") for index in range(len(lines))]
    gap = round(base * 0.14)
    thin = max(5, round(outline * 0.45))

    # 标题上面的品牌名、标题下面的几样东西，一样一样量出高度来，整块才摆得准位置。
    brand_html = ""
    brand_height = 0
    if copy.brand:  # 品牌名做成标题上方的小字：跟文字整块待在一起，自然落在安全区里
        font = round(base * 0.24)
        brand_svg = text_svg([copy.brand], font, round(font * 1.4), thin, max(3, round(font * 0.05)), block_width, [aligns[0]], palette.sticker if poster else palette.title)
        brand_gap = round(base * 0.06)
        brand_html = f'<div style="margin-bottom:{brand_gap}px">{brand_svg}</div>'
        brand_height = round(font * 1.4) + 2 * thin + brand_gap
    body = brand_html + text_svg(lines, size, line_h, outline, bold, block_width, aligns, palette.title, copy.emphasis, palette.emphasis)
    below = ""
    below_height = 0
    sticker_font = round(base * 0.3)
    if copy.number:
        below += f'<div style="margin-top:{gap}px">{_number_svg(copy, base, outline, bold, block_width, not centered, palette)}</div>'
        below_height += gap + round(base * 1.2 * 1.2) + 2 * outline
    sticker_pad_v, sticker_pad_h = round(sticker_font * 0.28), round(sticker_font * 0.6)
    if copy.subtitle:
        if poster:  # 大字报：副标题做成一张贴纸
            below += f'<div style="margin-top:{gap}px"><span class="sticker">{escape(copy.subtitle)}</span></div>'
            below_height += gap + round(sticker_font * 1.3) + 2 * sticker_pad_v + 10
        else:
            font = round(base * 0.34)
            sub = text_svg([copy.subtitle], font, round(font * 1.4), thin, max(3, round(font * 0.05)), block_width, [aligns[0]], "#FFFFFF")
            below += f'<div style="margin-top:{gap}px">{sub}</div>'
            below_height += gap + round(font * 1.4) + 2 * thin
    values: dict[str, object] = {
        "W": paper.width,
        "H": height,
        "FONT": FONT_STACK,
        "FOCUS": copy.focus,
        "LEFT": margin,
        "TOP": 0,
        "BW": block_width,
        "ALIGN": "center" if centered else "left",
        "SLH": round(sticker_font * 1.3),
        "SPV": sticker_pad_v,
        "SPH": sticker_pad_h,
        "ON": palette.on_sticker,
        "BG": palette.sticker,
        "CDIR": "column",
        "CJUST": "center" if centered else "flex-start",
        "CALIGN": "center" if centered else "flex-start",
        "CGAP": 0,
        "CIG": 0,
        "CBG": palette.check,
        "CFS": 0,
        "CLH": 0,
        "CPV": 0,
        "CPH": 0,
        "CCW": 0,
        "CCH": 0,
        "CBW": 0,
        "CMT": 0,
    }
    if copy.items:
        font = round(base * 0.26)
        line = round(font * 1.3)
        pad_v, pad_h = round(font * 0.22), round(font * 0.6)
        pill = line + 2 * pad_v + 10
        item_gap = round(font * 0.5)
        icon = round(font * 0.26)
        widths = [text_width(item, font) + round(font * 0.2) + icon + 2 * pad_h + 10 for item in copy.items]
        row = paper.direction == FLAT and sum(widths) + item_gap * (len(widths) - 1) <= block_width
        below += f'<div style="margin-top:{gap}px"><ul class="check">' + "".join(f"<li><i></i>{escape(item)}</li>" for item in copy.items) + "</ul></div>"
        below_height += gap + (pill if row else pill * len(copy.items) + item_gap * (len(copy.items) - 1))
        values.update(
            CDIR="row" if row else "column",
            CGAP=item_gap,
            CIG=round(font * 0.2),
            CFS=font,
            CLH=line,
            CPV=pad_v,
            CPH=pad_h,
            CCW=round(icon * 0.5),
            CCH=icon,
            CBW=max(4, round(font * 0.13)),
            CMT=round(icon * 0.3),
        )

    block_height = line_h * len(lines) + 2 * outline + below_height + brand_height
    if layout in TOP_LAYOUTS:
        top = paper.top
    elif layout == "居中" or column:
        top = (height - block_height) // 2
    elif layout == "胸口":
        top = round(height * 0.62) - block_height // 2
    else:  # 底部
        top = height - paper.bottom - block_height
    values["TOP"] = min(max(top, paper.top), max(height - paper.bottom - block_height, paper.top))  # 整块落在安全区里

    mask = paper.mask if copy.mask is None else copy.mask
    masks = ""
    if layers:
        masks += f'<div class="mask" style="background:rgba(0,0,0,{mask / 100:.2f})"></div>'
        shade = SHADES.get(layout)
        if shade and not poster:
            masks += f'<div class="shade" style="background:{shade}"></div>'
    return Laid(
        f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>封面</title>
<style>
{COVER_CSS.substitute(values)}
</style>
</head>
<body>
<div class="cover">
<img class="frame" src="{frame_url}" alt="">
{masks}
<div class="block">
{body}
{below}
</div>
</div>
</body>
</html>
""",
        tuple(lines),
        size,
        layout,
        mask,
    )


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
    """读 PNG 的文件头量尺寸。不是 PNG 就抛 CoverError。"""
    try:
        head = path.read_bytes()[:24]
    except OSError as error:
        raise CoverError(f"读不出 {show(path)}（{error.strerror or error}）。") from error
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        raise CoverError(f"{path.name} 不是一张 PNG 图片。")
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
            raise CoverError(f"出图没做成：浏览器启动不了（{error.strerror or error}）。运行 env 看一眼浏览器在不在。") from error
        shutil.rmtree(profile, ignore_errors=True)
        if out.is_file():
            try:
                got = png_size(out)
            except CoverError as error:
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
    raise CoverError(f"出图没做成（{said}）。运行 env 看一眼浏览器在不在、是不是 Chrome 或 Edge；太旧的版本升一下再试。")


def data_url(data: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def browser_or_die() -> Path:
    """出图要的浏览器：没有就用中文说清怎么装，不往后走。"""
    browser = find_browser()
    if browser is None:
        raise CoverError("出图没做成。" + browser_advice())
    return browser


def brand_problem(brand: str, policy: Policy) -> str:
    """封面上的品牌名要跟账号档案一致（历史错误：Jack 的账号上写了「野蛮姐」）。没写品牌就不管。"""
    if brand and policy.brand and brand != policy.brand:
        return f"封面上的品牌名要跟账号档案一致：档案里写的是「{policy.brand}」，这里是「{brand}」。"
    return ""


def guard_copy(texts: Sequence[str], policy: Policy, force: bool, brand: str = "") -> None:
    """文案里照账号档案不该出现的写法（专名错写、会员自己禁的词、品牌写错）：拦下来，除非会员坚持（--照写）。"""
    problems = copy_problems(texts, policy)
    wrong_brand = brand_problem(brand, policy)
    if wrong_brand:
        problems.append(wrong_brand)
    if problems and not force:
        raise CoverError("文案有问题，没有出图：\n" + "\n".join(f"  - {problem}" for problem in problems) + "\n会员坚持要这样写（他给的字以他为准），加 --照写。")


def check_layout(paper: Paper, platform: Platform, layout: str) -> None:
    """这个版式在这张纸上有没有：没有就说清这一张能写哪几个。"""
    if layout not in paper.layouts:
        raise CoverError(f"没有「{layout}」这个版式。{platform.name}封面可以写：{'、'.join(paper.layouts)}。")


def paint(browser: Path, platform: Platform, paper: Paper, copy: Copy, layers: bool, frame: bytes, stem: str, workdir: Path) -> tuple[Path, Laid]:
    """排一张封面并截成 PNG：排好的页面与 PNG 都留在 workdir（想手改样式，改的就是那个页面）。"""
    laid = lay_out(paper, platform, copy, layers, data_url(frame))
    page = workdir / f"{stem}.html"
    atomic.write(page, laid.html.encode("utf-8"))
    png = workdir / f"{stem}.png"
    screenshot(browser, page, png, paper.width, paper.height, workdir)
    return png, laid


# ---- 工程：候选帧与联系单 ----


def default_project(video: Path) -> Path:
    """封面工程默认放在成片旁边（<名字>_封面/）。

    成片要是放在交付物目录里（工作台「审查页」里那一份），工程就不往那儿放——放到 ~/.mmb/cover-work/ 下，
    名字后面带上成片位置的一个短记号，不同目录里的同名成片不会撞。
    """
    home = Path.home()
    try:
        inside = deliverable.folder(home).resolve() in video.parent.resolve().parents
    except OSError:
        inside = False
    if not inside:
        return video.parent / f"{video.stem}_封面"
    digest = hashlib.sha1(str(video).encode("utf-8")).hexdigest()[:8]
    return home / ".mmb" / "cover-work" / f"{video.stem}-{digest}"


def require_project(given: str) -> Path:
    """封面工程：有 candidates.json 才算。"""
    folder = Path(given).expanduser()
    if not (folder / CANDIDATES_FILE).is_file():
        raise CoverError(f"{given} 还不是一个封面工程（里面没有 {CANDIDATES_FILE}）。先给成片抽候选帧：\n  {entry_name()} frames <成片>")
    return folder


def load_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise CoverError(f"找不到 {path.name}（{what}）。照工序来：上一步没做。") from error
    except ValueError as error:
        raise CoverError(f"{path.name} 不是合法的 JSON（{error}）。它被改坏了——照工序把这一步重跑。") from error


def save_json(path: Path, data: Any) -> None:
    atomic.write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def probe(video: Path) -> jianji.Probe:
    """量一条成片：时长、尺寸、方向。封面只取画面，成片有没有声音都不要紧。"""
    try:
        return jianji.probe_video(video, need_sound=False)
    except jianji.EditError as error:
        raise CoverError(f"这条成片量不出来：{error}") from error


def scene_times(video: Path) -> list[float]:
    """成片里镜头切换的时间（先缩小了再算，快）。算不出来就当没有切换，靠均匀采样。"""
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


def label_font() -> str | None:
    for place in [*LABEL_FONTS.get(sys.platform, []), *LABEL_FONTS_LINUX]:
        if Path(place).is_file():
            return place
    return None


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


def contact_sheet(project: Path, count: int) -> Path:
    """把候选帧拼成一张联系单，每张左上角标着它的编号（从左到右、从上到下）。

    机器上的 ffmpeg 不带 drawtext 时照样拼图，只是不写字（编号靠位置对号）。
    """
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
        raise CoverError(f"联系单没拼成（ffmpeg 说：{(done.stderr or '').strip()[-200:]}）。单张候选帧都在 {show(project / FRAMES_DIR)} 里，一张一张看也行。")
    return target


def frames(given: str, project_dir: str | None, redo: bool) -> str:
    """给一条成片抽候选帧、拼联系单。原始视频只读；挑帧是 agent 的活。"""
    require_ffmpeg()
    video = Path(given).expanduser()
    if not video.is_file():
        raise CoverError(f"找不到这条成片：{given}。把它的位置原样给我（可以拖拽文件到对话里）。")
    video = video.resolve()
    folder = Path(project_dir).expanduser() if project_dir else default_project(video)
    if (folder / CANDIDATES_FILE).is_file() and not redo:
        raise CoverError(f"这个成片的候选帧已经抽过了（{show(folder)}）。看联系单挑帧就行；确实要重抽（比如成片换了一版），加 --重抽。")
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
        raise CoverError("一张候选帧都没抽出来（ffmpeg 取帧没做成）。看看这条成片是不是坏的。")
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
            "说明": "联系单上从左到右、从上到下就是第 1 到第 N 张；单张原图在 frames/ 里。挑帧是人（agent）的活：看眼睛、表情、脸。",
        },
    )
    sheet = contact_sheet(folder, len(candidates))
    no_labels = "" if ffmpeg_has_drawtext() else "（这台机器的 ffmpeg 不带文字滤镜，联系单没有时间标签，按位置对号即可）"
    listed = "、".join(f"{pick['编号']} 号 {num(pick['时间'])} 秒（{pick['来源']}）" for pick in candidates)
    return "\n".join(
        [
            f"候选帧抽好了：{show(folder)}（成片只读，没动它）",
            f"  成片：{probed.display_width}×{probed.display_height} {probed.orientation}，{probed.duration:.1f} 秒",
            f"  候选 {len(candidates)} 张；联系单：{show(sheet)}（从左到右、从上到下就是第 1 到第 {len(candidates)} 张；单张原图在 frames/ 里，看不清就单看）{no_labels}",
            f"  位置：{listed}",
            "",
            "接下来是你的活（脚本替不了）：亲眼看联系单，挑帧——",
            "- 眼睛睁开、表情自然、脸完整（没被画面边裁掉、没转过去、没糊）；闭眼的、说到一半咧嘴的不要。",
            "- 竖版和横版可以不是同一帧：横版人物要略偏右、保留上半身，不能只截一个头；看不准就单看那一张原图。",
            "- 记下第几号，交给 render（--竖帧 N、--横帧 M）。",
        ]
    )


# ---- render：出封面与封面页 ----


@dataclass(frozen=True)
class Order:
    """这一趟要出什么：哪几个方向各用第几号候选帧、什么字、怎么排。"""

    titles: tuple[str, ...]
    frames: dict[str, int] = field(default_factory=dict)
    subtitle: str = ""
    items: tuple[str, ...] = ()
    number: str = ""
    number_note: str = ""
    emphasis: str = ""
    layout: str = ""
    focus: dict[str, str] = field(default_factory=dict)
    mask: int | None = None
    layers: bool | None = None
    brand: str = ""
    record: str = ""
    checked: str = ""
    force: bool = False
    project: str = ""


def file_stem(direction: str, index: int) -> str:
    """封面的文件名（不带后缀）：主标题的那张叫「竖版」，候选标题的叫「竖版-候选2」。"""
    return f"{direction}版" if index == 0 else f"{direction}版-候选{index + 1}"


def upscale(probed_w: int, probed_h: int, paper: Paper) -> float:
    """把这一帧裁成纸面的比例之后，要放大几倍才铺得满：大于 1 就是在放大，会软。"""
    ratio = paper.width / paper.height
    if probed_w <= 0 or probed_h <= 0:
        return 1.0
    if probed_w / probed_h > ratio:
        visible_w, visible_h = probed_h * ratio, float(probed_h)
    else:
        visible_w, visible_h = float(probed_w), probed_w / ratio
    return max(paper.width / visible_w, paper.height / visible_h)


def existing(home: Path, skill: str) -> dict[str, list[tuple[int, str]]]:
    """已经出过的封面页：工程的位置 → 各版（版本号，编号）。"""
    found: dict[str, list[tuple[int, str]]] = {}
    root = deliverable.folder(home) / skill
    if not root.is_dir():
        return found
    for manifest_path in sorted(root.glob("*/manifest.json")):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("工程"), str) and isinstance(data.get("版本"), int):
            found.setdefault(data["工程"], []).append((data["版本"], str(data.get("编号", ""))))
    return found


def versions_of(home: Path, skill: str, serial: str) -> list[int]:
    """同一个编号已经出过哪几版。"""
    root = deliverable.folder(home) / skill
    found = []
    if root.is_dir():
        for folder in root.glob(f"{serial}-v*"):
            tail = folder.name.split("-v", 1)[1]
            if tail.isdigit():
                found.append(int(tail))
    return sorted(found)


def next_serial(home: Path, skill: str) -> str:
    """下一份封面页的编号：现有最大的加一，至少从 001 起。"""
    root = deliverable.folder(home) / skill
    numbers = []
    if root.is_dir():
        for folder in root.glob("*-v*"):
            head = folder.name.split("-v", 1)[0]
            if head.isdigit():
                numbers.append(int(head))
    return f"{max(numbers, default=0) + 1:03d}"


def merge_cover(old: str | None, skill: str, new: str) -> str:
    """内容记录里「封面」一栏：一个平台一项，同一个平台只留最新的一版；各项之间用「；」隔开。"""
    return shipin.merge_link(old, f"/{skill}/", new)


def find_record(home: Path, video: Path) -> str:
    """这条成片的内容记录（brain/shipin/ 的编号）：成片是审查页里那一份，或者就在剪口播的工程里。

    对得上好几条、或者一条都对不上，就当没有——宁可说「没找到」，不替会员猜。
    """
    root = shipin.folder(home)
    if not root.is_dir():
        return ""
    try:
        where = video.resolve().parent
    except OSError:
        return ""
    hits: list[str] = []
    for page in sorted(root.glob("*.md")):
        if not page.stem.isdigit():
            continue
        linked = brain.read_field(page, "成片")
        if not linked:
            continue
        spot = home / ".mmb" / linked
        if spot.parent == where:
            hits.append(page.stem)
            continue
        try:
            data = json.loads((spot.parent / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("工程"), str) and Path(data["工程"]) == where:
            hits.append(page.stem)
    return hits[0] if len(hits) == 1 else ""


def claim_cover_project(
    home: Path,
    explicit: str,
    record: str,
    fallback_title: str,
    platform: str,
    existing_project: str = "",
) -> str:
    """这张封面挂到哪个项目：显式指定优先，其次内容记录挂的项目、旧清单里的项目，最后按标题找/建。"""
    record_project = ""
    record_title = ""
    record_platform = platform
    if record:
        page = shipin.page_path(home, record)
        if page.is_file():
            record_project = brain.read_field(page, "项目") or ""
            record_title = brain.read_field(page, "标题") or ""
            record_platform = brain.read_field(page, "平台") or platform
    chosen = explicit.strip() or record_project or existing_project.strip()
    title_identity = record_title or fallback_title
    try:
        project = xiangmu.claim(home, project=chosen, title=title_identity, platform=record_platform)
    except xiangmu.XiangmuError as error:
        raise CoverError(str(error)) from error
    return project.serial if project is not None else ""


def resolve_record(home: Path, asked: str, video: Path) -> str:
    """这次该关联哪条内容记录：agent 指定了就认它的（不存在就报错），没指定就去找。"""
    if asked:
        if not shipin.page_path(home, asked).is_file():
            raise CoverError(
                f"没有编号 {asked} 的内容记录（{show(shipin.page_path(home, asked))}）。内容记录是剪口播出审查页时建的，编号就是它的文件名。"
            )
        return asked
    return find_record(home, video)


PAGE_CSS = """
body{margin:0 0 56px;background-color:var(--paper);color:var(--ink);font:15px/1.75 var(--body)}
header{padding:20px 26px 16px;background:var(--card);border-bottom:1.5px solid var(--line-strong)}
h1{margin:4px 0 0;font-size:clamp(28px,3.2vw,38px);line-height:1.15}
h2{margin:24px 0 12px;font-size:22px;line-height:1.25}
.meta{margin:7px 0 0;color:var(--muted);font-size:13.5px}
main{padding:0 26px}
.board{display:flex;flex-wrap:wrap;gap:22px;align-items:flex-start}
figure{margin:0}
.one{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:12px;box-shadow:var(--shadow-hard)}
.one img{display:block;height:540px;width:auto;max-width:100%;background:#000;border-radius:10px}
figcaption{margin-top:10px;font-size:13.5px;color:var(--muted);max-width:440px;line-height:1.65}
figcaption b{color:var(--ink);font-weight:700}
.tiny{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:12px;box-shadow:var(--shadow-hard)}
.tiny img{display:block;width:100%;height:auto;background:#000;border:1px solid var(--line-strong);border-radius:6px}
.tiny .s{width:120px}
.tiny .m{width:240px;margin-left:16px}
.tiny .s,.tiny .m{display:inline-block;vertical-align:bottom}
.notes{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:18px 22px;margin:26px 0 0;box-shadow:var(--shadow-hard)}
.notes h2{margin:0 0 10px;font-size:20px}
.notes ul{margin:0;padding-left:22px}
.notes li{margin:6px 0}
.notes b{color:var(--ink)}
@media (max-width:760px){header,main{padding-left:14px;padding-right:14px}.one img{height:auto;max-height:540px}}
"""


def page_html(
    platform: Platform,
    title: str,
    serial: str,
    version: int,
    source_name: str,
    entries: Sequence[Mapping[str, Any]],
    checked: str,
) -> str:
    """封面页：把这一版的封面摆出来（原样、缩略图），底下写清它是怎么来的。自包含；封面图是同一个目录里的文件。"""
    board = []
    thumbs = []
    for entry in entries:
        file = escape(str(entry["路径"]), quote=True)
        shown = " / ".join(str(line) for line in entry.get("标题行", [])) or str(entry["标题"])
        label = f"{entry['方向']}版 {entry['尺寸']}（{entry.get('比例', '')}）" + ("" if entry.get("候选", MAIN) == MAIN else f" · {entry['候选']}标题")
        board.append(
            f'<figure class="one"><img src="{file}"><figcaption><b>{escape(label)}</b><br>{escape(shown)}<br>'
            f"取帧 {escape(num(float(entry['取帧时间'])))} 秒 · 版式 {escape(str(entry['版式']))} · 蒙版 {int(entry['蒙版'])}%"
            + ("" if entry.get("三层") else "（三层已关，字靠描边）")
            + "</figcaption></figure>"
        )
        thumbs.append(f'<figure class="tiny"><div class="s"><img src="{file}"></div><div class="m"><img src="{file}"></div><figcaption>{escape(str(entry["方向"]))}版：缩略图下的样子</figcaption></figure>')
    copies: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if entry.get("候选", MAIN) in seen:
            continue
        seen.add(str(entry.get("候选", MAIN)))
        label = "主标题" if entry.get("候选", MAIN) == MAIN else str(entry["候选"])
        line = f"{entry['标题']}（{label}）"
        if entry.get("副标题"):
            line += f"，副标题：{entry['副标题']}"
        copies.append(line)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{theme.logo_data_uri()}">
<title>{escape(title)}</title>
<style>
{theme.css(True)}{PAGE_CSS}
</style>
</head>
<body>
<header class="dlv-bar"><div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt=""><b>Make Money Buddy</b><em>封面</em></div><div class="spacer"></div><span class="meta">第 {version} 版 · {brain.today()}</span></header>
<header>
<h1>{escape(title)}</h1>
<p class="meta">编号 {escape(serial)} · 第 {version} 版 · {brain.today()} · {escape(platform.name)} · 成片：{escape(source_name)}</p>
<p class="meta">封面图就在这个目录里，发{platform.name}的时候直接用。想改字、换一帧、换个排法：回到对话里说一声就行，不用从头重做。</p>
</header>
<main>
<section>
<h2>这一版的封面</h2>
<div class="board">
{chr(10).join(board)}
</div>
</section>
<section>
<h2>缩小了看</h2>
<div class="board">
{chr(10).join(thumbs)}
</div>
</section>
<section class="notes">
<h2>这张封面是怎么来的</h2>
<ul>
<li><b>字是自动排上去的，不是手画的</b>：底图取自成片里的那一帧，上面盖一层黑色半透明蒙版，再排字。</li>
<li><b>文案</b>：{escape("；".join(copies))}（会员给了字就用会员的；没给就先出几个候选给会员挑）。</li>
<li><b>同主题爆款校验</b>：{escape(checked)}</li>
</ul>
</section>
</main>
</body>
</html>
"""


CHECK_CSS = Template(
    """html,body{margin:0;background:#f6f8fa;font-family:${FONT}}
*{box-sizing:border-box}
.page{position:relative;width:${W}px;height:${H}px}
.cell,.win,.thumbs{position:absolute}
.win{overflow:hidden;background:#000;outline:2px solid #d0d7de}
.win img{display:block}
.band{position:absolute;background:rgba(255,0,0,.34);border:1px dashed rgba(255,0,0,.8)}
.tag{position:absolute;left:0;bottom:-34px;font-size:20px;line-height:26px;color:#24292f;white-space:nowrap}
.thumbs{white-space:nowrap;font-size:0}
.thumbs img{display:inline-block;vertical-align:top;background:#000;border:1px solid #d0d7de}
"""
)


def check_page(items: Sequence[tuple[str, Paper]]) -> tuple[str, int, int]:
    """自查图的一页：每张封面按一半大小摆开，安全区之外标红；下一排是缩略图。给 agent 亲眼看的，不进交付。"""
    scale = 0.5
    gap, pad, label = 24, 24, 40
    cells = [(name, paper, round(paper.width * scale), round(paper.height * scale)) for name, paper in items]
    width = pad + sum(cell[2] for cell in cells) + gap * (len(cells) - 1) + pad
    row1 = max(cell[3] for cell in cells) + label
    thumbs_width = 120 + 16 + 240
    width = max(width, pad + len(cells) * (thumbs_width + gap) - gap + pad)
    tall = max(round(240 * cell[1].height / cell[1].width) for cell in cells) + label
    height = pad + row1 + gap + tall + pad
    parts: list[str] = []
    x = pad
    for name, paper, cell_w, cell_h in cells:
        left, top, bottom = round(paper.margin_x * scale), round(paper.top * scale), round(paper.bottom * scale)
        parts.append(
            f'<div class="cell" style="left:{x}px;top:{pad}px;width:{cell_w}px;height:{cell_h}px">'
            f'<div class="win" style="left:0;top:0;width:{cell_w}px;height:{cell_h}px">'
            f'<img src="{escape(name, quote=True)}" style="width:{paper.width}px;height:{paper.height}px;transform:scale({scale});transform-origin:0 0">'
            f'<i class="band" style="left:0;top:0;right:0;height:{top}px"></i>'
            f'<i class="band" style="left:0;bottom:0;right:0;height:{bottom}px"></i>'
            f'<i class="band" style="left:0;top:{top}px;bottom:{bottom}px;width:{left}px"></i>'
            f'<i class="band" style="right:0;top:{top}px;bottom:{bottom}px;width:{left}px"></i>'
            f'</div>'
            f'<span class="tag">{paper.direction}版 {paper.size} · 安全区之外标红</span></div>'
        )
        x += cell_w + gap
    x = pad
    for name, paper, _, _ in cells:
        small, big = round(120 * paper.height / paper.width), round(240 * paper.height / paper.width)
        parts.append(
            f'<div class="thumbs" style="left:{x}px;top:{pad + row1 + gap}px;width:{thumbs_width}px;height:{big}px">'
            f'<img src="{escape(name, quote=True)}" style="width:120px;height:{small}px">'
            f'<img src="{escape(name, quote=True)}" style="width:240px;height:{big}px;margin-left:16px">'
            f'<span class="tag">缩略图：左≈作品列表里的大小，右≈信息流半屏</span></div>'
        )
        x += thumbs_width + gap
    css = CHECK_CSS.substitute(FONT=FONT_STACK, W=width, H=height)
    return f'<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8"><style>{css}</style></head><body><div class="page">{"".join(parts)}</div></body></html>', width, height


def render(home: Path, platform: str, given: str, order: Order) -> str:
    """照 agent 挑的帧和文案出封面，写成交付物「封面页」，顺手更新内容记录与工作日志。"""
    spec = PLATFORMS[platform]
    project = require_project(given)
    papers = {direction: spec.paper(direction) for direction in order.frames}
    for paper in papers.values():  # 先把版式核了，再去动环境
        if order.layout:
            check_layout(paper, spec, order.layout)
    data = load_json(project / CANDIDATES_FILE, "候选帧")
    picks = {int(pick["编号"]): pick for pick in data.get("候选", []) if isinstance(pick, dict)}
    for direction, number in order.frames.items():
        if number not in picks:
            raise CoverError(f"没有第 {number} 号候选帧（一共 {len(picks)} 张）。照联系单上的编号写 --{direction}帧。")
    browser = browser_or_die()
    policy = read_policy(brain.folder(home))
    layers = policy.layers if order.layers is None else order.layers
    guard_copy([*order.titles, order.subtitle, *order.items, order.number_note], policy, order.force, order.brand)
    notes = [note for note in (title_note(title) for title in order.titles) if note] + item_notes(order.items) + list(policy.notes)

    source = Path(str(data.get("视频", "")))
    output = project / OUTPUT_DIR
    output.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    files: dict[str, Path] = {}
    for index, title in enumerate(order.titles):
        for direction, number in order.frames.items():
            paper = papers[direction]
            frame_file = project / str(picks[number]["文件"])
            try:
                frame = frame_file.read_bytes()
            except OSError as error:
                raise CoverError(f"候选帧 {show(frame_file)} 读不出来（{error.strerror or error}）。重新运行 frames --重抽。") from error
            copy = Copy(
                title=title,
                subtitle=order.subtitle,
                items=order.items,
                number=order.number,
                number_note=order.number_note,
                emphasis=order.emphasis,
                brand=order.brand,
                layout=order.layout or paper.default,
                focus=order.focus.get(direction, "50% 30%" if direction == UPRIGHT else "50% 25%"),
                mask=order.mask,
            )
            stem = file_stem(direction, index)
            png, laid = paint(browser, spec, paper, copy, layers, frame, stem, output)
            entries.append(
                {
                    "方向": direction,
                    "路径": f"{stem}.png",
                    "宽": paper.width,
                    "高": paper.height,
                    "尺寸": paper.size,
                    "比例": paper.ratio,
                    "取帧源": str(source),
                    "取帧时间": picks[number]["时间"],
                    "取帧": f"取帧-{direction}.jpg",
                    "候选帧": number,
                    "标题": title,
                    "标题行": list(laid.lines),
                    "副标题": order.subtitle,
                    "清单": list(order.items),
                    "数字": order.number,
                    "数字说明": order.number_note,
                    "强调": order.emphasis,
                    "版式": laid.layout,
                    "取景": copy.focus,
                    "蒙版": laid.mask,
                    "三层": layers,
                    "品牌": order.brand,
                    "候选": MAIN if index == 0 else f"候选{index + 1}",
                }
            )
            files[f"{stem}.png"] = png
            files[f"取帧-{direction}.jpg"] = frame_file
            zoom = upscale(int(data.get("宽", 0)), int(data.get("高", 0)), paper)
            if zoom > 1.15:
                notes.append(f"{direction}版是裁出来再放大的（约 {zoom:.1f} 倍），会有一点软：想更清楚就挑人物在画面里占得大的那一帧。")

    known = existing(home, spec.skill)
    versions = [version for version, _ in known.get(str(project), [])]
    serial = max(known[str(project)], key=lambda item: item[0])[1] if str(project) in known else next_serial(home, spec.skill)
    version = max(versions, default=0) + 1
    record = resolve_record(home, order.record, source)
    project_serial = claim_cover_project(home, order.project, record, source.stem, spec.name)
    title = f"《{source.stem}》{spec.name}封面"
    pages = [f"brain/shipin/{record}.md"] if record else []
    checked = order.checked or "没做：没说明（会员给了字就不必检索；AI 拟的字要写明参考了什么，或者为什么没检索）"
    html = page_html(spec, title, serial, version, source.name, entries, checked)
    manifest: dict[str, Any] = {
        "标题": title,
        "类型": TYPE,
        "日期": brain.today(),
        "入口文件": ENTRY,
        "skill": spec.skill,
        "版本": version,
        "编号": serial,
        "大脑页面": pages,
        "摘要": f"《{order.titles[0].replace('|', '')}》{'、'.join(f'{direction}版' for direction in order.frames)}",
        "平台": spec.name,
        "成片": str(source),
        "工程": str(project),
        "爆款校验": checked,
        "封面": entries,
    }
    if project_serial:
        manifest["项目"] = project_serial
    try:
        placed = deliverable.write(home, spec.skill, f"{serial}-v{version}", manifest, html, files=files)
    except deliverable.DeliverableError as error:
        raise CoverError(str(error)) from error
    attach_cover_project(home, project_serial, placed, record)

    # 自查图：安全区标红 + 缩略图。它只是给 agent 看的，出不来不该挡住已经交出去的封面。
    check_note = ""
    try:
        check_dir = project / CHECK_DIR
        check_dir.mkdir(parents=True, exist_ok=True)
        markup, width, height = check_page([(f"../{OUTPUT_DIR}/{entry['路径']}", papers[str(entry['方向'])]) for entry in entries])
        check_file = check_dir / "检查.html"
        check_file.write_text(markup, encoding="utf-8")
        screenshot(browser, check_file, check_dir / CHECK_FILE, width, height, project)
        check_note = f"  自查图：{show(check_dir / CHECK_FILE)}（安全区之外标了红；下一排是缩略图）"
    except (CoverError, OSError) as error:
        check_note = f"  注意：自查图没出成（{error}）。那就直接看每一张 PNG。"

    shown = "\n".join(
        f"  - {entry['方向']}版 {entry['尺寸']}（{entry['比例']}）：取第 {entry['候选帧']} 号候选帧（{num(float(entry['取帧时间']))} 秒），"
        f"标题「{entry['标题']}」，版式 {entry['版式']}" + ("" if entry["候选"] == MAIN else f"（{entry['候选']}标题）")
        for entry in entries
    )
    lines = [
        f"封面出好了：{title}，第 {version} 版",
        f"  封面页：{show(placed)}（运行 {entry_command('workbench')} 打开工作台，左边菜单的「封面页」里就是；封面图是目录里的 PNG）",
        shown,
        check_note,
        link_record(home, record, spec, placed, source.stem, order.titles[0], version, project_serial),
        log_entry(home, spec, source.stem, order.titles[0], entries, version),
        *[f"  注意：{note}" for note in notes],
        "",
        "接下来是你的活（脚本替不了）——亲眼看图，过了才给会员：",
        "- 睁眼、表情自然、脸完整；标题没压脸（压了就换版式，或者用 --取景 挪一挪画面，重出一版）。",
        "- 安全区：自查图上标红的地方没有标题、没有脸。",
        "- 缩略图：缩到列表那么大，主标题还认得出来；认不出就把字改短、改大。",
        "- 字一个没错（专名照账号档案），没有「待定」这类没写完的字；同主题爆款校验做了就是做了、没做就说没做。",
        "会员要改字：rewrite <封面页目录> --标题 …（不重新取帧，旧的一版不动）。",
    ]
    return "\n".join([line for line in lines if line != ""])


def link_record(
    home: Path,
    record: str,
    spec: Platform,
    placed: Path,
    stem: str,
    title: str,
    version: int,
    project: str = "",
) -> str:
    """把内容记录的「封面」指向这一版封面页，时间线追加一条。阶段不动：做封面不是主线循环里的一格。"""
    if not record:
        return "  内容记录：这次没有关联——没有内容记录对得上这条成片（brain/shipin/ 里找不到）；要关联就带上 --记录 编号重出一版。"
    page = shipin.page_path(home, record)
    try:
        rel = placed.relative_to(home / ".mmb").as_posix()
        old = brain.read_field(page, "封面")
        fields: dict[str, str] = {"封面": merge_cover(old, spec.skill, rel)}
        if project and (brain.read_field(page, "项目") or "") != project:
            fields["项目"] = project
        shipin.update(page, fields, f"{brain.today()} {spec.name}封面：给《{stem}》出了封面《{title.replace('|', '')}》，封面页第 {version} 版。")
    except (shipin.ShipinError, brain.BrainError, ValueError) as error:
        return f"  注意：内容记录没更新（{error}）。封面页已经出好了；要关联，带上 --记录 编号重出一版。"
    return f"  内容记录：{show(page)} 的「封面」已更新（阶段没动）"


def attach_cover_project(home: Path, project: str, placed: Path, record: str = "") -> None:
    """把封面页清单（和它关联的内容记录）挂到项目上。"""
    if not project:
        return
    try:
        xiangmu.attach(home, project, manifest=placed / deliverable.MANIFEST)
        if record:
            xiangmu.attach(home, project, brain_page=f"brain/shipin/{record}.md")
    except xiangmu.XiangmuError as error:
        raise CoverError(f"封面页出好了，但项目页没挂上：{error}") from error


def log_entry(home: Path, spec: Platform, stem: str, title: str, entries: Sequence[Mapping[str, Any]], version: int) -> str:
    """做完一趟完整的工序，在工作日志里留一条。留痕是顺手的一步，记不上也不挡住正事。"""
    directions = "、".join(f"{direction}版" for direction in DIRECTIONS if any(entry["方向"] == direction for entry in entries))
    try:
        brain.log(home, f"{spec.name}封面", f"给《{stem}》出了{spec.name}封面《{title.replace('|', '')}》（{directions}），封面页第 {version} 版")
    except brain.BrainError as error:
        return f"  注意：工作日志没记上（{error}），不影响封面；跟会员说一声，问问就看不到「最近做了封面」这一条。"
    return ""


# ---- rewrite：改文案不重做 ----


def resolve_page(home: Path, spec: Platform, given: str) -> Path:
    """要改的是哪一版封面页：给目录就是它；只给编号（如 001）就是那个编号最新的一版。"""
    root = deliverable.folder(home) / spec.skill
    if re.fullmatch(r"\d{3,}", given.strip()):
        latest = max(versions_of(home, spec.skill, given.strip()), default=0)
        if not latest:
            raise CoverError(f"没有编号 {given.strip()} 的{spec.name}封面页（{show(root)} 里没找到）。把 render 打印的「封面页」位置原样给我，或者只给它的编号。")
        return root / f"{given.strip()}-v{latest}"
    target = Path(given).expanduser()
    data: Any = None
    if (target / "manifest.json").is_file():
        try:
            data = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
    if not isinstance(data, dict) or data.get("skill") != spec.skill:
        raise CoverError(
            f"{given} 不是{spec.name}封面的封面页（里面没有这一页的清单，或者它不是 {spec.skill} 做的）。"
            "把 render 打印的「封面页」位置原样给我，或者只给它的编号（如 001）。"
        )
    return target


def rewrite(home: Path, platform: str, given: str, order: Order) -> str:
    """改文案不重做：照封面页里记着的取帧、版式、蒙版重出一版。不重新取帧，旧的一版一个字节不动。"""
    spec = PLATFORMS[platform]
    base = resolve_page(home, spec, given)
    manifest = load_json(base / "manifest.json", "封面清单")
    if not isinstance(manifest, dict):
        raise CoverError(f"{show(base / 'manifest.json')} 的内容应该是一个对象。它被改坏了——照工序重新 render。")
    changes: dict[str, Any] = {}
    if order.titles:
        changes["标题"] = order.titles[0]
    for name, value in (("副标题", order.subtitle), ("数字", order.number), ("数字说明", order.number_note), ("强调", order.emphasis), ("品牌", order.brand), ("版式", order.layout), ("爆款校验", order.checked)):
        if value:
            changes[name] = value
    if order.items:
        changes["清单"] = list(order.items)
    if order.mask is not None:
        changes["蒙版"] = order.mask
    if order.layers is not None:
        changes["三层"] = order.layers
    if not changes:
        raise CoverError("rewrite 要至少改一样：--标题 / --副标题 / --清单 / --版式 / --蒙版 / --三层 / --品牌。只说「重做」不算改。")
    everything = [entry for entry in manifest.get("封面", []) if isinstance(entry, dict)]
    main_entries = [entry for entry in everything if entry.get("候选", MAIN) == MAIN]
    if not main_entries:
        raise CoverError(f"这个封面页的清单里没记着封面（没有「封面」一栏），改不了。照工序重新 render。")
    for entry in main_entries:
        if "版式" in changes:
            check_layout(spec.paper(str(entry["方向"])), spec, str(changes["版式"]))
    browser = browser_or_die()
    policy = read_policy(brain.folder(home))
    guard_copy([str(value) for key, value in changes.items() if key in ("标题", "副标题", "清单")], policy, order.force, str(changes.get("品牌", "")))
    notes = [title_note(str(changes["标题"]))] if "标题" in changes else []
    pages = [str(page) for page in manifest.get("大脑页面", []) if isinstance(page, str)]
    record = ""
    for brain_page in pages:
        found = re.search(r"brain/shipin/(\d+)\.md$", brain_page)
        if found:
            record = found.group(1)
            break
    source = Path(str(manifest.get("成片", "")))
    project_serial = claim_cover_project(
        home,
        order.project,
        record,
        source.stem,
        spec.name,
        existing_project=str(manifest.get("项目", "")),
    )

    def _shown(key: str, value: Any) -> str:
        return "、".join(str(item) for item in value) if key == "清单" else str(value)

    changed_lines = [f"{key}「{_shown(key, main_entries[0].get(key, ''))}」→「{_shown(key, value)}」" for key, value in changes.items() if key != "爆款校验"]
    if "爆款校验" in changes:
        changed_lines.append(f"爆款校验改成「{changes['爆款校验']}」")

    work = Path(tempfile.mkdtemp(prefix="mmb-fengmian-"))
    try:
        entries: list[dict[str, Any]] = []
        files: dict[str, Path] = {}
        for entry in everything:
            direction = str(entry["方向"])
            paper = spec.paper(direction)
            merged = {**entry, **changes}
            if entry.get("候选", MAIN) != MAIN:
                merged["标题"] = entry["标题"]  # 候选是会员还没挑的那几路：主标题改了不带走它们
            frame_file = base / str(entry["取帧"])
            try:
                frame = frame_file.read_bytes()
            except OSError as error:
                raise CoverError(f"这一版封面页里的取帧 {show(frame_file)} 读不出来（{error.strerror or error}）。取帧没了就只能重新 frames 挑帧。") from error
            copy = Copy(
                title=str(merged.get("标题", "")),
                subtitle=str(merged.get("副标题", "")),
                items=tuple(str(item) for item in merged.get("清单", [])),
                number=str(merged.get("数字", "")),
                number_note=str(merged.get("数字说明", "")),
                emphasis=str(merged.get("强调", "")),
                brand=str(merged.get("品牌", "")),
                layout=str(merged.get("版式", paper.default)),
                focus=str(merged.get("取景", "50% 30%")),
                mask=int(merged.get("蒙版", paper.mask)),
            )
            stem = str(entry["路径"]).removesuffix(".png")
            png, laid = paint(browser, spec, paper, copy, bool(merged.get("三层", True)), frame, stem, work)
            entries.append({**merged, "标题行": list(laid.lines), "版式": laid.layout, "蒙版": laid.mask, "三层": bool(merged.get("三层", True))})
            files[str(entry["路径"])] = png
            files[str(entry["取帧"])] = frame_file
        serial = str(manifest.get("编号", base.name.split("-v", 1)[0]))
        version = max(versions_of(home, spec.skill, serial), default=0) + 1
        title = str(manifest.get("标题", f"《{source.stem}》{spec.name}封面"))
        checked = str(manifest.get("爆款校验", ""))
        html = page_html(spec, title, serial, version, source.name, entries, checked)
        main_title = str(entries[0].get("标题", "")).replace("|", "") if entries else ""
        made = "、".join(f"{entry['方向']}版" for entry in entries)
        fresh: dict[str, Any] = {
            **manifest,
            "日期": brain.today(),
            "版本": version,
            "摘要": f"《{main_title}》{made}",
            "爆款校验": checked,
            "封面": entries,
            "改过": {"上一版": int(manifest.get("版本", 0)), "改了": changed_lines},
        }
        if project_serial:
            fresh["项目"] = project_serial
        else:
            fresh.pop("项目", None)
        placed = deliverable.write(home, spec.skill, f"{serial}-v{version}", fresh, html, files=files)
    except deliverable.DeliverableError as error:
        raise CoverError(str(error)) from error
    finally:
        shutil.rmtree(work, ignore_errors=True)

    attach_cover_project(home, project_serial, placed, record)
    shown = "\n".join(
        f"  - {entry['方向']}版 {entry['尺寸']}：标题「{entry['标题']}」，版式 {entry['版式']}（还是第 {entry['候选帧']} 号候选帧，{num(float(entry['取帧时间']))} 秒）"
        for entry in entries
    )
    record_note = (
        link_record(home, record, spec, placed, source.stem, main_title, version, project_serial)
        if record
        else "  内容记录：这一版封面页原本就没关联内容记录，照旧。"
    )
    log_note = ""
    try:
        brain.log(home, f"{spec.name}封面", f"把《{source.stem}》的{spec.name}封面改成《{main_title}》，封面页第 {version} 版")
    except brain.BrainError as error:
        log_note = f"  注意：工作日志没记上（{error}），不影响封面页。"
    return "\n".join(
        [
            f"封面改好了（没有重新取帧）：{title}，第 {version} 版",
            f"  封面页：{show(placed)}（上一版 {show(base)} 原样留着）",
            "  改了：" + "；".join(changed_lines),
            shown,
            record_note,
            *([log_note] if log_note else []),
            *[f"  注意：{note}" for note in notes],
            "",
            "还是要亲眼看图：字变了，长短就变了——看一眼标题压没压脸、缩略图读不读得出。",
        ]
    )


# ---- 生图版（小红书封面）：拼提示词，交给宿主自带的生图工具；出好的图存成封面页 ----

STYLES_FILE = "styles.json"
PROMPT_FILE = "生图提示词.md"
GENERATED_IMAGE = "生图.png"


@dataclass(frozen=True)
class GeneratedOrder:
    """生图版的一张封面：标题、风格、人物照片与素材、已经出好的图。"""

    title: str
    style: str
    person: str
    materials: tuple[str, ...]
    image: str
    subtitle: str
    items: tuple[str, ...]
    number: str
    number_note: str
    project: str = ""
    record: str = ""


def load_styles(skill: Path) -> list[dict[str, str]]:
    """读小红书封面的 8 种生图风格（skill 目录里的 styles.json）。"""
    path = skill / STYLES_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise CoverError(f"生图风格表 {show(path)} 读不出来（{error.strerror or error}）。") from error
    except ValueError as error:
        raise CoverError(f"生图风格表 {show(path)} 不是合法的 JSON：{error}。") from error
    styles = data.get("风格") if isinstance(data, dict) else None
    if not isinstance(styles, list) or not styles:
        raise CoverError(f"生图风格表 {show(path)} 里一个风格都没有。")
    out: list[dict[str, str]] = []
    for number, item in enumerate(styles, start=1):
        if not isinstance(item, dict):
            raise CoverError(f"生图风格表 {show(path)} 里第 {number} 个风格不是一段设置。")
        missing = [key for key in ("名字", "适合", "画面", "提示词") if not str(item.get(key, "")).strip()]
        if missing:
            raise CoverError(f"生图风格表 {show(path)} 里第 {number} 个风格缺了：{'、'.join(missing)}。")
        out.append({key: str(item[key]) for key in ("名字", "适合", "画面", "提示词")})
    return out


def build_prompt(style: Mapping[str, str], order: GeneratedOrder, unified: bool = False) -> str:
    """把风格模板、标题、人物/素材与清单拼成一段能直接交给生图工具的提示词。"""
    if unified:
        text = style["提示词"]
        replacements = {
            "{标题}": order.title.replace("|", " "),
            "{副标题}": order.subtitle,
            "{素材}": "参考图里的产品证据只作为本次授权的截图、录屏或素材使用。" if order.materials else "",
        }
        for key, value in replacements.items():
            text = text.replace(key, value)
        return (
            "# 封面生图提示词\n\n"
            f"**风格**：{style['名字']}（{style['适合']}）\n"
            f"**标题**：{order.title}\n\n"
            "## 提示词\n\n"
            f"{text}\n\n"
            "## 出图后检查\n\n"
            "- 竖版 3:4、横版 4:3 各生成一次，横版不能由竖版裁切。\n"
            "- 标题、副标题、标签逐字准确；人物像本人，皮肤平滑，没有皱纹和眼袋。\n"
            "- 表情夸张但仍是轻量微卡通；不能像真人照片贴纸。\n"
        )
    person = (
        "参考图1的人物五官特征，保持人物一致性，真人半身出镜。"
        if order.person
        else "画面以文字与图形为主，不要凭空画一个真人。"
    )
    materials = (
        "参考图2（以及后面的图）的素材，作为截图、产品图或贴纸放进去，不要变形。"
        if order.materials
        else ""
    )
    items = "配 3 条绿色勾选清单：" + "、".join(order.items[:3]) + "。" if order.items else ""
    subtitle = f"标题下面加一行小字：{order.subtitle}。" if order.subtitle else ""
    text = style["提示词"]
    for key, value in (("{人物}", person), ("{素材}", materials), ("{清单}", items), ("{副标题}", subtitle)):
        text = text.replace(key, value)
    text = (
        text.replace("{标题}", order.title.replace("|", " "))
        .replace("{数字}", order.number)
        .replace("{数字说明}", order.number_note)
    )
    return (
        "# 小红书封面生图提示词\n\n"
        f"**风格**：{style['名字']}（{style['适合']}）\n"
        f"**标题**：{order.title}\n"
        "**比例**：3:4 竖版\n\n"
        "## 提示词（整段复制给生图工具）\n\n"
        f"{text}\n\n"
        "## 出图后检查\n\n"
        "- 比例是 3:4；标题字一个没错。\n"
        "- 人物的脸没被字挡住，手和脸正常。\n"
        "- 没有「待定」这类没写完的字。\n"
    )


GENERATED_CSS = """
main.sheet{max-width:820px;margin:30px auto 64px;padding:38px 42px 34px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);box-shadow:var(--shadow-hard-lg)}
h1{margin:0 0 6px;font-size:clamp(28px,4vw,38px);line-height:1.18}
.meta{color:var(--muted);font-size:13.5px;margin:0 0 18px}
figure{margin:0 0 18px}
img{width:100%;border-radius:16px;display:block;border:1.5px solid var(--line-strong);box-shadow:var(--shadow-hard)}
figcaption{color:var(--muted);font-size:12.5px;margin-top:8px;text-align:center}
pre{white-space:pre-wrap;word-break:break-word;background:var(--paper);border:1.5px solid var(--line-strong);border-radius:14px;padding:16px;font:13px/1.75 var(--mono);margin:12px 0 0;box-shadow:var(--shadow-hard)}
.actions{margin:0 0 4px}
button.primary{background:var(--moss);border-color:var(--moss-deep);color:var(--cream)}
button.primary:hover{background:var(--moss-deep)}
.hint{background:rgba(232,176,46,.16);border:1.5px solid rgba(232,176,46,.5);border-radius:14px;padding:14px 16px;font-size:14.5px;line-height:1.75}
code{background:var(--faint);padding:2px 6px;border-radius:6px;font-family:var(--mono)}
@media (max-width:640px){main.sheet{margin:0;padding:24px 18px 30px;border:0;border-radius:0;box-shadow:none}}
"""


def generated_page(title: str, style_name: str, prompt: str, image_name: str, cover_name: str = "小红书封面") -> str:
    """生图版的封面页：出好的图 + 可复制的提示词；没出图时把提示词摆在最前面。"""
    image = (
        f'<figure><img src="{escape(image_name)}" alt="生图版封面">'
        f'<figcaption>生图版封面（{escape(style_name)}）</figcaption></figure>'
        if image_name
        else '<p class="hint">还没有出图：把下面的提示词交给你常用的生图工具（即梦、豆包、GPT image 等），'
        "出好图后回到对话里说一声，它就会存进这里。</p>"
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{theme.logo_data_uri()}">
<title>{escape(title)}（生图版）</title>
<style>{theme.css(True)}{GENERATED_CSS}</style></head><body>
<header class="dlv-bar"><div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">
<b>Make Money Buddy</b><em>封面 · 生图版</em></div><div class="spacer"></div>
<span class="meta">{brain.today()}</span></header>
<main class="sheet">
<p class="eyebrow">封面 · 生图版</p>
<h1>{escape(title)}</h1>
<p class="meta">{escape(cover_name)} · 生图版 · 风格：{escape(style_name)}</p>
{image}
<p class="actions"><button id="copy" class="btn primary" type="button">复制提示词</button></p>
<pre id="prompt">{escape(prompt)}</pre>
</main>
<script>
document.getElementById("copy").addEventListener("click", function () {{
  var text = document.getElementById("prompt").textContent;
  var button = document.getElementById("copy");
  var done = function () {{
    var old = button.textContent;
    button.textContent = "已复制";
    button.disabled = true;
    setTimeout(function () {{ button.textContent = old; button.disabled = false; }}, 1500);
  }};
  if (navigator.clipboard && window.isSecureContext) {{
    navigator.clipboard.writeText(text).then(done, function () {{}});
  }}
}});
</script>
</body></html>
"""


def generate(home: Path, platform: str, skill: Path, order: GeneratedOrder) -> str:
    """生图版：拼提示词、存成一张封面页；出好的图（如果有）一起存进去。"""
    spec = PLATFORMS[platform]
    styles = load_styles(skill)
    style = next((item for item in styles if item["名字"] == order.style), None)
    if style is None:
        raise CoverError(f"没有「{order.style}」这个风格。能选的有：{'、'.join(item['名字'] for item in styles)}。")
    if not order.title.strip():
        raise CoverError("生图版要有个标题：用 --标题 给 4–30 个字。")
    for label, given in (("人物照片", order.person), *[(f"素材 {number}", path) for number, path in enumerate(order.materials, start=1)]):
        if given and not Path(given).expanduser().is_file():
            raise CoverError(f"{label} {show(Path(given).expanduser())} 找不到。把路径写对，或者去掉这一项。")
    unified = platform == "fengmian"
    prompt = build_prompt(style, order, unified=unified)
    serial = next_serial(home, spec.skill)
    version = 1
    work = Path(tempfile.mkdtemp(prefix="mmb-fengmian-"))
    prompt_file = work / PROMPT_FILE
    prompt_file.write_text(prompt, encoding="utf-8")
    files: dict[str, Path] = {PROMPT_FILE: prompt_file}
    image_name = ""
    if order.image:
        source = Path(order.image).expanduser()
        if not source.is_file():
            raise CoverError(f"生图结果 {show(source)} 找不到。把生图工具保存的图片路径写对。")
        files[GENERATED_IMAGE] = source
        image_name = GENERATED_IMAGE
    html = generated_page(order.title.replace("|", " "), style["名字"], prompt, image_name, f"{spec.name}封面")
    record = order.record.strip()
    if record and not shipin.page_path(home, record).is_file():
        raise CoverError(
            f"没有编号 {record} 的内容记录（{show(shipin.page_path(home, record))}）。内容记录是剪口播出审查页时建的，编号就是它的文件名。"
        )
    project_serial = claim_cover_project(home, order.project, record, order.title.replace("|", ""), spec.name)
    pages = [f"brain/shipin/{record}.md"] if record else []
    manifest: dict[str, Any] = {
        "标题": f"《{order.title.replace('|', '')}》{spec.name}封面（生图版）",
        "类型": TYPE,
        "日期": brain.today(),
        "入口文件": ENTRY,
        "skill": spec.skill,
        "版本": version,
        "编号": serial,
        "大脑页面": pages,
        "摘要": f"生图版（{style['名字']}）" + ("，已出图" if image_name else "，待出图"),
        "平台": spec.name,
        "生图": {
            "风格": style["名字"],
            "适合": style["适合"],
            "提示词文件": PROMPT_FILE,
            "图片": image_name,
            "人物照片": order.person,
            "素材": list(order.materials),
            "标题": order.title,
        },
    }
    if project_serial:
        manifest["项目"] = project_serial
    try:
        placed = deliverable.write(home, spec.skill, f"{serial}-v{version}", manifest, html, files=files)
    except deliverable.DeliverableError as error:
        raise CoverError(str(error)) from error
    attach_cover_project(home, project_serial, placed, record)
    if record:
        link_record(home, record, spec, placed, order.title.replace("|", ""), order.title, version, project_serial)
    if spec.key == "fengmian":
        next_step = (
            "接下来按统一 SKILL.md 用 Arc CLI 分别生成 3:4 竖版和 4:3 横版；"
            "两张都亲眼看：文字、比例、夸张表情、轻量微卡通和肤质都过才算完成。\n"
        )
    else:
        next_step = "接下来是你的活（脚本替不了）——亲眼看图：比例 3:4、标题字没错、脸没被字挡。\n"
    return (
        f"生图版封面做好了：{manifest['标题']}\n"
        f"  封面页：{show(placed)}\n"
        f"  风格：{style['名字']}（{style['适合']}）\n"
        + (f"  已存图：{GENERATED_IMAGE}\n" if image_name else "  还没有出图：按 SKILL.md 生好图后，运行 generate --图 <图片> 存进来。\n")
        + "  提示词也在这一页里，可以直接复制。\n"
        + next_step
    )


# ---- 不带参数 / env ----


def brief(home: Path, skill: Path, spec: Platform) -> str:
    """不带参数：把环境、账号档案的口径与本平台的规范摆出来，告诉 agent 接下来怎么做。"""
    root = brain.folder(home)
    policy = read_policy(root)
    layouts = "；".join(f"{paper.direction}版：{'、'.join(paper.layouts)}（默认「{paper.default}」）" for paper in spec.papers)
    if spec.key == "fengmian":
        mode_line = "默认用统一 SKILL.md 的 Arc CLI 生图，分别做 3:4 竖版和 4:3 横版；只有用户明确要从干净原视频截帧时，才用本脚本的程序排版模式。成片只读，过程文件不进交付。"
        steps = [
            "- 默认模式：先运行 scripts/ark_ready.py，再按 SKILL.md 用 Arc CLI 分别生成竖版和横版，并逐张验收。",
            "- 截图模式：只有会员明确点名才用下面这套从原视频取帧的程序排版工序。",
            "- frames <成片>：抽候选帧、拼联系单（镜头切换点 + 均匀采样）。",
            "- 你亲眼看联系单挑帧：眼睛睁开、表情自然、脸完整；横版人物略偏右、保留上半身。",
            "- 定文案：会员给了字以会员为准；没给先给 3 个候选（主标题 4–10 字；测评带数字；教程说低门槛）。",
            "- render <工程> --竖帧 N --横帧 M --标题 …：默认横竖各一张（会员说了别的数量照会员的）；多给候选标题用 --候选，校验的结果用 --校验 记下来。",
            "- 亲眼看图自查过了才交给会员：眼睛与表情、标题压没压脸、安全区、缩略图读不读得出、字有没有错。",
            "- 会员要改字：rewrite <封面页目录> --标题 …（不重新取帧，旧的一版不动）。",
        ]
    else:
        mode_line = "字由程序排（取一帧 → 盖蒙版 → 排字 → 截成图片）。成片只读，过程文件不进交付。"
        steps = [
            "- frames <成片>：抽候选帧、拼联系单（镜头切换点 + 均匀采样）。",
            "- 你亲眼看联系单挑帧：眼睛睁开、表情自然、脸完整；横版人物略偏右、保留上半身。",
            "- 定文案：会员给了字以会员为准；没给先给 3 个候选（主标题 4–10 字；测评带数字；教程说低门槛）。",
            "  同主题爆款校验尽力而为：会员的宿主能联网就检索，没网或被平台挡住就如实说、跳过，不编造。",
            "- render <工程> --竖帧 N --横帧 M --标题 …：默认横竖各一张（会员说了别的数量照会员的）；多给候选标题用 --候选，校验的结果用 --校验 记下来。",
            "- 亲眼看图自查过了才交给会员：眼睛与表情、标题压没压脸、安全区、缩略图读不读得出、字有没有错。",
            "- 会员要改字：rewrite <封面页目录> --标题 …（不重新取帧，旧的一版不动）。",
        ]
    lines = [
        f"MMB {spec.name}封面：{spec.pitch}",
        mode_line,
        "",
        "环境：",
        *environment(),
        "",
        f"账号档案（{show(root / brain.ACCOUNT_PAGE)}）的封面口径：",
        f"  - 三层结构：{'开' if policy.layers else '关'}"
        "（人物帧 → 黑色半透明蒙版 → 文字；默认开。会员的账号不要蒙版，在账号档案 frontmatter 写「封面三层: 关」；只是这一次要换，用 --三层）",
        f"  - 品牌名：{policy.brand or '（还没填）'}" + ("（封面上要写牌子就照它写：--品牌）" if policy.brand else "（封面上暂时不写牌子）"),
        f"  - 专名表：{'、'.join(name.right for name in policy.names) or '（空的）'}（文案里写错了会被拦下；会员坚持就 --照写）",
        *[f"  注意：{note}" for note in policy.notes],
        "",
        f"{spec.name}的规范（出图照它来）：",
        *[f"  - {paper.direction}版 {paper.size}（{paper.ratio}）：{paper.use}；左右各留 {paper.margin_x} 像素，顶上留 {paper.top}、底下留 {paper.bottom}。" for paper in spec.papers],
        f"  - 版式：{layouts}",
        f"  - 规范、取帧规则、文案规则与自查清单的全文：{show(skill / 'references' / spec.reference)}",
        "",
        "接下来（照 SKILL.md 的工序做）：",
        *steps,
    ]
    return "\n".join(lines)


def env(spec: Platform) -> str:
    """只查环境。"""
    return "\n".join([f"MMB {spec.name}封面：环境检查。", "", *environment(), "", "都齐了就能做封面；缺什么照上面说的装，装完再运行一次。"])


# ---- 命令行 ----

# 三个 skill 的启动脚本各有各的名字（安装时每个 skill 各占一个目录，mypy 也要求模块名唯一）：
# 用法说明里写的命令名跟实际跑的那一个走——启动脚本调用时 argv[0] 就是它。
PROGRAM = "python3 fengmian.py"


def entry_name() -> str:
    """给会员看的命令名：实际跑的是哪个启动脚本就写哪个。"""
    name = Path(sys.argv[0]).name
    return f"python3 {name}" if name.endswith(".py") else PROGRAM


def usage_text(entry: str) -> str:
    return f"""用法：{entry}                        开始做封面：把环境、账号档案的口径和本平台的规范摆出来
      {entry} env                    只查环境：ffmpeg、浏览器、中文字体，缺了说怎么装
      {entry} frames 成片 [--工程 目录] [--重抽]
                                                   抽候选帧、拼联系单（成片只读；挑帧是你的活）
      {entry} render 工程 --竖帧 N --标题 文字 [选项]
                                                   出封面与封面页（默认横竖各一张）
      {entry} rewrite 封面页目录 [--标题 文字] [选项]
                                                   改文案不重做：照封面页里记着的取帧重出一版
      {entry} generate --标题 文字 --风格 名字 [--人物 照片] [--素材 图 ...] [--图 已生成的图]
                                                   生图版：拼提示词，把出好的图存成封面页

出封面的选项：
  --竖帧 N / --横帧 N          用第几号候选帧（联系单上的编号；横版不写就跟竖版同一帧）
  --标题 文字                  主标题（4–10 字）；要断行用 | 隔开。会员给了字就用会员的
  --副标题 文字                副标题（一行）
  --清单 一,二,三              勾选清单，逗号隔开，每条 2–6 字
  --数字 5 --数字说明 款工具    大数字（测评、榜单）
  --强调 词                    标题里换个颜色强调的那个词
  --版式 名字                  排法；能写哪几个，看不带参数时打印的规范
  --取景 X% Y%                 人物在竖版画面里的位置；横版另用 --横取景
  --蒙版 0-100                 蒙版多深（百分比；字看不清就加深）
  --三层 开|关                 人物帧 → 蒙版 → 文字（默认照账号档案）
  --品牌 文字                  标题上方的小牌子：照账号档案的品牌名写（不写就不出现）
  --候选 文字                  多给一个标题候选，各出一张（可以重复写）
  --只要 竖|横                 只出一张（默认自动横竖各一张，不必让用户选择）
  --记录 编号                  这条成片的内容记录（brain/shipin/ 的编号；不写就自己找）
  --校验 说明                  同主题爆款校验的结果，或者没做的原因——照实写，记进封面清单
  --照写                       标题里的专名、禁用词照会员给的写，不拦

选项：
  -h, --help                   看这份用法说明
"""


def _parser(entry: str) -> Any:
    from .usage import Parser

    return Parser(prog=entry, usage_text=usage_text(entry), entry=entry)


def _percent(value: str, name: str) -> str:
    matched = re.fullmatch(r"(\d{1,3})%\s+(\d{1,3})%", value.strip())
    if matched is None or any(int(part) > 100 for part in matched.groups()):
        raise CoverError(f"{name} 要写成「35% 20%」（横着、竖着各一个百分比，都不超过 100），现在是：{value}。")
    return f"{int(matched.group(1))}% {int(matched.group(2))}%"


def _layer(value: str) -> bool:
    if value.strip() in ("开", "要", "是"):
        return True
    if value.strip() in ("关", "不", "停"):
        return False
    raise CoverError(f"--三层 只认「开」或「关」，现在是：{value}。")


def _items(value: str) -> tuple[str, ...]:
    items = tuple(part.strip() for part in re.split(r"[,，、]", value) if part.strip())
    if not items:
        raise CoverError(f"--清单 里一条都没有：{value}。写成「零基础,不用命令行」这个样子。")
    return items[:5]


def _number(value: str, name: str) -> int:
    if not value.strip().isdigit() or int(value) < 1:
        raise CoverError(f"{name} 要写一个从 1 起的整数（联系单上的编号），现在是：{value}。")
    return int(value)


def _copy_options(parser: Any) -> None:
    parser.add_argument("--标题", default=None, help="主标题（4–10 字）；要断行用 | 隔开")
    parser.add_argument("--副标题", default=None, help="副标题（一行）")
    parser.add_argument("--清单", default=None, help="勾选清单，逗号隔开，每条 2–6 字")
    parser.add_argument("--数字", default=None, help="大数字（测评、榜单）")
    parser.add_argument("--数字说明", default=None, help="大数字后面跟着的那行小字")
    parser.add_argument("--强调", default=None, help="标题里换个颜色强调的那个词")
    parser.add_argument("--版式", default=None, help="排法；能写哪几个看不带参数时打印的规范")
    parser.add_argument("--蒙版", default=None, help="蒙版多深（0–100 的百分比）")
    parser.add_argument("--三层", default=None, help="开 或 关")
    parser.add_argument("--品牌", default=None, help="标题上方的小牌子，照账号档案的品牌名写")
    parser.add_argument("--记录", default=None, help="这条成片的内容记录（brain/shipin/ 的编号）")
    parser.add_argument("--项目", dest="project", default=None, help="显式挂到哪个项目（例如 p001）；不写就按内容记录/标题认领")
    parser.add_argument("--校验", default=None, help="同主题爆款校验的结果，或者没做的原因")
    parser.add_argument("--照写", action="store_true", help="专名、禁用词照会员给的写，不拦")


def _order(args: Any, with_frames: bool) -> Order:
    titles = (str(getattr(args, "标题") or ""), *tuple(str(text) for text in getattr(args, "候选", []) or []))
    mask_text = getattr(args, "蒙版", None)
    mask: int | None = None
    if mask_text is not None:
        if not str(mask_text).strip().isdigit() or not 0 <= int(str(mask_text)) <= 100:
            raise CoverError(f"--蒙版 要写 0 到 100 之间的整数（百分比），现在是：{mask_text}。")
        mask = int(str(mask_text))
    layers = _layer(str(getattr(args, "三层"))) if getattr(args, "三层") is not None else None
    focus = {}
    if getattr(args, "取景", None):
        focus[UPRIGHT] = _percent(str(getattr(args, "取景")), "--取景")
    if getattr(args, "横取景", None):
        focus[FLAT] = _percent(str(getattr(args, "横取景")), "--横取景")
    frames: dict[str, int] = {}
    if with_frames:
        wanted = [part.strip() for part in str(getattr(args, "只要") or f"{UPRIGHT},{FLAT}").split(",")]
        if any(part not in DIRECTIONS for part in wanted) or not wanted:
            raise CoverError(f"--只要 只认「竖」或「横」，现在是：{getattr(args, '只要')}。")
        upright, flat = getattr(args, "竖帧", None), getattr(args, "横帧", None)
        for direction in wanted:
            value = upright if direction == UPRIGHT else (flat or upright)
            if value is None:
                raise CoverError(f"要出{direction}版就得先挑一帧：看联系单，用 --{direction}帧 N 告诉我用第几号。")
            frames[direction] = _number(str(value), f"--{direction}帧")
    return Order(
        titles=titles,
        frames=frames,
        subtitle=str(getattr(args, "副标题") or ""),
        items=_items(str(getattr(args, "清单"))) if getattr(args, "清单") else (),
        number=str(getattr(args, "数字") or ""),
        number_note=str(getattr(args, "数字说明") or ""),
        emphasis=str(getattr(args, "强调") or ""),
        layout=str(getattr(args, "版式") or ""),
        focus=focus,
        mask=mask,
        layers=layers,
        brand=str(getattr(args, "品牌") or ""),
        record=str(getattr(args, "记录") or "").strip(),
        checked=str(getattr(args, "校验") or ""),
        force=bool(getattr(args, "照写", False)),
        project=str(getattr(args, "project") or "").strip(),
    )


def parse_args(argv: Sequence[str], entry: str = PROGRAM) -> tuple[str, Any]:
    """封面的参数：第一个词是工序名，后面跟着它的参数。写错时的提示也是中文的。"""
    if not argv:
        return "brief", None
    command, rest = argv[0], list(argv[1:])
    if command in ("brief", "env"):
        _parser(entry).parse_args(rest)
        return command, None
    if command == "frames":
        parser = _parser(entry)
        parser.add_argument("成片")
        parser.add_argument("--工程", default=None, help="工程放哪个目录（默认在成片旁边的 <名字>_封面/）")
        parser.add_argument("--重抽", action="store_true", help="候选帧已经抽过时也重抽一遍")
        args = parser.parse_args(rest)
        return command, (str(getattr(args, "成片")), getattr(args, "工程"), bool(getattr(args, "重抽")))
    if command == "generate":
        parser = _parser(entry)
        parser.add_argument("--标题", default=None, help="封面标题（4–30 字）")
        parser.add_argument("--风格", default=None, help="生图风格的名字；能选哪几个看不带参数时打印的规范")
        parser.add_argument("--人物", default=None, help="人物照片（提示词里的图1）")
        parser.add_argument("--素材", action="append", default=[], help="素材图（提示词里的图2…），可以重复写")
        parser.add_argument("--图", default=None, help="已经用生图工具出好的图片；写上就一起存进封面页")
        parser.add_argument("--副标题", default=None, help="标题下面的一行小字")
        parser.add_argument("--清单", default=None, help="勾选清单，逗号隔开，每条 2–6 字")
        parser.add_argument("--数字", default=None, help="大数字（测评、榜单风格用）")
        parser.add_argument("--数字说明", default=None, help="大数字后面跟着的那行小字")
        parser.add_argument("--项目", dest="project", default=None, help="显式挂到哪个项目（例如 p001）；不写就按内容记录/标题认领")
        parser.add_argument("--记录", dest="record", default=None, help="关联的内容记录（brain/shipin/ 的编号）")
        args = parser.parse_args(rest)
        return command, GeneratedOrder(
            title=str(getattr(args, "标题") or ""),
            style=str(getattr(args, "风格") or ""),
            person=str(getattr(args, "人物") or ""),
            materials=tuple(str(path) for path in getattr(args, "素材", []) or []),
            image=str(getattr(args, "图") or ""),
            subtitle=str(getattr(args, "副标题") or ""),
            items=_items(str(getattr(args, "清单"))) if getattr(args, "清单") else (),
            number=str(getattr(args, "数字") or ""),
            number_note=str(getattr(args, "数字说明") or ""),
            project=str(getattr(args, "project") or "").strip(),
            record=str(getattr(args, "record") or "").strip(),
        )
    if command == "render":
        parser = _parser(entry)
        parser.add_argument("工程")
        parser.add_argument("--竖帧", default=None, help="竖版用第几号候选帧")
        parser.add_argument("--横帧", default=None, help="横版用第几号候选帧（不写就跟竖版同一帧）")
        parser.add_argument("--取景", default=None, help="人物在竖版画面里的位置，如 35%% 20%%")
        parser.add_argument("--横取景", default=None, help="人物在横版画面里的位置")
        parser.add_argument("--候选", action="append", default=[], help="多给一个标题候选，各出一张")
        parser.add_argument("--只要", default=None, help="只出竖或横（默认横竖各一张）")
        _copy_options(parser)
        args = parser.parse_args(rest)
        order = _order(args, with_frames=True)
        if not order.titles[0]:
            raise CoverError("render 要带上 --标题（主标题，4–10 字；会员给了字就用会员的）。")
        return command, (str(getattr(args, "工程")), order)
    if command == "rewrite":
        parser = _parser(entry)
        parser.add_argument("封面页")
        _copy_options(parser)
        args = parser.parse_args(rest)
        order = _order(args, with_frames=False)
        return command, (str(getattr(args, "封面页")), replace(order, titles=tuple(text for text in order.titles if text)))
    raise CoverError(f"没有「{command}」这个用法。照这样写：\n{usage_text(entry)}")


def run(skill: Path, home: Path, platform: str, argv: Sequence[str]) -> int:
    """封面的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    spec = PLATFORMS[platform]
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        command, payload = parse_args(argv, entry_name())
        if command == "env":  # 只查环境，不读大脑：MMB 还没初始化的会员也该看得到缺什么
            said = env(spec)
        elif not brain.initialized(home):
            said = (
                f"MMB {spec.name}封面：大脑还没初始化——封面要照这位会员的账号口径（三层结构、品牌名、专名表）来，现在还没有。\n"
                "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），做完再来做封面。\n"
                "现在不要替他建大脑。"
            )
        elif command == "brief":
            said = brief(home, skill, spec)
        elif command == "frames":
            said = frames(payload[0], payload[1], payload[2])
        elif command == "render":
            said = render(home, platform, payload[0], payload[1])
        elif command == "generate":
            if platform not in ("fengmian", "xiaohongshu"):
                raise CoverError("生图版只在统一的封面入口里；旧的平台入口只负责兼容转发。")
            said = generate(home, platform, skill, payload)
        else:
            said = rewrite(home, platform, payload[0], payload[1])
    except CoverError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, shipin.ShipinError, xiangmu.XiangmuError) as error:
        print(f"问题：读写大脑时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except OSError as error:
        print(f"问题：读写文件时出了问题（{error.strerror or error}）。看看成片、工程所在的文件夹是不是有读写权限。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：做封面出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
