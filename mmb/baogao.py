"""报告：把一份 Markdown 主稿渲染成一页自包含的 HTML，写成交付物给工作台看（复盘桶的渲染器）。

别的 skill（复盘、拆解……）写好主稿后照 SKILL.md 的说法散文调用（「运行 /mmb-baogao」），
agent 运行的是 skill 目录里的启动脚本，真正的逻辑在这里。格式的约定（指标卡片、提示引用、图表）
见 skill 目录里的 references/format.md。

只用 Python 标准库，提示全部是中文；渲染只用主稿本身。
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from html import escape, unescape
from pathlib import Path

from . import brain, deliverable, theme
from .links import show
from .usage import entry_command

# 这个 skill 的名字；交付物按它分目录。
SKILL = "mmb-baogao"

# 这一类交付物的名字：工作台按它分菜单。
TYPE = "报告"

# 图表系列的颜色（多了轮着用）。
COLORS = ("#4E6A1C", "#E8B02E", "#D45A2C", "#2B7A72", "#17220F", "#8CB53F")

# 指标标记与命名表格标记：<!-- report:metrics -->、<!-- report:table 标识 -->。
DIRECTIVE = re.compile(r"^<!--\s*report:(metrics|table(?:\s+([A-Za-z0-9_-]+))?)\s*-->\s*$")

# 图表数字格的写法：负号、小数、科学计数、千位逗号、百分号。「72.1 GB」这种混着单位的认不出来——就是要它报错。
NUMBER = re.compile(r"^[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?$")

# 图表配置里认识的键。
CHART_KEYS = ("type", "title", "table", "label", "values", "unit")

# 提示引用的五种（写在引用第一行的 [!NOTE] 这类）。
ALERTS = ("NOTE", "TIP", "IMPORTANT", "WARNING", "CAUTION")
ALERT_NAMES = {"NOTE": "说明", "TIP": "提示", "IMPORTANT": "重要", "WARNING": "注意", "CAUTION": "当心"}

FENCE = re.compile(r"^(`{3,}|~{3,})\s*(.*?)\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
RULE = re.compile(r"^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$")
QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
ITEM = re.compile(r"^(\s{0,12})([-*+]|\d{1,9}[.)])\s+(.*)$")
HTML_START = re.compile(r"^\s{0,3}</?[A-Za-z!]")
TABLE_SPLIT = re.compile(r"(?<!\\)\|")
ALIGN = re.compile(r"^:?-{1,}:?$")


class ReportError(Exception):
    """这份主稿渲染不出来。消息是给会员和 agent 看的中文，写明是哪一行、该怎么改。"""


# ---- 行内：转义之后再加粗、倾斜、行内代码、删除线、链接、图片 ----

CODE_SPAN = re.compile(r"`([^`]+)`")
STASH = re.compile(r"\x00(\d+)\x00")
IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)")
LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+&quot;([^&]*)&quot;)?\)")
BOLD = re.compile(r"\*\*([^*]+)\*\*")
EM = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
DEL = re.compile(r"~~([^~]+)~~")
TAGS = re.compile(r"<[^>]+>")
SCRIPT_URL = re.compile(r"^javascript:", re.IGNORECASE)


# 主稿里的图片：`data:` 地址直接内联；同一个交付物目录里的文件名（随 `write(…, files=…)` 带进去）
# 也认——拆解报告的关键帧就是这样进目录的。带路径的、外部的图片不带进来。
LOCAL_IMAGE = re.compile(r"^[^/\\:\s<>\"']+\.(?:jpe?g|png|gif|webp)$", re.IGNORECASE)


def _image(matched: re.Match[str]) -> str:
    alt, src = matched.group(1), matched.group(2)
    if src.lower().startswith("data:"):
        return f'<img src="{src}" alt="{alt}">'
    if LOCAL_IMAGE.match(src):
        return f'<img src="{src}" alt="{alt}">'
    return f"（图：{alt or '未命名'}——只有内联的 data: 地址或随交付物一起带进同一目录的图片能显示，这张没有带进来）"


def _link(matched: re.Match[str]) -> str:
    text, href = matched.group(1), matched.group(2)
    if SCRIPT_URL.match(re.sub(r"[\s\x00-\x20]", "", href)):
        return text  # javascript: 地址就是在执行脚本：只留文字
    return f'<a href="{href}">{text}</a>'


def inline(text: str) -> str:
    """一段行内文字：先整个转义（主稿里的原始 HTML 显示成文字，不执行），再加行内格式。"""
    stashed: list[str] = []

    def stash(matched: re.Match[str]) -> str:
        stashed.append(matched.group(1))
        return f"\x00{len(stashed) - 1}\x00"

    text = CODE_SPAN.sub(stash, escape(text, quote=True))
    text = IMAGE.sub(_image, text)
    text = LINK.sub(_link, text)
    text = BOLD.sub(r"<strong>\1</strong>", text)
    text = EM.sub(r"<em>\1</em>", text)
    text = DEL.sub(r"<del>\1</del>", text)
    return STASH.sub(lambda matched: f"<code>{stashed[int(matched.group(1))]}</code>", text)


def plain(text: str) -> str:
    """一段行内文字的纯文字样子（标签去掉、实体还原）：给 <title> 和清单用。"""
    return unescape(TAGS.sub("", inline(text)))


# ---- 块：把主稿读成一串块 ----


@dataclass
class Block:
    kind: str  # heading / para / code / quote / list / table / chart / rule / raw
    line: int  # 在第几行起的（报错用）
    level: int = 0  # heading 的级别
    text: str = ""
    info: str = ""  # code 围栏的信息串
    alert: str = ""  # quote 的提示种类
    ordered: bool = False
    rows: list[list[str]] = field(default_factory=list)
    aligns: list[str] = field(default_factory=list)
    directive: tuple[str, str] | None = None  # table 前面的标记：（metrics 或 table，标识）
    blocks: list[Block] = field(default_factory=list)  # quote 与 list 的里层
    items: list[list[Block]] = field(default_factory=list)  # list 的各项


def split_row(line: str) -> list[str]:
    """一行表格：去掉两头的竖线，按竖线分开（\\| 不算），每格去两头空白。"""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip().replace("\\|", "|") for cell in TABLE_SPLIT.split(stripped)]


def is_table(lines: list[str], at: int) -> bool:
    """从 at 起是不是一张表格：这一行像一行，下一行是对齐行。"""
    if at + 1 >= len(lines) or "|" not in lines[at]:
        return False
    cells = split_row(lines[at + 1])
    return bool(cells) and all(ALIGN.match(cell) for cell in cells)


def parse_table(lines: list[str], at: int, line_no: int) -> tuple[Block, int]:
    """读一张表格，返回（块，读到了第几行）。"""
    header = split_row(lines[at])
    aligns = []
    for cell in split_row(lines[at + 1]):
        aligns.append("right" if cell.endswith(":") else "center" if cell.startswith(":") else "")
    rows = [header]
    index = at + 2
    while index < len(lines) and "|" in lines[index] and lines[index].strip():
        rows.append(split_row(lines[index]))
        index += 1
    return Block("table", line_no, rows=rows, aligns=aligns), index


def parse_list(lines: list[str], at: int, line_no: int) -> tuple[Block, int]:
    """读一串列表（同一缩进、同一种标记），各项的里层递归去读。"""
    first = ITEM.match(lines[at])
    assert first is not None
    indent = len(first.group(1))
    ordered = first.group(2)[0].isdigit()
    items: list[list[Block]] = []
    index = at
    while index < len(lines):
        matched = ITEM.match(lines[index])
        if matched is None or len(matched.group(1)) != indent or matched.group(2)[0].isdigit() != ordered:
            break
        item_lines = [matched.group(3)]
        index += 1
        while index < len(lines) and lines[index].strip():
            deeper = ITEM.match(lines[index])
            if deeper is not None and len(deeper.group(1)) == indent:
                break  # 同层的下一项
            leading = len(lines[index]) - len(lines[index].lstrip(" "))
            if leading <= indent:
                break  # 不缩进的行：列表到此为止
            item_lines.append(lines[index][indent + 2 :] if len(lines[index]) > indent + 2 else lines[index].strip())
            index += 1
        items.append(parse_blocks(item_lines, line_no))
        while index < len(lines) and not lines[index].strip():
            # 空行隔开：后面如果还是同层的项，列表接着走；否则结束
            following = ITEM.match(lines[index + 1]) if index + 1 < len(lines) else None
            if following is not None and len(following.group(1)) == indent and following.group(2)[0].isdigit() == ordered:
                index += 1
            else:
                return Block("list", line_no, ordered=ordered, items=items), index
    return Block("list", line_no, ordered=ordered, items=items), index


def parse_blocks(lines: list[str], offset: int = 0) -> list[Block]:
    """把一段 Markdown 行读成一串块。offset 是这段在整份主稿里的起始行（报错用）。"""
    blocks: list[Block] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        here = offset + index + 1
        fence = FENCE.match(line)
        if fence:
            mark, info = fence.group(1), fence.group(2)
            body: list[str] = []
            index += 1
            while index < len(lines) and not (
                lines[index].strip().startswith(mark[0] * len(mark)) and set(lines[index].strip()) <= {mark[0]}
            ):
                body.append(lines[index])
                index += 1
            if index >= len(lines):
                raise ReportError(f"第 {here} 行的代码围栏（{mark}）没有合上：补一行同样的 {mark}。")
            index += 1
            if info == "report-chart":
                blocks.append(Block("chart", here, text="\n".join(body)))
            else:
                blocks.append(Block("code", here, text="\n".join(body), info=info))
            continue
        heading = HEADING.match(line)
        if heading and len(heading.group(1)) <= 6:
            blocks.append(Block("heading", here, level=len(heading.group(1)), text=heading.group(2)))
            index += 1
            continue
        if RULE.match(line):
            blocks.append(Block("rule", here))
            index += 1
            continue
        directive = DIRECTIVE.match(line.strip())
        if directive or ("report:" in line and line.strip().startswith("<!--")):
            if not directive:
                raise ReportError(f"第 {here} 行的标记看不懂：要写成 <!-- report:metrics --> 或 <!-- report:table 标识 -->。")
            look = index + 1
            while look < len(lines) and not lines[look].strip():
                look += 1
            if look >= len(lines) or not is_table(lines, look):
                raise ReportError(f"第 {here} 行的标记后面要紧跟一张表格（中间空几行没事）。")
            table, index = parse_table(lines, look, offset + look + 1)
            table.directive = ("metrics", "") if directive.group(1) == "metrics" else ("table", directive.group(2) or "")
            blocks.append(table)
            continue
        quote = QUOTE.match(line)
        if quote:
            collected: list[str] = []
            while index < len(lines) and QUOTE.match(lines[index]):
                collected.append(QUOTE.match(lines[index]).group(1))  # type: ignore[union-attr]
                index += 1
            alert = ""
            marker = re.match(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*$", collected[0].strip()) if collected else None
            if marker:
                alert = marker.group(1)
                collected = collected[1:]
            blocks.append(Block("quote", here, alert=alert, blocks=parse_blocks(collected, here)))
            continue
        if is_table(lines, index):
            table, index = parse_table(lines, index, here)
            blocks.append(table)
            continue
        if ITEM.match(line):
            listed, index = parse_list(lines, index, here)
            blocks.append(listed)
            continue
        if HTML_START.match(line):
            collected = []
            while index < len(lines) and lines[index].strip():
                collected.append(lines[index])
                index += 1
            blocks.append(Block("raw", here, text="\n".join(collected)))
            continue
        collected = [line]
        index += 1
        while index < len(lines) and lines[index].strip():
            collected.append(lines[index])
            index += 1
        blocks.append(Block("para", here, text=" ".join(part.strip() for part in collected)))
    return blocks


# ---- 图表：report-chart 围栏里的 JSON 配置 → 内联 SVG；表格是唯一数据源 ----


def number(cell: str, line: int) -> float:
    """一个数字格：照格式的约定认；认不出来就报错（不许静默省略图表）。"""
    text = cell.strip().replace("−", "-")
    if not NUMBER.match(text):
        raise ReportError(
            f"第 {line} 行附近的图表：数字格里写着「{cell.strip()}」，认不出来。"
            "单位要写在列名或配置的 unit 里，数字格里只写数（可以带千位逗号、百分号、负号、小数）。"
        )
    value = float(text.rstrip("%").replace(",", ""))
    if not math.isfinite(value):
        raise ReportError(f"第 {line} 行附近的图表：「{cell.strip()}」这个数画不出来。")
    return value


def fmt(value: float) -> str:
    """一个数在图上怎么写。"""
    return f"{value:,.6g}"


def chart(spec_text: str, line: int, tables: dict[str, Block]) -> str:
    """把一段 report-chart 配置画成一张内联 SVG 图。"""
    try:
        spec = json.loads(spec_text)
    except ValueError as error:
        raise ReportError(f"第 {line} 行的图表配置不是合法的 JSON（{error}）：多半是少了逗号、引号没用英文的。") from error
    if not isinstance(spec, dict):
        raise ReportError(f"第 {line} 行的图表配置应该是一个 JSON 对象（{{……}}）。")
    unknown = sorted(str(key) for key in spec if key not in CHART_KEYS)
    if unknown:
        raise ReportError(f"第 {line} 行的图表配置里有不认识的键「{'、'.join(unknown)}」：可以写的是 {'、'.join(CHART_KEYS)}。")
    missing = [key for key in ("type", "title", "table", "label", "values") if key not in spec]
    if missing:
        raise ReportError(f"第 {line} 行的图表配置缺了 {'、'.join(missing)}：这几样都要写，unit 可以不写。")
    kind = spec["type"]
    if kind not in ("bar", "line"):
        raise ReportError(f"第 {line} 行的图表类型「{kind}」不认识：可以写 bar（横向条形图）或 line（折线图）。")
    name = str(spec["table"])
    table = tables.get(name)
    if table is None:
        raise ReportError(f"第 {line} 行的图表引用的表格「{name}」不存在：用 <!-- report:table {name} --> 给一张表格起这个名字。")
    header = table.rows[0]
    if len(set(header)) != len(header):
        raise ReportError(f"图表引用的表格「{name}」的列名有重复：每列的名字要不一样。")
    if len(table.rows) < 2:
        raise ReportError(f"图表引用的表格「{name}」里没有数据行。")
    columns = spec["values"]
    if not isinstance(columns, list) or not columns or not all(isinstance(one, str) for one in columns):
        raise ReportError(f"第 {line} 行的图表配置里，values 要是一个由列名组成的数组。")
    if len(set(columns)) != len(columns):
        raise ReportError(f"第 {line} 行的图表配置里，values 有重复的列。")
    for wanted in [str(spec["label"]), *columns]:
        if wanted not in header:
            raise ReportError(f"图表要的列「{wanted}」在表格「{name}」里没有：这张表的列是 {'、'.join(header)}。")
    label_at = header.index(str(spec["label"]))
    labels = [row[label_at] if label_at < len(row) else "" for row in table.rows[1:]]
    raw = [row[header.index(one)] if header.index(one) < len(row) else "" for one in columns for row in table.rows[1:]]
    series = [[number(row[header.index(one)] if header.index(one) < len(row) else "", line) for row in table.rows[1:]] for one in columns]
    percents = [cell.endswith("%") for cell in raw]
    if any(percents) and not all(percents):
        raise ReportError(f"第 {line} 行的图表里，百分数和不带百分号的数混在了一起：一张图里要么都带 %，要么都不带。")
    unit = str(spec.get("unit") or "") or ("%" if all(percents) else "")
    title = str(spec["title"])
    low = min(0.0, min(min(one) for one in series))
    high = max(0.0, max(max(one) for one in series))
    if high == low:
        high = low + 1
    span = high - low
    if not math.isfinite(span) or span <= 0:
        raise ReportError(f"第 {line} 行的图表：数值的范围画不出来。")
    parts: list[str] = []

    def text(x: float, y: float, content: str, size: int = 12, anchor: str = "start", color: str = "") -> None:
        tint = f' fill="{color}"' if color else ""
        parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" text-anchor="{anchor}"{tint}>{escape(content)}</text>')

    if kind == "bar":
        group = 24 * len(series) + 14
        height = 44 + group * len(labels) + 30
        left, right = 160.0, 640.0

        def scale(value: float) -> float:
            return left + (value - low) / span * (right - left)

        zero = scale(0)
        for step in range(5):
            value = low + span * step / 4
            x = scale(value)
            parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="34" y2="{height - 26}" class="grid"/>')
            text(x, height - 8, fmt(value), 11, "middle", "var(--muted)")
        for i, label in enumerate(labels):
            top = 40 + i * group
            shown = label if len(label) <= 12 else label[:11] + "…"
            text(left - 10, top + 14, shown, 12, "end")
            for j, column in enumerate(columns):
                value = series[j][i]
                end = scale(value)
                y = top + j * 24
                parts.append(
                    f'<rect x="{min(zero, end):.1f}" y="{y}" width="{abs(end - zero):.1f}" height="17" rx="3" '
                    f'fill="{COLORS[j % len(COLORS)]}"><title>{escape(label)} · {escape(column)}：{escape(fmt(value))}{escape(unit)}</title></rect>'
                )
                if end >= zero:
                    text(end + 6, y + 13, fmt(value), 11, "start", "var(--muted)")
                else:
                    text(end - 6, y + 13, fmt(value), 11, "end", "var(--muted)")
        parts.append(f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="34" y2="{height - 26}" class="zero"/>')
    else:
        height = 340
        left, right, axis_top, axis_bottom = 64.0, 690.0, 24.0, 286.0

        def scale_y(value: float) -> float:
            return axis_bottom - (value - low) / span * (axis_bottom - axis_top)

        def scale_x(i: int) -> float:
            return (left + right) / 2 if len(labels) == 1 else left + i * (right - left) / (len(labels) - 1)

        for step in range(5):
            value = low + span * step / 4
            gy = scale_y(value)
            parts.append(f'<line x1="{left}" x2="{right}" y1="{gy:.1f}" y2="{gy:.1f}" class="grid"/>')
            text(left - 8, gy + 4, fmt(value), 11, "end", "var(--muted)")
        for j, column in enumerate(columns):
            color = COLORS[j % len(COLORS)]
            points = " ".join(f"{scale_x(i):.1f},{scale_y(value):.1f}" for i, value in enumerate(series[j]))
            parts.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2.5"/>')
            for i, value in enumerate(series[j]):
                parts.append(
                    f'<circle cx="{scale_x(i):.1f}" cy="{scale_y(value):.1f}" r="4" fill="{color}">'
                    f"<title>{escape(labels[i])} · {escape(column)}：{escape(fmt(value))}{escape(unit)}</title></circle>"
                )
        stride = max(1, math.ceil(len(labels) / 8))
        for i, label in enumerate(labels):
            if i % stride == 0 or i == len(labels) - 1:
                text(scale_x(i), axis_bottom + 20, label if len(label) <= 9 else label[:8] + "…", 11, "middle", "var(--muted)")
    legend = "".join(
        f'<span class="key"><i style="background:{COLORS[j % len(COLORS)]}"></i>{escape(column)}</span>' for j, column in enumerate(columns)
    )
    note = f"数据表：{name}" + (f" · 单位：{unit}" if unit else "") + (" · 横轴按数据行等间隔排列" if kind == "line" else "")
    return (
        f'<figure class="chart"><figcaption>{escape(title)}</figcaption><div class="legend">{legend}</div>'
        f'<svg viewBox="0 0 720 {height}" role="img" aria-label="{escape(title)}">'
        f"<title>{escape(title)}</title><desc>{escape(note)}；完整数值见正文的数据表。</desc>{''.join(parts)}</svg>"
        f'<div class="chart-note">{escape(note)}</div></figure>'
    )


# ---- 整页：块 → 自包含的 HTML ----

STYLE = """
body{background-color:var(--paper);color:var(--ink);font:15.5px/1.78 var(--body)}
.sheet{max-width:960px;margin:30px auto 64px;padding:42px 50px 36px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);box-shadow:var(--shadow-hard-lg);position:relative}
.sheet::before{content:"";position:absolute;left:50px;right:50px;top:0;height:3px;border-radius:0 0 3px 3px;background:var(--seam)}
.sheet > .eyebrow{margin:0 0 6px}
h1{margin:0 0 8px;font-size:clamp(32px,4vw,46px);line-height:1.08}
h2{margin:28px 0 12px;padding-top:22px;border-top:1.5px dashed var(--line-strong);font-size:25px;line-height:1.2}
h3{font-size:20px;line-height:1.3}
h4{font-size:17px}
a{color:var(--jade);text-underline-offset:3px}
code{font:13.5px/1.6 var(--mono);background:var(--faint);padding:1px 6px;border-radius:6px}
pre{background:var(--ink);color:var(--cream);border-radius:12px;padding:14px 16px;overflow-x:auto;font:13.5px/1.7 var(--mono)}
pre code{background:none;padding:0;color:inherit}
pre.raw-html{border:1.5px dashed var(--line-strong);background:var(--paper);color:var(--muted);white-space:pre-wrap}
blockquote{margin:14px 0;padding:12px 18px;border-left:4px solid var(--gold);background:rgba(232,176,46,.08);border-radius:0 12px 12px 0;color:var(--ink)}
hr{border:0;height:2px;background:var(--seam);opacity:.7;margin:26px 0}
.table-wrap{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard);overflow-x:auto;margin:14px 0}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border-bottom:1px solid var(--line);padding:10px 13px;text-align:left;vertical-align:top}
th{font-family:var(--mono);font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);border-bottom:1.5px solid var(--line-strong);background:rgba(244,239,223,.55)}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover{background:rgba(232,176,46,.08)}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:20px 0}
.metric{background:var(--paper);border:1.5px solid var(--line-strong);border-left:5px solid var(--gold);border-radius:14px;padding:14px 16px;box-shadow:var(--shadow-hard)}
.metric .name{font-family:var(--mono);font-size:11px;letter-spacing:.08em;color:var(--muted)}
.metric .value{font-family:var(--display);font-size:32px;line-height:1.15;margin:4px 0 2px;color:var(--ink)}
.metric .memo{font-size:13px;color:var(--muted)}
.callout{border-left:5px solid var(--moss);background:var(--paper);border-radius:0 14px 14px 0;padding:14px 18px;margin:16px 0;box-shadow:var(--shadow-hard)}
.callout .kind{font-family:var(--mono);font-size:11px;letter-spacing:.08em;color:var(--moss-deep);margin-bottom:2px}
.callout-note{border-left-color:var(--jade)}.callout-note .kind{color:#1C5C56}
.callout-tip{border-left-color:var(--moss)}.callout-tip .kind{color:var(--moss-deep)}
.callout-important{border-left-color:var(--gold)}.callout-important .kind{color:#6B4B04}
.callout-warning{border-left-color:var(--ember)}.callout-warning .kind{color:#963A16}
.callout-caution{border-left-color:var(--ember)}.callout-caution .kind{color:#963A16}
.chart{margin:20px 0;padding:16px 18px;border:1.5px solid var(--line-strong);border-radius:var(--radius);background:var(--card);box-shadow:var(--shadow-hard)}
.chart figcaption{font-family:var(--display);font-size:20px;margin-bottom:4px}
.chart svg{width:100%;height:auto;display:block}
.chart .grid{stroke:rgba(23,34,15,.12)}
.chart .zero{stroke:var(--ink)}
.chart text{fill:var(--ink);font-size:12px;font-family:var(--body)}
.legend{margin:6px 0 8px;font-size:13px;color:var(--muted)}
.legend .key{margin-right:16px;white-space:nowrap}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px}
.chart-note{font-size:12.5px;color:var(--muted);margin-top:6px}
.toc{margin:4px 0 20px;padding:12px 16px;background:var(--paper);border:1.5px solid var(--line-strong);border-radius:14px;font-size:14px}
.toc summary{cursor:pointer;font-family:var(--display);font-size:18px}
.toc ul{margin:8px 0 0;padding-left:1.4em}
.toc li{margin:3px 0}
.foot{margin:34px 0 0;padding-top:14px;border-top:1.5px dashed var(--line-strong);font-size:13px;color:var(--muted)}
@media (max-width:680px){.sheet{margin:0;padding:22px 18px;border:0;border-radius:0;box-shadow:none}.sheet::before{display:none}.page-wrap{padding:0} h1{font-size:30px}}
@media print{
  :root{--paper:#ffffff;--ink:#000000;--card:#ffffff;--line-strong:#cccccc;--line:#dddddd;--muted:#555555}
  html,body{background:#ffffff !important}
  body{margin:0}
  .dlv-bar,.print-btn{display:none !important}
  .sheet{max-width:none;margin:0;padding:0;border:0;border-radius:0;box-shadow:none}
  .sheet::before{display:none}
  .metric,.chart,pre,.callout,table{box-shadow:none}
  .metric,.chart,.callout,tr,figure{page-break-inside:avoid;break-inside:avoid}
  h1,h2,h3{page-break-after:avoid;break-after:avoid}
  .sheet,.metric,.chart,.callout,th,td{-webkit-print-color-adjust:exact;print-color-adjust:exact}
  a{color:var(--ink);text-decoration:none}
}
"""

# 顶部工具栏的「导出 PDF / 打印」按钮：脚本只写在 <script> 里、用 addEventListener 绑定，
# 不用 onclick 属性、不向外发任何请求——这样过 deliverable.self_contained 的自包含判定。
PRINT_SCRIPT = """<script>
document.addEventListener('DOMContentLoaded',function(){
  var button=document.getElementById('mmb-print');
  if(button){button.addEventListener('click',function(){window.print();});}
});
</script>"""


def render_blocks(blocks: list[Block], tables: dict[str, Block]) -> str:
    """把一串块渲染成 HTML。tables 是起了名字的表格（图表的数据源）。"""
    out: list[str] = []
    for block in blocks:
        if block.kind == "heading":
            out.append(f'<h{block.level} id="section-{block.line}">{inline(block.text)}</h{block.level}>')
        elif block.kind == "para":
            out.append(f"<p>{inline(block.text)}</p>")
        elif block.kind == "code":
            out.append(f"<pre><code>{escape(block.text)}</code></pre>")
        elif block.kind == "raw":
            out.append(f'<pre class="raw-html">{escape(block.text)}</pre>')
        elif block.kind == "rule":
            out.append("<hr>")
        elif block.kind == "quote":
            inner = render_blocks(block.blocks, tables)
            if block.alert:
                name = ALERT_NAMES[block.alert]
                out.append(f'<div class="callout callout-{block.alert.lower()}"><div class="kind">{name}</div>{inner}</div>')
            else:
                out.append(f"<blockquote>{inner}</blockquote>")
        elif block.kind == "list":
            tag = "ol" if block.ordered else "ul"
            rows = []
            for item in block.items:
                if len(item) == 1 and item[0].kind == "para":
                    rows.append(f"<li>{inline(item[0].text)}</li>")
                else:
                    rows.append(f"<li>{render_blocks(item, tables)}</li>")
            out.append(f"<{tag}>{''.join(rows)}</{tag}>")
        elif block.kind == "table":
            if block.directive and block.directive[0] == "metrics":
                cards = []
                for row in block.rows[1:]:
                    name = inline(row[0]) if row else ""
                    value = inline(row[1]) if len(row) > 1 else ""
                    memo = inline(row[2]) if len(row) > 2 else ""
                    cards.append(
                        f'<div class="metric"><div class="name">{name}</div><div class="value">{value}</div><div class="memo">{memo}</div></div>'
                    )
                out.append(f'<div class="metrics">{"".join(cards)}</div>')
            else:

                def aligned(tag: str, i: int, content: str) -> str:
                    style = f' style="text-align:{block.aligns[i]}"' if i < len(block.aligns) and block.aligns[i] else ""
                    return f"<{tag}{style}>{content}</{tag}>"

                head = "".join(aligned("th", i, inline(cell)) for i, cell in enumerate(block.rows[0]))
                body = []
                for row in block.rows[1:]:
                    cells = "".join(aligned("td", i, inline(row[i]) if i < len(row) else "") for i in range(len(block.rows[0])))
                    body.append(f"<tr>{cells}</tr>")
                anchor = f' id="table-{escape(block.directive[1])}"' if block.directive and block.directive[1] else ""
                out.append(f'<div class="table-wrap"{anchor}><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')
        elif block.kind == "chart":
            out.append(chart(block.text, block.line, tables))
    return "\n".join(out)


def render(source: str, source_name: str) -> tuple[str, str]:
    """把一份主稿渲染成（标题，整页 HTML）。标题取第一个一级标题，没有就用文件名。"""
    blocks = parse_blocks(source.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
    tables: dict[str, Block] = {}
    for block in blocks:
        if block.kind == "table" and block.directive and block.directive[0] == "table":
            name = block.directive[1]
            if name in tables:
                raise ReportError(f"第 {block.line} 行：表格的标识「{name}」用了两次，一张一个名。")
            tables[name] = block
        if block.kind == "table" and block.directive and block.directive[0] == "metrics":
            head = block.rows[0]
            if not 2 <= len(head) <= 3:
                raise ReportError(f"第 {block.line} 行：指标卡片这张表要两三列（名称、数值，说明可以不写），现在有 {len(head)} 列。")
    heading = next((block for block in blocks if block.kind == "heading" and block.level == 1), None)
    title_text = plain(heading.text) if heading else Path(source_name).stem
    toc = [
        f'<li><a href="#section-{block.line}">{inline(block.text)}</a></li>'
        for block in blocks
        if block.kind == "heading" and block.level in (2, 3)
    ]
    body = render_blocks(blocks, tables)
    toc_html = f'<details class="toc"><summary>报告目录</summary><ul>{"".join(toc)}</ul></details>' if toc else ""
    bar = (
        '<header class="dlv-bar">'
        f'<div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">'
        "<b>Make Money Buddy</b><em>报告</em></div>"
        '<div class="spacer"></div>'
        f'<span class="meta">{brain.today()}</span>'
        '<button type="button" class="btn gold print-btn" id="mmb-print">导出 PDF / 打印</button>'
        "</header>"
    )
    foot = (
        f'<footer class="foot">这份报告在 {brain.today()} 生成，存在你的电脑上。'
        "要改就回到对话里改主稿，再渲染一次；渲染出来是下一版，这一版不变。</footer>"
    )
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{theme.logo_data_uri()}">
<title>{escape(title_text)}</title>
<style>{theme.css(True)}{STYLE}</style>
</head>
<body>
{bar}
<main class="sheet">
<p class="eyebrow">报告 · {brain.today()}</p>
{toc_html}
{body}
{foot}
</main>
{PRINT_SCRIPT}
</body>
</html>
"""
    return title_text, html


# ---- 写成交付物 ----


def existing(home: Path) -> dict[str, list[tuple[int, str]]]:
    """已经渲染过的报告：来源（主稿的位置）→ 各版（版本号，清单里的编号）。"""
    found: dict[str, list[tuple[int, str]]] = {}
    root = deliverable.folder(home) / SKILL
    if not root.is_dir():
        return found
    for manifest_path in sorted(root.glob("*/manifest.json")):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("来源"), str) and isinstance(data.get("版本"), int):
            found.setdefault(data["来源"], []).append((data["版本"], str(data.get("编号", ""))))
    return found


def versions_of(home: Path, serial: str) -> list[int]:
    """某个编号已有哪几版。"""
    root = deliverable.folder(home) / SKILL
    if not root.is_dir():
        return []
    found: list[int] = []
    for manifest_path in root.glob(f"{serial}-v*/manifest.json"):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("版本"), int):
            found.append(data["版本"])
    return found


def next_serial(home: Path) -> str:
    """下一份报告的编号：现有最大的加一，至少从 001 起。"""
    root = deliverable.folder(home) / SKILL
    numbers: list[int] = []
    if root.is_dir():
        for one in root.glob("*-v*"):
            head = one.name.split("-v", 1)[0]
            if head.isdigit():
                numbers.append(int(head))
    return f"{max(numbers, default=0) + 1:03d}"


def next_version(home: Path, source: Path, serial: str | None = None) -> tuple[str, int]:
    """这份主稿下一次会存成哪一号、第几版。

    同一份主稿（按主稿位置认）沿用它的编号、版本加一；没存过的按下一号新起。
    `write` 与要预知落点的调用方（例如拆解先写大脑页面、再渲染报告）共用这一处规则。
    """
    given = str(source)
    if serial is None:
        known = existing(home)
        serial = max(known[given], key=lambda item: item[0])[1] if given in known else next_serial(home)
    return serial, max(versions_of(home, serial), default=0) + 1


def write(
    home: Path,
    source: Path,
    serial: str | None,
    pages: list[str],
    files: Mapping[str, Path] | None = None,
    project: str = "",
) -> tuple[Path, str, int]:
    """渲染主稿并写成交付物，返回（交付物的目录，标题，版本）。

    files 是随页的图片这类大件：文件名 → 此刻在会员电脑上的位置，由交付物写入时复制进同一个目录。
    页面里用不带路径的文件名引用它们（拆解报告的关键帧就是这样）。
    """
    try:
        text = source.read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise ReportError(f"找不到主稿 {source}。先照 SKILL.md 把报告写成一个 Markdown 文件。") from error
    except UnicodeDecodeError as error:
        raise ReportError(f"主稿 {source} 不是 UTF-8 编码，读不出来。把它另存为 UTF-8，再运行一次。") from error
    except OSError as error:
        raise ReportError(f"主稿 {source} 读不出来（{error.strerror or error}）。") from error
    title, html = render(text, source.name)
    brain_root = brain.folder(home)
    linked = list(pages)
    try:
        relative = source.resolve().relative_to(brain_root.resolve())
        note = f"brain/{relative.as_posix()}"
        if note not in linked:
            linked.append(note)  # 主稿就在大脑里：关联自动写上
    except (OSError, ValueError):
        pass
    given = str(source)
    serial, version = next_version(home, source, serial)
    manifest = {
        "标题": title,
        "类型": TYPE,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": linked,
        "来源": given,
    }
    if project:
        manifest["项目"] = project
    placed = deliverable.write(home, SKILL, f"{serial}-v{version}", manifest, html, files=files)
    return placed, title, version


USAGE = (
    "用法：python3 baogao.py 主稿 [--编号 N] [--大脑页面 路径]\n"
    "把一份 Markdown 主稿渲染成一页自包含的报告，写成交付物（工作台的左边菜单里能看）。\n"
    "\n"
    "选项：\n"
    "  --编号 N              改一份旧报告：渲染出来是那份的下一版（不写就是新的一份，或照主稿位置认出旧的那份）\n"
    "  --大脑页面 路径       这份报告关联的大脑页面（相对 ~/.mmb/ 的路径），可以重复写\n"
    "  -h, --help            看这份用法说明\n"
)


def run(repo: Path, home: Path, argv: list[str]) -> int:
    """报告的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    from .usage import Parser

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = Parser(prog="python3 baogao.py", usage_text=USAGE, entry="python3 baogao.py")
    parser.add_argument("source", metavar="主稿", help="Markdown 主稿")
    parser.add_argument("--编号", dest="serial", metavar="N", default=None, help="改一份旧报告：它的编号")
    parser.add_argument("--大脑页面", dest="pages", action="append", default=[], metavar="路径", help="关联的大脑页面，可以重复写")
    try:
        args = parser.parse_args(argv)
        serial = None
        if args.serial is not None:
            digits = str(args.serial).strip()
            if not digits.isdigit():
                print(f"问题：编号要写成数字，例如 1 或 001（工作台的菜单里看得到每份报告的编号）。")
                return 1
            serial = f"{int(digits):03d}"
        placed, title, version = write(home, Path(str(args.source)).expanduser(), serial, [str(page) for page in args.pages])
    except ReportError as error:
        print(f"问题：{error}")
        return 1
    except (deliverable.DeliverableError, OSError) as error:
        print(f"问题：写交付物时出了问题（{error}）。看看家目录是不是有写入权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：报告渲染出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(f"已生成报告：《{title}》第 {version} 版（{TYPE}）。")
    print(f"  页面：{show(placed / 'index.html')}（用浏览器打开就能看）")
    print()
    print("跟会员说一句（用大白话）：报告做好了，在工作台左边菜单的「报告」里；")
    print(f"运行 {entry_command('workbench')} 打开工作台就能看到。想改就改主稿再渲染一次，是下一版，旧的都留着。")
    return 0
