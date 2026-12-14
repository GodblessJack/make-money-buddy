#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）自己的视觉零件：随包图标、风格色板、版式清单。

只属于本版本，不与其他动画版本共享。选单页、分镜稿校验与工程组装都从这里取同一份名字，
免得三处各写一遍、写着写着对不上。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent

# 正式视频里绝不能出现的内部字样：内部版本号、提示词脚手架、做片子时用的英文占位标签。
# 这些都是「给做片子的人看的」，不是给观众看的；一旦进了渲染页面的文本节点，就会原样出现在成片里。
INTERNAL_TEXT: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![A-Za-z])SOURCE(?![A-Za-z])"), "SOURCE"),
    (re.compile(r"SAFE\s*ZONE", re.IGNORECASE), "SAFE ZONE"),
    (re.compile(r"YOUR\s+BRIEF", re.IGNORECASE), "YOUR BRIEF"),
    (re.compile(r"竖屏精编版"), "竖屏精编版"),
    (re.compile(r"版本号"), "版本号"),
    (re.compile(r"(?<![A-Za-z0-9])v\d+(?:\.\d+)+(?![A-Za-z0-9])", re.IGNORECASE), "版本号"),
    (re.compile(r"(?:提示词|PROMPT)\s*[:：]", re.IGNORECASE), "提示词原句"),
)


def internal_text_problems(texts: Iterable[str]) -> list[str]:
    """扫一遍画面文本：出现内部字样就报出来。同一个字样只报一次，免得刷屏。"""
    found: list[str] = []
    for text in texts:
        for pattern, label in INTERNAL_TEXT:
            if pattern.search(text) and label not in found:
                found.append(label)
    if not found:
        return []
    return [
        f"画面文字里出现了内部字样「{'、'.join(found)}」——版本号、提示词原句、SOURCE / SAFE ZONE / YOUR BRIEF、"
        "「竖屏精编版」这类做片子时用的内部内容绝不能入画，删掉再渲染。"
    ]


def find_repo(script: Path) -> Path | None:
    """从脚本位置往上找 MMB 仓库根（同时有 install.py 与 mmb/）。"""
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None

# 画幅：竖屏为主（抖音 / 视频号 / 小红书），另收 3:4 与横屏。宽、高。
FRAME_SIZES: tuple[tuple[int, int], ...] = ((1080, 1920), (768, 1344), (1080, 1440), (1920, 1080))

FRAME_RATES: tuple[int, ...] = (24, 25, 30, 50, 60)

# 单场上限（秒）：一场只讲一件事，讲完就换版式；超了在分镜稿校验里必须改。
SCENE_MAX_SECONDS = 36.0

# 字幕单行的上限：按显示的列宽算（汉字、全角标点算 2 列，字母数字算 1 列），20 个汉字的宽度，竖屏一行放得下、又读得完。
CAPTION_MAX_CHARS = 20
CAPTION_MAX_COLUMNS = CAPTION_MAX_CHARS * 2

# 真人小窗的四个位置：右上 / 右下 / 左下 / 居中放大。
PIP_POSITIONS: tuple[str, ...] = ("rt", "rb", "lb", "big")

# 风格：纸白知识卡、墨色沉稳、夜幕荧光、暖阳手账、发布会极简。
# 每套有底色、卡色、正文色、次要色、细线色、强调色，和七个色相（并列的东西各用一种）。
STYLES: dict[str, dict[str, Any]] = {
    "paper": {
        "name": "纸白知识卡",
        "tag": "知识口播 / 课程 / 干货（推荐默认）",
        "desc": "柔和纸白底、干净白卡、低饱和七色相。字最清楚，讲机制、列要点、上数据都不抢戏。",
        "bg": "#F7F4EE",
        "card": "#FFFFFF",
        "ink": "#262A33",
        "mute": "#6B7280",
        "line": "#E6E1D7",
        "accent": "#E07A3F",
        "soft": "#F3E4D8",
        "title_font": "sans",
        "tones": ["#E07A3F", "#C99A2E", "#2F9E8F", "#3B82C4", "#7C6BC4", "#D9576B", "#7E9A3C"],
    },
    "ink": {
        "name": "墨色沉稳",
        "tag": "商业观察 / 行业解读 / 访谈",
        "desc": "深墨蓝底、暖白字、琥珀金强调。压得住严肃内容，适合夜配、长片。",
        "bg": "#12161D",
        "card": "#1A2029",
        "ink": "#F2EDE4",
        "mute": "#9AA3AE",
        "line": "#2E3743",
        "accent": "#E8B04B",
        "soft": "#2A2418",
        "title_font": "serif",
        "tones": ["#E8B04B", "#3FBFAE", "#5B9BD5", "#C48FD9", "#E06C75", "#8FB35A", "#D98A5B"],
    },
    "night": {
        "name": "夜幕荧光",
        "tag": "AI 工具 / 科技前沿 / 新品",
        "desc": "近黑底、青紫霓虹。讲新工具、新技术时最提气，注意别和大红大紫的素材同屏。",
        "bg": "#07080D",
        "card": "#101322",
        "ink": "#F5F3FF",
        "mute": "#A6A3C2",
        "line": "#272C48",
        "accent": "#22D3EE",
        "soft": "#0F2230",
        "title_font": "sans",
        "tones": ["#22D3EE", "#A78BFA", "#34D399", "#60A5FA", "#F472B6", "#FBBF24", "#94A3B8"],
    },
    "sunrise": {
        "name": "暖阳手账",
        "tag": "个人成长 / 生活方式 / 品牌故事",
        "desc": "米黄暖纸底、陶土与鼠尾草绿。温和耐看，讲成长、讲故事不刺眼。",
        "bg": "#FBF3E4",
        "card": "#FFFDF8",
        "ink": "#3B2A1A",
        "mute": "#8A7460",
        "line": "#EBDCC4",
        "accent": "#D9772F",
        "soft": "#F6E2CC",
        "title_font": "serif",
        "tones": ["#D9772F", "#5B8A72", "#C2554F", "#4F7CAC", "#9A6B9E", "#C99A2E", "#7E9A3C"],
    },
    "studio": {
        "name": "发布会极简",
        "tag": "产品发布 / 品牌宣言 / 高级感",
        "desc": "纯白底、黑字、一根细线。一句一屏，字大留白多，适合宣言式的短句。",
        "bg": "#FFFFFF",
        "card": "#F4F4F5",
        "ink": "#0A0A0A",
        "mute": "#6B6B6B",
        "line": "#E4E4E7",
        "accent": "#0A0A0A",
        "soft": "#EFEFEF",
        "title_font": "sans",
        "tones": ["#0A0A0A", "#3B82C4", "#2F9E8F", "#D9576B", "#C99A2E", "#7C6BC4", "#7E9A3C"],
    },
}

# 版式：一页一种。名字、适合讲什么、这一页的「拍」最多几条、每一拍要什么。
LAYOUTS: dict[str, dict[str, Any]] = {
    "title": {"name": "片头标题", "tag": "开场 · 钩子", "desc": "大标题配一句副标题，品牌角标在左上。全片第一页用它。", "max_items": 0},
    "points": {"name": "要点逐条", "tag": "清单 · 三个好处", "desc": "标题加至多四张「图标 + 小标题 + 一句话」卡，讲到哪张点亮哪张。", "max_items": 4},
    "steps": {"name": "步骤链", "tag": "流程 · 怎么做", "desc": "标题加至多四步，序号圆盘用竖线串起来，讲一步亮一步。", "max_items": 4},
    "stat": {"name": "大数字", "tag": "数据 · 关键指标", "desc": "一个大数字从零滚到目标值，下面配说明；可再放一个对比小卡。", "max_items": 2},
    "compare": {"name": "上下对比", "tag": "前后 · 优劣 · 新旧", "desc": "两张卡上下排，各一条色带，先后点亮。", "max_items": 2},
    "bars": {"name": "条形数据", "tag": "排行 · 占比 · 对比数据", "desc": "至多五条横向条依次升起，数值跟着滚。", "max_items": 5},
    "quote": {"name": "金句", "tag": "结论 · 观点 · 转折", "desc": "一句话大字逐词出现，右下署名或出处。", "max_items": 1},
    "outro": {"name": "片尾行动", "tag": "收尾 · 行动号召", "desc": "结论一句加行动号召（官网 / 账号 / 关注），品牌角标收尾。", "max_items": 1},
}

# 随包图标：24×24 的线条图，讲到的名词各配一个。值是 <svg> 里的内容（描边跟文字颜色走）。
# 自己画的简笔线稿，不依赖任何图标库，页面上不会出现「图标名没打包 → 空白方框」。
ICONS: dict[str, str] = {
    "video": '<rect x="3" y="7" width="12" height="10" rx="2.5"/><path d="M15 10.5 21 7.5v9l-6-3"/>',
    "script": '<path d="M6.5 3h7.5l4 4v14h-11.5z"/><path d="M14 3v4h4"/><path d="M9.5 12h5M9.5 16h5"/>',
    "edit": '<path d="M4 20h4L20 8l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
    "lightbulb": '<path d="M9.5 18h5"/><path d="M10.5 21h3"/><path d="M12 3a6 6 0 0 0-3.6 10.8c.7.5 1.1 1.2 1.1 2V16h5v-.2c0-.8.4-1.5 1.1-2A6 6 0 0 0 12 3z"/>',
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.2"/>',
    "trend-up": '<path d="M3 17 9 11l4 4 8-8"/><path d="M15 7h6v6"/>',
    "trend-down": '<path d="M3 7 9 13l4-4 8 8"/><path d="M15 17h6v-6"/>',
    "chart-up": '<path d="M5 20v-7M11 20V6M17 20V10"/><path d="M3 20h18"/>',
    "chart-pie": '<path d="M12 3a9 9 0 1 0 9 9h-9z"/><path d="M14.5 2.5A9 9 0 0 1 21.5 9.5H14.5z"/>',
    "coins": '<circle cx="9" cy="9" r="5.5"/><path d="M7 15.7A5.5 5.5 0 1 0 15.7 7"/><path d="M7 7.5h4M9 7.5v3"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><circle cx="17" cy="9" r="2.8"/><path d="M16.5 14.6A5.5 5.5 0 0 1 21.5 20"/>',
    "fire": '<path d="M12 2.5c.6 3.4 3.7 4.7 4.7 7.7A6 6 0 0 1 6.3 13.2c0-1.4.5-2.8 1.3-3.8.2 1.3 1 2 1.9 2.3C9.1 8.8 10.6 6 12 2.5z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="16" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8 12.5 10.8 15.3 16.5 9"/>',
    "cross": '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "warning": '<path d="M12 3.5 22 20H2z"/><path d="M12 9.5v5"/><path d="M12 17.2v.3"/>',
    "megaphone": '<path d="M3.5 10.5v3A1.5 1.5 0 0 0 5 15h2.5l8.5 5V4L7.5 9H5a1.5 1.5 0 0 0-1.5 1.5z"/><path d="M19 9.5a3.5 3.5 0 0 1 0 5"/>',
    "camera": '<rect x="3" y="7" width="18" height="13" rx="2.5"/><circle cx="12" cy="13.5" r="4"/><path d="M8 7l1.5-3h5L16 7"/>',
    "rocket": '<path d="M12 2.5c3.5 1.8 5.5 5.2 5.5 9.2L14 15h-4l-3.5-3.3c0-4 2-7.4 5.5-9.2z"/><circle cx="12" cy="9" r="1.8"/><path d="M10 15l-1 5 3-2 3 2-1-5"/>',
    "star": '<path d="M12 3 14.7 8.6 20.8 9.4 16.3 13.6 17.4 19.6 12 16.7 6.6 19.6 7.7 13.6 3.2 9.4 9.3 8.6z"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10.5" rx="2.5"/><path d="M8 10.5v-3a4 4 0 0 1 8 0v3"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 21 21"/>',
    "book": '<path d="M12 5.5C10.5 4.3 8.5 3.5 5.5 3.5h-2v15.5h2c3 0 5 .8 6.5 2 1.5-1.2 3.5-2 6.5-2h2V3.5h-2c-3 0-5 .8-6.5 2z"/><path d="M12 5.5V21"/>',
    "bell": '<path d="M6 16v-5a6 6 0 0 1 12 0v5l1.8 2.5H4.2z"/><path d="M10 21a2 2 0 0 0 4 0"/>',
    "link": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.3 1.3"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.3-1.3"/>',
    "thumb-up": '<path d="M7 10.5v10H3.5v-10z"/><path d="M7 19.5h9.5a2 2 0 0 0 2-1.5l1.3-6a2 2 0 0 0-2-2.5H13V5A2.5 2.5 0 0 0 10.5 2.5L7 10.5"/>',
    "download": '<path d="M12 3.5v12"/><path d="M7 11l5 5 5-5"/><path d="M4 20.5h16"/>',
    "upload": '<path d="M12 15.5v-12"/><path d="M7 8l5-5 5 5"/><path d="M4 20.5h16"/>',
    "scissors": '<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M8.2 7.6 20 19M8.2 16.4 20 5"/>',
    "sparkles": '<path d="M12 3 13.8 8.2 19 10 13.8 11.8 12 17 10.2 11.8 5 10 10.2 8.2z"/><path d="M19 16 19.8 18.2 22 19 19.8 19.8 19 22 18.2 19.8 16 19 18.2 18.2z"/>',
    "chat": '<path d="M4 4.5h16v11H9l-5 4z"/>',
    "mail": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0"/><path d="M12 17.5V21M8.5 21h7"/>',
    "home": '<path d="M3.5 11 12 3.5 20.5 11"/><path d="M5.5 9.5V20.5h13V9.5"/><path d="M10 20.5v-6h4v6"/>',
    "cart": '<path d="M3 4h2.5l2.2 11h11l2.3-8H6.2"/><circle cx="9.5" cy="20" r="1.4"/><circle cx="17.5" cy="20" r="1.4"/>',
    "eye": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    "heart": '<path d="M12 20.5S3.5 15 3.5 9.2A4.7 4.7 0 0 1 12 6.3a4.7 4.7 0 0 1 8.5 2.9c0 5.8-8.5 11.3-8.5 11.3z"/>',
    "pin": '<path d="M12 21.5s7-6.2 7-11.5a7 7 0 0 0-14 0c0 5.3 7 11.5 7 11.5z"/><circle cx="12" cy="10" r="2.5"/>',
    "tag": '<path d="M3.5 3.5h8l9 9-8 8-9-9z"/><circle cx="8" cy="8" r="1.4"/>',
    "phone": '<rect x="6.5" y="2.5" width="11" height="19" rx="2.5"/><path d="M10.5 5.5h3"/>',
    "play": '<circle cx="12" cy="12" r="9"/><path d="M10 8.5 16 12 10 15.5z"/>',
    "gift": '<rect x="3.5" y="8" width="17" height="4"/><path d="M5 12v8.5h14V12"/><path d="M12 8v12.5"/><path d="M12 8S10.5 3.5 8 3.5a2.3 2.3 0 0 0 0 4.5zM12 8s1.5-4.5 4-4.5a2.3 2.3 0 0 1 0 4.5z"/>',
}

# 字体：只用系统自带的中文字体栈，不联网加载字体文件（名字解析不到就落到通用族，不会渲错）。
FONT_STACKS: dict[str, str] = {
    "sans": '"PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", system-ui, sans-serif',
    "serif": '"Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", "SimSun", serif',
}


def icon_svg(name: str, cls: str = "ic") -> str:
    """把随包图标画成一段内联 <svg>：描边跟文字颜色走，尺寸跟外层字号走。"""
    return (
        f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>'
    )


def style_names() -> list[str]:
    return list(STYLES)


def layout_names() -> list[str]:
    return list(LAYOUTS)


def frame_label(width: int, height: int) -> str:
    return f"{width}×{height}"


def display_width(text: str) -> int:
    """一行字占多少列：汉字与全角标点算 2 列，字母、数字、半角标点算 1 列。字幕一行放不放得下看这个。"""
    return sum(2 if ord(char) >= 0x2E80 else 1 for char in text)


def is_dark(color: str) -> bool:
    """一个十六进制颜色是不是深底（按相对亮度算）：决定字幕、小窗这些浮在上面的东西配深字还是浅字。"""
    digits = color.lstrip("#")
    if len(digits) != 6:
        return False
    channels = [int(digits[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2] < 0.35
