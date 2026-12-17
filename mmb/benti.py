"""本体页与定位二级：从真实大脑与定位报告交付物渲染，只读、自包含、不联网。

本体页读六块设定：人设（SOUL.md）、画像（USER.md）、我的生意、我的品味、账号档案、我的洞察，
按每块的真实完成度与大脑里攒下的内容算三档成长（初识 / 熟悉 / 默契），并摆出中性科技风 SVG 人形、
设定关系金线和卡片详情。定位二级读「定位报告」交付物，支持最新一版与历史版本切换；没有时给正式提示。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import brain, brainview, deliverable, dongcha, sucai, theme


class PositioningNotFound(Exception):
    """找不到这一版定位报告：工作台回 404。"""


@dataclass(frozen=True)
class CardSpec:
    """一块设定的固定配置：名字、颜色、读取位置、原记录地址与关联关系。"""

    key: str
    kicker: str
    name: str
    tone: str
    address: str
    relative: str
    root: bool
    relation_ids: str
    missing_title: str
    missing_hint: str


CARDS: tuple[CardSpec, ...] = (
    CardSpec(
        "soul",
        "01 · 人设",
        "人设",
        "gold",
        "/brain/page/SOUL.md",
        "SOUL.md",
        True,
        "zhanghao,huaxiang",
        "还没有这份记录",
        "在对话里说说你是什么样的人，采访就会替你记下来。",
    ),
    CardSpec(
        "pinwei",
        "02 · 我的品味",
        "我的品味",
        "jade",
        "/brain/page/pinwei/main.md",
        "pinwei/main.md",
        False,
        "huaxiang,shengyi,dongcha",
        "还没有这份记录",
        "在对话里说「帮我梳理我的品味」，采访会整理出你的语气和禁区。",
    ),
    CardSpec(
        "shengyi",
        "03 · 我的生意",
        "我的生意",
        "leaf",
        "/brain/page/shengyi/main.md",
        "shengyi/main.md",
        False,
        "huaxiang,pinwei",
        "还没有这份记录",
        "在对话里说「帮我梳理我的生意」，采访会从材料里整理出来。",
    ),
    CardSpec(
        "huaxiang",
        "04 · 画像",
        "画像",
        "ember",
        "/brain/page/USER.md",
        "USER.md",
        True,
        "soul,pinwei,shengyi",
        "还没有这份记录",
        "完成采访后，这里会出现对你的了解。",
    ),
    CardSpec(
        "zhanghao",
        "05 · 账号档案",
        "账号档案",
        "jade",
        "/brain/page/zhanghao/main.md",
        "zhanghao/main.md",
        False,
        "soul,dongcha",
        "还没有这份记录",
        "完成采访后，这里会出现你的平台和账号信息。",
    ),
    CardSpec(
        "dongcha",
        "06 · 我的洞察",
        "我的洞察",
        "gold",
        "/brain/list/dongcha",
        "",
        False,
        "pinwei,zhanghao",
        "还没有记下你的洞察",
        "在对话里说出你的要求、判断或习惯，这里就会替你记下来。",
    ),
)

# 画布上的四条关系：放在人形两侧的空档里（百分比位置按舞台大小算）。
RELATIONS: tuple[tuple[str, str, str, float, float], ...] = (
    ("soul", "zhanghao", "定下说话方式", 29.5, 21.5),
    ("huaxiang", "pinwei", "决定什么值得讲", 68.5, 29.5),
    ("shengyi", "huaxiang", "生意从哪来", 28.5, 70.5),
    ("dongcha", "pinwei", "", 67.5, 73.5),
)

STAGE_NAMES: dict[int, str] = {1: "初识", 2: "熟悉", 3: "默契"}

KV_LINE = re.compile(r"^\s*[-*]\s*([^：:]{1,40})[：:]\s*(.*)$")
PLAIN_KV = re.compile(r"^\s*([^：:]{1,16})[：:]\s*(.+)$")

# 读取正文时认的常见栏目名：有冒号的正文行只有对上这些名字才当栏目值。
KNOWN_LABELS: frozenset[str] = frozenset(
    (
        *brain.SHENGYI_FIELDS,
        *brain.PINWEI_FIELDS,
        "平台",
        "品牌名",
        "主页",
        "定位",
        "账号",
        "账号名",
        "名称",
        "自我介绍",
        "素材",
        "口吻（默认）",
        "采访沉淀",
    )
)

# 展示给会员时替换掉的内部叫法（避免把开发/测试口吻带到界面上）。
DISPLAY_LABELS: dict[str, str] = {
    "主页": "账号地址",
}

# 一个值是不是「还没填」的样子：空、待确认、跳过了、还没有都算没填。
EMPTY_VALUES: frozenset[str] = frozenset(("", "待确认", "（待确认）", "（还没有）", "没答", "还没答"))


@dataclass(frozen=True)
class InsightItem:
    """一条我的洞察在页面上的只读快照。"""

    serial: str
    title: str
    quote: str
    category: str
    date: str
    rule: str
    writeback: str
    href: str


@dataclass(frozen=True)
class SettingCard:
    """一张设定卡：标题、摘要、完整度、详情与原记录入口。"""

    key: str
    kicker: str
    name: str
    title: str
    excerpt: str
    completeness: int
    status: str
    tone: str
    detail_html: str
    rel_tags: tuple[str, ...]
    link: str
    has_content: bool
    sub: str
    relation_ids: str


@dataclass(frozen=True)
class Growth:
    """按本体完整度与大脑积累算出的成长状态。"""

    stage: int
    name: str
    body_score: int
    brain_count: int
    active_cards: int


@dataclass(frozen=True)
class PositioningVersion:
    """一版定位报告交付物。"""

    skill: str
    serial: str
    version: int
    title: str
    date: str
    summary: str
    entry: str
    href: str


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _clip(text: str, limit: int) -> str:
    """把一段文字压成一行并截短，空串原样返回；展示前换掉内部叫法。"""
    clean = " ".join(brainview.display_text(text).split())
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip() + "…"


def _meaningful(value: str) -> bool:
    """这个值算不算真正写了内容（占位、待确认、跳过的不算）。"""
    text = " ".join(str(value).split())
    if text in EMPTY_VALUES:
        return False
    if text.startswith("（待确认") or text.startswith("（还没有"):
        return False
    if "初始化时跳过了" in text or "跳过了" in text:
        return False
    if text.startswith("（会员选择不看"):
        return False
    return bool(text)


def _display_body(body: str) -> str:
    """展示时把内部栏目叫法换成会员好懂的说法（只改显示，不改大脑里的原文）。"""
    text = body
    for label, shown in DISPLAY_LABELS.items():
        text = text.replace(f"{label}：", f"{shown}：").replace(f"{label}:", f"{shown}:")
    return brainview.display_text(text)


def _sections(body: str) -> list[tuple[str, list[str]]]:
    """把正文按 ## 小节切开；返回（小节名，去掉空行的行列表）。"""
    sections: list[tuple[str, list[str]]] = []
    current: str | None = None
    rows: list[str] = []
    for raw in body.splitlines():
        line = raw.strip()
        if line.startswith("# "):
            if current is not None:
                sections.append((current, rows))
                current = None
                rows = []
            continue
        if line.startswith("## "):
            if current is not None:
                sections.append((current, rows))
            current = line[3:].strip()
            rows = []
            continue
        if current is not None and line:
            rows.append(line)
    if current is not None:
        sections.append((current, rows))
    return sections


def _paragraphs(body: str) -> list[str]:
    """正文里真正有内容的段落：去掉标题行、拆掉列表符号，空行分开。"""
    paras: list[str] = []
    current: list[str] = []
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            if current:
                paras.append(" ".join(current))
                current = []
            continue
        if line.startswith("#"):
            continue
        if line.startswith("- ") or line.startswith("* "):
            line = line[2:].strip()
        if not line:
            continue
        current.append(line)
    if current:
        paras.append(" ".join(current))
    return [para for para in paras if _meaningful(para)]


def _section_text(rows: list[str]) -> str:
    """一个小节的值：去掉列表符号，拼接有意义的行。"""
    cleaned: list[str] = []
    for raw in rows:
        line = raw.strip()
        if line.startswith("- ") or line.startswith("* "):
            line = line[2:].strip()
        if _meaningful(line):
            cleaned.append(line)
    return "；".join(cleaned)


def _pairs_from_body(body: str) -> list[tuple[str, str]]:
    """从正文的「- 栏目：值」与常见栏目行里取出（栏目，值）。"""
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in body.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        matched = KV_LINE.match(line)
        if matched is None:
            plain = PLAIN_KV.match(line)
            if plain is None or plain.group(1).strip() not in KNOWN_LABELS:
                continue
            matched = plain
        key = matched.group(1).strip()
        value = matched.group(2).strip()
        if not key or not value or key in seen:
            continue
        seen.add(key)
        pairs.append((key, value))
    return pairs


def _page_exists(home: Path, spec: CardSpec) -> bool:
    if not spec.relative:
        return False
    root = brain.folder(home)
    candidate = root / Path(*spec.relative.split("/"))
    try:
        return candidate.is_file()
    except OSError:
        return False


def _read_card_page(home: Path, spec: CardSpec) -> dict[str, Any] | None:
    if not spec.relative:
        return None
    try:
        if spec.root:
            return brainview.read_root_page(home, spec.relative)
        domain, _, rest = spec.relative.partition("/")
        if not rest:
            return None
        return brainview.read_page(home, domain, rest)
    except brainview.BrainViewError:
        return None


def _blank_page(page: dict[str, Any]) -> bool:
    """占位页或模板页不算有内容。"""
    fields = page.get("字段") or {}
    if str(fields.get("占位") or "") == "是":
        return True
    body = str(page.get("正文") or "")
    if not body.strip():
        return True
    if "由会员自己写：他是谁" in body or brain.SOUL_TEMPLATE_LEGACY in body:
        return True
    if "（还没有：第一次采访时" in body or brain.USER_TEMPLATE_LEGACY in body:
        return True
    return False


def _insight_items(home: Path) -> list[InsightItem]:
    """我的洞察：全部条目，新的日期在前。"""
    records = brainview.list_pages(home, dongcha.DOMAIN)
    items: list[InsightItem] = []
    for record in records:
        relative = str(record.get("文件") or "")
        if not relative:
            continue
        try:
            detail = brainview.read_page(home, dongcha.DOMAIN, relative)
        except brainview.BrainViewError:
            continue
        fields = detail["字段"]
        serial = Path(relative).stem
        items.append(
            InsightItem(
                serial=serial,
                title=str(record.get("标题") or fields.get("标题") or relative),
                quote=str(fields.get("原话") or ""),
                category=str(fields.get("类别") or "要求"),
                date=str(fields.get("日期") or ""),
                rule=str(fields.get("规则") or "单次"),
                writeback=str(fields.get("写回") or ""),
                href=f"/brain/page/{brainview.encode_path(dongcha.DOMAIN)}/{brainview.encode_path(relative)}",
            )
        )
    items.sort(key=lambda item: (item.date, item.serial), reverse=True)
    return items


def _detail_html_for_page(body: str, hint: str) -> str:
    """卡片详情里的正文：复用大脑浏览的 Markdown 渲染（全部转义）。"""
    if not body.strip():
        return f'<p class="none">{_esc(hint)}</p>'
    return f'<div class="d-rich">{brainview.markdown(_display_body(body))}</div>'


def _build_card(
    home: Path,
    spec: CardSpec,
    insights: list[InsightItem],
) -> SettingCard:
    """按一块设定的真实数据组装卡片；缺页与空值给正式空态。"""
    exists = _page_exists(home, spec)
    if spec.key == "dongcha":
        return _build_dongcha_card(spec, insights, exists=True)

    page = _read_card_page(home, spec)
    if page is None or _blank_page(page):
        return SettingCard(
            key=spec.key,
            kicker=spec.kicker,
            name=spec.name,
            title=spec.missing_title,
            excerpt=spec.missing_hint,
            completeness=0,
            status="还没写",
            tone=spec.tone,
            detail_html=f'<p class="none">{_esc(spec.missing_title)}。{_esc(spec.missing_hint)}</p>',
            rel_tags=_base_rel_tags(spec.key, insights),
            link=spec.address if exists else "",
            has_content=False,
            sub=f"{spec.name} · 还没写",
            relation_ids=spec.relation_ids,
        )

    fields = page.get("字段") or {}
    body = str(page.get("正文") or "")
    updated = str(fields.get("更新") or fields.get("日期") or "")
    pairs = _pairs_from_body(body)
    pair_values: dict[str, str] = {}
    for key, value in pairs:
        if key not in pair_values and _meaningful(value):
            pair_values[key] = value
    front_values: dict[str, str] = {}
    for key, value in fields.items():
        if key in ("页面", "占位", "初始化", "更新", "标签", "关联", "项目"):
            continue
        if _meaningful(str(value)):
            front_values[key] = str(value)

    paragraphs = _paragraphs(body)
    sections = _sections(body)
    section_values: list[tuple[str, str]] = []
    for heading, rows in sections:
        value = _section_text(rows)
        if _meaningful(value):
            section_values.append((heading, value))

    detail_html = _detail_html_for_page(body, "这份记录还没有正文。")
    title = ""
    excerpt = ""
    completeness = 0
    status = "还没写"

    if spec.key == "soul":
        paragraphs = [para for para in paragraphs if para != spec.name]
        completeness = 100 if paragraphs else 0
        title = _clip(paragraphs[0], 26) if paragraphs else spec.name
        excerpt = _clip("；".join(paragraphs) if paragraphs else spec.missing_hint, 120)
        status = _status(completeness, bool(paragraphs))
    elif spec.key == "huaxiang":
        facts = [(heading, value) for heading, value in section_values if value]
        if not facts:
            facts = [("介绍", para) for para in paragraphs if para]
        completeness = min(100, round(len(facts) / 4 * 100))
        fact_map = {heading: value for heading, value in facts if heading}
        title_value = fact_map.get("自我介绍") or (facts[0][1] if facts else "")
        title = _clip(title_value, 26) if title_value else spec.name
        other_values = [value for heading, value in facts if value != title_value]
        excerpt = _clip("；".join(other_values) if other_values else (paragraphs[0] if paragraphs else spec.missing_hint), 120)
        status = _status(completeness, bool(facts))
    else:
        expected: tuple[str, ...]
        if spec.key == "shengyi":
            expected = brain.SHENGYI_FIELDS
        elif spec.key == "pinwei":
            expected = brain.PINWEI_FIELDS
        else:
            expected = ("平台", "品牌名", "主页", "定位")
        values: dict[str, str] = {}
        for key in expected:
            value = pair_values.get(key) or front_values.get(key) or ""
            if _meaningful(value):
                values[key] = value
        completeness = min(100, round(len(values) / len(expected) * 100)) if expected else 0
        if completeness == 0 and paragraphs:
            # 自由写的页面：栏目名对不上，但正文有内容，给一点完整度并照常摆出来。
            completeness = 20
        preferred: tuple[str, ...]
        if spec.key == "shengyi":
            preferred = ("卖什么", "凭什么由你讲", "卖给谁")
        elif spec.key == "pinwei":
            preferred = ("语气", "口头禅", "题材禁区")
        else:
            preferred = ("品牌名", "账号名", "账号", "名称", "平台")
        title_value = next((values[key] for key in preferred if values.get(key)), "")
        if not title_value:
            title_value = next(iter(values.values()), "")
        if not title_value and paragraphs:
            title_value = paragraphs[0]
        title = _clip(title_value, 26) if title_value else spec.name
        other_values = [value for value in values.values() if value != title_value]
        if paragraphs and not other_values:
            other_values = paragraphs
        excerpt = _clip("；".join(other_values) if other_values else spec.missing_hint, 120)
        status = _status(completeness, bool(values or paragraphs))

    has_content = not _blank_page(page) and (bool(paragraphs) or bool(section_values) or bool(pair_values) or bool(front_values))
    sub_parts = [spec.name]
    if updated:
        sub_parts.append(f"更新于 {updated}")
    sub_parts.append(f"完整度 {completeness}%")
    return SettingCard(
        key=spec.key,
        kicker=spec.kicker,
        name=spec.name,
        title=title,
        excerpt=excerpt,
        completeness=completeness,
        status=status,
        tone=spec.tone,
        detail_html=detail_html,
        rel_tags=_base_rel_tags(spec.key, insights),
        link=spec.address if exists else "",
        has_content=has_content,
        sub=" · ".join(sub_parts),
        relation_ids=spec.relation_ids,
    )


def _build_dongcha_card(spec: CardSpec, insights: list[InsightItem], *, exists: bool) -> SettingCard:
    count = len(insights)
    long_count = sum(1 for item in insights if item.rule == "长期规则")
    if count == 0:
        return SettingCard(
            key=spec.key,
            kicker=spec.kicker,
            name=spec.name,
            title=spec.missing_title,
            excerpt=spec.missing_hint,
            completeness=0,
            status="还没写",
            tone=spec.tone,
            detail_html=f'<p class="none">{_esc(spec.missing_title)}。{_esc(spec.missing_hint)}</p>',
            rel_tags=_base_rel_tags(spec.key, insights),
            link=spec.address if exists else "",
            has_content=False,
            sub=f"{spec.name} · 还没有记下",
            relation_ids=spec.relation_ids,
        )
    completeness = min(100, count * 20 + long_count * 10)
    titles = "；".join(f"「{brainview.display_text(item.title)}」" for item in insights[:3])
    rows: list[str] = []
    for item in insights:
        tags = f'<span class="tag{" gold" if item.rule == "长期规则" else ""}">{_esc(brainview.display_text(item.rule))}</span>'
        quote = f'<p class="d-quote">{_esc(brainview.display_text(item.quote))}</p>' if item.quote else ""
        writeback = (
            f'<span class="tag jade">{_esc(brainview.display_text(item.writeback))}</span>' if item.writeback else ""
        )
        rows.append(
            '<li class="d-insight">'
            f'<a href="{_esc(item.href)}">{_esc(brainview.display_text(item.title))}</a>{tags}{writeback}'
            f"{quote}</li>"
        )
    detail_html = (
        f'<p class="meta">共 {count} 条洞察 · {long_count} 条长期规则</p>'
        f'<ul class="d-insights">{"".join(rows)}</ul>'
    )
    summary_parts = [f"{count} 条洞察"]
    if long_count:
        summary_parts.append(f"{long_count} 条长期规则")
    sub = f"{spec.name} · " + " · ".join(summary_parts)
    return SettingCard(
        key=spec.key,
        kicker=spec.kicker,
        name=spec.name,
        title=f"已记下 {count} 条洞察",
        excerpt=_clip(titles if titles else spec.missing_hint, 120),
        completeness=completeness,
        status=f"{count} 条",
        tone=spec.tone,
        detail_html=detail_html,
        rel_tags=_base_rel_tags(spec.key, insights),
        link=spec.address,
        has_content=True,
        sub=sub,
        relation_ids=spec.relation_ids,
    )


def _status(completeness: int, has_content: bool) -> str:
    if not has_content:
        return "还没写"
    if completeness >= 80:
        return "完整"
    if completeness >= 40:
        return "成形"
    return "起步"


def _base_rel_tags(key: str, insights: list[InsightItem]) -> tuple[str, ...]:
    long_count = sum(1 for item in insights if item.rule == "长期规则")
    if key == "soul":
        return ("账号档案 · 定下说话方式", "画像 · 我是谁")
    if key == "pinwei":
        insight_tag = f"我的洞察 · {long_count} 条长期规则" if long_count else "我的洞察 · 还没有长期规则"
        return (insight_tag, "我的生意 · 服务谁", "画像 · 决定什么值得讲")
    if key == "shengyi":
        return ("画像 · 读者是谁", "我的品味 · 我们不讲什么")
    if key == "huaxiang":
        return ("人设 · 怎么开口", "我的品味 · 决定什么值得讲", "我的生意 · 生意从哪来")
    if key == "zhanghao":
        return ("人设 · 定下说话方式", "我的洞察 · 补过设定")
    return ("我的品味 · 改过设定", "账号档案 · 补过设定")


def brain_accumulation(home: Path) -> int:
    """大脑里真正攒下的内容条数：跳过空页、占位页与默认模板。"""
    root = brain.folder(home)
    if not root.is_dir():
        return 0
    count = 0
    try:
        paths = sorted(root.rglob("*.md"))
    except (OSError, ValueError):
        return 0
    for path in paths:
        try:
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
        except (OSError, ValueError):
            continue
        if any(brainview.bad_segment(part) for part in rel.split("/")):
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        stripped = text.strip()
        if not stripped:
            continue
        if rel == "SOUL.md" and stripped == brain.SOUL_TEMPLATE.strip():
            continue
        if rel == "MEMORY.md" and stripped == brain.MEMORY_TEMPLATE.strip():
            continue
        if "（还没有：第一次采访时" in stripped or brain.USER_TEMPLATE_LEGACY in stripped:
            continue
        try:
            if brain.read_field(path, "占位") == "是":
                continue
        except OSError:
            continue
        count += 1
    return count


def growth_of(cards: list[SettingCard], brain_count: int) -> Growth:
    """按六块设定的平均完整度与大脑积累算成长三档。"""
    body_score = round(sum(card.completeness for card in cards) / len(cards)) if cards else 0
    active = sum(1 for card in cards if card.has_content)
    if body_score >= 75 and brain_count >= 12:
        stage = 3
    elif body_score >= 35 or brain_count >= 8:
        stage = 2
    else:
        stage = 1
    return Growth(stage=stage, name=STAGE_NAMES[stage], body_score=body_score, brain_count=brain_count, active_cards=active)


def _sucai_counts(home: Path) -> tuple[int, dict[str, int]]:
    """素材库条数与各类型条数（视频 / 图片 / 音频 / 文本 / 文档）。"""
    counts = {sucai.KIND_VIDEO: 0, sucai.KIND_IMAGE: 0, sucai.KIND_AUDIO: 0, sucai.KIND_TEXT: 0, sucai.KIND_DOCUMENT: 0}
    root = sucai.root(home)
    try:
        if not root.is_dir():
            return 0, counts
        pages = sorted(root.glob(f"*/{sucai.PAGE_NAME}"))
    except OSError:
        return 0, counts
    total = 0
    for page in pages:
        try:
            if not page.is_file():
                continue
        except OSError:
            continue
        total += 1
        try:
            kind = brain.read_field(page, "类型") or sucai.KIND_VIDEO
        except OSError:
            kind = sucai.KIND_VIDEO
        if kind in counts:
            counts[kind] += 1
    return total, counts


HM_SVG = """<svg viewBox="0 0 440 560" role="img" aria-label="本体人形">
  <defs>
    <radialGradient id="hmHalo" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#F2C445" stop-opacity=".22"/>
      <stop offset="55%" stop-color="#F2C445" stop-opacity=".06"/>
      <stop offset="100%" stop-color="#F2C445" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="hmBody" x1="0" y1="0" x2=".35" y2="1">
      <stop offset="0%" stop-color="#FFFDF4"/>
      <stop offset="58%" stop-color="#E9F1E4"/>
      <stop offset="100%" stop-color="#E3C47A"/>
    </linearGradient>
    <linearGradient id="hmLine" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="55%" stop-color="#D6F0E4"/>
      <stop offset="100%" stop-color="#E8B02E"/>
    </linearGradient>
    <linearGradient id="hmVisor" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#F2C445"/>
      <stop offset="50%" stop-color="#FFF9E4"/>
      <stop offset="100%" stop-color="#F2C445"/>
    </linearGradient>
    <linearGradient id="hmCircuit" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#F4D583"/>
      <stop offset="100%" stop-color="#7FD9C7"/>
    </linearGradient>
    <radialGradient id="hmCore" cx="36%" cy="34%" r="68%">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="55%" stop-color="#F4C64F"/>
      <stop offset="100%" stop-color="#D9A21F"/>
    </radialGradient>
    <filter id="hmGlow" x="-80%" y="-80%" width="260%" height="260%">
      <feGaussianBlur stdDeviation="3.6" result="b"/>
      <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
  </defs>
  <ellipse class="hm-aura" cx="220" cy="286" rx="190" ry="224" fill="url(#hmHalo)"/>
  <circle class="hm-ring hm-ring-1 hm-s2" cx="220" cy="286" r="168"/>
  <circle class="hm-ring hm-ring-2 hm-s3" cx="220" cy="286" r="202"/>
  <g class="hm-s2">
    <path class="hm-cross" d="M 86 176 v 8 M 82 180 h 8"/>
    <path class="hm-cross" d="M 350 150 v 8 M 346 154 h 8"/>
    <path class="hm-cross" d="M 354 338 v 8 M 350 342 h 8"/>
    <path class="hm-cross" d="M 112 428 v 8 M 108 432 h 8"/>
    <path class="hm-cross" d="M 332 430 v 8 M 328 434 h 8"/>
    <path class="hm-cross" d="M 240 40 v 8 M 236 44 h 8"/>
  </g>
  <ellipse class="hm-orbit hm-orbit-1 hm-s2" cx="220" cy="298" rx="160" ry="42" transform="rotate(-11 220 298)"/>
  <ellipse class="hm-orbit hm-orbit-2 hm-s3" cx="220" cy="248" rx="156" ry="38" transform="rotate(13 220 248)"/>
  <ellipse cx="220" cy="504" rx="96" ry="14" fill="#050A03" opacity=".5"/>
  <ellipse cx="220" cy="500" rx="122" ry="22" fill="none" stroke="#F2C445" stroke-opacity=".24" stroke-width="1.2" stroke-dasharray="4 10"/>
  <ellipse cx="220" cy="500" rx="66" ry="12" fill="none" stroke="#7FD9C7" stroke-opacity=".16" stroke-width="1"/>
  <g class="hm-figure">
    <path class="hm-limb hm-limb-leg" d="M 205.5 338 C 202.5 384 201.5 428 202.5 462 C 201.5 476 195 484 181 490"/>
    <path class="hm-limb hm-limb-leg" d="M 234.5 338 C 237.5 384 238.5 428 237.5 462 C 238.5 476 245 484 259 490"/>
    <g class="hm-s2">
      <path class="hm-cuff" d="M 194 450 C 199 452 206 452 211 450"/>
      <path class="hm-cuff" d="M 246 450 C 241 452 234 452 229 450"/>
    </g>
    <path class="hm-shape" d="M 220 164 C 202 164 188 170 180 182 C 174 194 172 210 172 228 C 172 252 180 274 184 296 C 186 310 186 326 184 340 C 196 348 208 350 220 350 C 232 350 244 348 256 340 C 254 326 254 310 256 296 C 260 274 268 252 268 228 C 268 210 266 194 260 182 C 252 170 238 164 220 164 Z"/>
    <path class="hm-shape" d="M 211 138 C 211 150 208 158 204 166 L 236 166 C 232 158 229 150 229 138 Z"/>
    <rect class="hm-shape" x="192" y="80" width="56" height="64" rx="26"/>
    <rect class="hm-visor" x="201" y="105" width="38" height="12" rx="6"/>
    <circle class="hm-temple" cx="189" cy="114" r="2.4"/>
    <circle class="hm-temple" cx="251" cy="114" r="2.4"/>
    <g class="hm-circuit">
      <path d="M 220 205 L 220 190 L 196 180 L 184 187"/>
      <path d="M 220 205 L 220 190 L 244 180 L 256 187"/>
      <path d="M 220 240 L 220 260 L 200 274"/>
      <path d="M 220 240 L 220 260 L 240 274"/>
    </g>
    <g class="hm-node">
      <circle cx="184" cy="187" r="2.6"/>
      <circle cx="256" cy="187" r="2.6"/>
      <circle cx="200" cy="274" r="2.2"/>
      <circle cx="240" cy="274" r="2.2"/>
    </g>
    <circle class="hm-node-jade" cx="220" cy="190" r="2.2"/>
    <path class="hm-limb" d="M 180 190 C 166 206 152 232 146 260 C 142 288 146 314 156 336"/>
    <path class="hm-limb" d="M 260 190 C 274 206 288 232 294 260 C 298 288 294 314 284 336"/>
    <ellipse class="hm-hand" cx="159" cy="348" rx="5.4" ry="8" transform="rotate(-8 159 348)"/>
    <ellipse class="hm-hand" cx="281" cy="348" rx="5.4" ry="8" transform="rotate(8 281 348)"/>
    <g class="hm-s3">
      <path class="hm-cuff" d="M 146 320 C 150 323 155 324 160 323"/>
      <path class="hm-cuff" d="M 294 320 C 290 323 285 324 280 323"/>
    </g>
    <circle class="hm-core-glow" cx="220" cy="222" r="26"/>
    <circle class="hm-core-ring" cx="220" cy="222" r="17"/>
    <circle class="hm-core-ring2" cx="220" cy="222" r="12"/>
    <circle class="hm-core" cx="220" cy="222" r="5.6"/>
    <g class="hm-rays hm-s3">
      <line x1="220" y1="194" x2="220" y2="200"/>
      <line x1="220" y1="244" x2="220" y2="250"/>
      <line x1="192" y1="222" x2="198" y2="222"/>
      <line x1="242" y1="222" x2="248" y2="222"/>
      <line x1="200" y1="202" x2="205" y2="207"/>
      <line x1="240" y1="202" x2="235" y2="207"/>
      <line x1="200" y1="242" x2="205" y2="237"/>
      <line x1="240" y1="242" x2="235" y2="237"/>
    </g>
    <circle class="hm-burst" cx="220" cy="222" r="20"/>
  </g>
</svg>"""

BENTI_STYLE = """
.benti .page-head{margin-bottom:18px}
.head-side{display:flex;align-items:stretch;gap:10px;flex-wrap:wrap}
.growth-box{background:var(--card);border:1.5px solid var(--line-strong);border-radius:14px;padding:8px 10px 8px 13px;box-shadow:var(--shadow-hard);display:flex;flex-direction:column;gap:6px;min-width:218px}
.growth-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px}
.growth-head .gl{font-family:var(--mono);font-size:9.5px;letter-spacing:.12em;color:var(--muted);text-transform:uppercase}
.growth-head .stage-name{font-family:var(--display);font-size:18px;color:var(--moss-deep)}
.seg{display:flex;background:var(--paper);border:1.5px solid var(--line);border-radius:10px;padding:2px;gap:2px}
.seg button{flex:1;display:block;text-align:center;border:0;background:transparent;border-radius:7px;padding:3px 8px;font-size:12px;font-weight:600;color:var(--muted);box-shadow:none;cursor:pointer}
.seg button:hover{color:var(--ink);background:transparent;transform:none;box-shadow:none}
.seg button.on{background:var(--ink);color:var(--cream)}
.growth-meta{display:flex;justify-content:space-between;font-family:var(--mono);font-size:9.5px;color:var(--muted);letter-spacing:.02em}
.chamber{height:660px;margin-top:4px}
.chamber-top{position:absolute;top:16px;left:22px;right:22px;display:flex;justify-content:space-between;align-items:center;gap:12px;z-index:6;pointer-events:none}
.chamber-tag{font-size:10.5px;letter-spacing:.14em;color:var(--gold-soft);opacity:.85}
.chamber-hint{font-size:11.5px;color:rgba(253,248,233,.52)}
#avatar-wrap{position:absolute;inset:0;z-index:2}
.veins{position:absolute;inset:0;width:100%;height:100%;z-index:1;pointer-events:none;overflow:visible}
.vein-labels{position:absolute;inset:0;z-index:5;pointer-events:none}
.vein-label{position:absolute;transform:translate(-50%,-50%);display:inline-flex;align-items:center;gap:5px;font-family:var(--mono);font-size:10px;letter-spacing:.02em;color:var(--gold-soft);background:rgba(13,21,9,.86);border:1px solid rgba(242,196,69,.42);padding:3px 9px;border-radius:999px;white-space:nowrap;backdrop-filter:blur(5px);transition:opacity .18s ease,background .18s ease,color .18s ease,border-color .18s ease;opacity:.92}
.vein-label::before{content:"";width:5px;height:5px;border-radius:50%;background:var(--glow)}
.vein-label.hot{background:var(--gold);color:var(--ink);border-color:var(--gold);opacity:1}
.vein-label.hot::before{background:var(--ink)}
.mobile-relations{display:none}
.avatar-figure{position:absolute;inset:0;display:grid;place-items:center;overflow:hidden}
.hm-rotor{width:min(100%,560px);height:100%;padding:20px 0 16px;display:grid;place-items:center;transform:perspective(1000px) rotateY(var(--hm-tilt,0deg)) scale(var(--hm-scale,1));transition:transform .45s cubic-bezier(.2,.8,.2,1);cursor:grab;touch-action:pan-y;outline:none}
.hm-rotor.dragging{cursor:grabbing;transition:none}
.hm-rotor:focus-visible{outline:2px solid var(--gold);outline-offset:-6px;border-radius:18px}
.hm-rotor svg{width:100%;height:100%;max-height:590px;display:block;overflow:visible}
.hm-figure{animation:hm-float 5.2s ease-in-out infinite;transform-origin:220px 470px}
@keyframes hm-float{0%,100%{transform:translateY(0)}50%{transform:translateY(-6px)}}
.hm-aura{transform-box:fill-box;transform-origin:center;animation:hm-breathe 6.4s ease-in-out infinite}
@keyframes hm-breathe{0%,100%{opacity:.78;transform:scale(.985)}50%{opacity:1;transform:scale(1.025)}}
.hm-ring{fill:none;stroke:#F2C445;stroke-width:1.1}
.hm-ring-1{stroke-dasharray:2 10;opacity:.3;transform-box:view-box;transform-origin:220px 286px;animation:hm-spin 52s linear infinite}
.hm-ring-2{stroke-dasharray:1 12;opacity:.2;transform-box:view-box;transform-origin:220px 286px;animation:hm-spin 80s linear infinite reverse}
@keyframes hm-spin{to{transform:rotate(360deg)}}
.hm-orbit{fill:none;stroke:#F2C445;stroke-width:1;stroke-dasharray:5 9;opacity:.26}
.hm-orbit-1{transform-box:view-box;transform-origin:220px 298px;animation:hm-orbit 7s ease-in-out infinite}
.hm-orbit-2{opacity:.2;transform-box:view-box;transform-origin:220px 248px;animation:hm-orbit 9s ease-in-out infinite reverse}
@keyframes hm-orbit{0%,100%{opacity:.14}50%{opacity:.36}}
.hm-shape{fill:url(#hmBody);fill-opacity:var(--hm-fill,.24);stroke:url(#hmLine);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.hm-visor{fill:url(#hmVisor);opacity:.9}
.hm-temple{fill:#F4D583;opacity:.85}
.hm-limb{fill:none;stroke:url(#hmBody);stroke-width:9.5;stroke-linecap:round;filter:url(#hmGlow)}
.hm-limb-leg{stroke-width:11}
.hm-hand{fill:url(#hmBody);stroke:url(#hmLine);stroke-width:1.4;stroke-opacity:.9}
.hm-circuit{fill:none;stroke:url(#hmCircuit);stroke-width:1.35;stroke-linecap:round;stroke-linejoin:round;opacity:.78}
.hm-node{fill:#F4D583}
.hm-node-jade{fill:#8FE3D4}
.hm-cuff{fill:none;stroke:#F2C445;stroke-width:2.4;stroke-linecap:round;opacity:.8}
.hm-core-glow{fill:#F2C445;filter:url(#hmGlow);opacity:.36}
.hm-core-ring{fill:none;stroke:#F2C445;stroke-width:1.3;stroke-dasharray:2 4;transform-box:view-box;transform-origin:220px 222px;animation:hm-spin 18s linear infinite}
.hm-core-ring2{fill:none;stroke:rgba(244,213,131,.55);stroke-width:1}
.hm-core{fill:url(#hmCore);stroke:#FFF9E4;stroke-width:1;transform-box:view-box;transform-origin:220px 222px;animation:hm-core-pulse 3.4s ease-in-out infinite}
@keyframes hm-core-pulse{0%,100%{transform:scale(.9)}50%{transform:scale(1.14)}}
.hm-rays{stroke:#F4D583;stroke-width:1.4;stroke-linecap:round;opacity:.85}
.hm-cross{stroke:#F4D583;stroke-width:1.5;stroke-linecap:round;opacity:.75;transform-box:fill-box;transform-origin:center;animation:hm-twinkle 3.2s ease-in-out infinite}
.hm-cross:nth-of-type(2n){animation-delay:-1.3s}
.hm-cross:nth-of-type(3n){animation-delay:-2.2s}
@keyframes hm-twinkle{0%,100%{opacity:.18}50%{opacity:.9}}
.hm-burst{fill:none;stroke:#F4D583;stroke-width:2;opacity:0;transform-box:view-box;transform-origin:220px 222px}
.hm-rotor.pulse .hm-burst{animation:hm-burst .9s ease-out}
@keyframes hm-burst{0%{opacity:.8;transform:scale(.4)}100%{opacity:0;transform:scale(2.7)}}
.hm-rotor.pulse .hm-core{animation:hm-core-pop .6s ease}
@keyframes hm-core-pop{40%{transform:scale(1.7)}100%{transform:scale(1)}}
.avatar-figure[data-stage="1"]{--hm-scale:.93;--hm-fill:.08}
.avatar-figure[data-stage="2"]{--hm-scale:1;--hm-fill:.15}
.avatar-figure[data-stage="3"]{--hm-scale:1.05;--hm-fill:.23}
.avatar-figure[data-stage="1"] .hm-visor{opacity:.55}
.avatar-figure[data-stage="1"] .hm-circuit{opacity:.35}
.avatar-figure[data-stage="2"] .hm-circuit{opacity:.62}
.avatar-figure[data-stage="1"] .hm-core-glow{opacity:.16}
.avatar-figure[data-stage="1"] .hm-core{animation:none;transform:scale(.88);opacity:.72}
.avatar-figure[data-stage="2"] .hm-core-glow{opacity:.28}
.avatar-figure[data-stage="1"] .hm-s2,.avatar-figure[data-stage="1"] .hm-s3,.avatar-figure[data-stage="2"] .hm-s3{display:none}
.cards-layer{position:absolute;inset:0;z-index:4;pointer-events:none}
.setting-card{position:absolute;width:250px;min-height:154px;background:var(--card);color:var(--ink);text-align:left;border:1.5px solid rgba(23,34,15,.30);border-radius:16px;padding:12px 14px 11px 17px;box-shadow:4px 5px 0 rgba(0,0,0,.35);pointer-events:auto;cursor:pointer;transition:transform .18s ease,box-shadow .18s ease,border-color .18s ease;--tone:var(--moss)}
.setting-card::before{content:"";position:absolute;left:0;top:15px;bottom:15px;width:4px;border-radius:0 4px 4px 0;background:var(--tone)}
.setting-card:hover,.setting-card:focus-visible{transform:translateY(-3px) rotate(-.35deg);box-shadow:6px 8px 0 rgba(0,0,0,.40);border-color:var(--gold);outline:none}
.setting-card .row1{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px}
.setting-card .kicker{font-family:var(--mono);font-size:9px;letter-spacing:.1em;color:var(--muted)}
.setting-card h3{font-family:var(--display);font-size:19px;line-height:1.15;margin:0 0 5px}
.setting-card .excerpt{font-size:12px;line-height:1.52;color:#4B5241;margin:0 0 8px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.setting-card .foot{display:flex;align-items:center;justify-content:space-between;gap:8px;border-top:1px dashed var(--line);padding-top:6px}
.setting-card .meter{display:flex;gap:3px}
.setting-card .meter i{width:13px;height:4px;border-radius:2px;background:rgba(23,34,15,.12)}
.setting-card .meter i.on{background:var(--tone)}
.setting-card .pct{font-family:var(--mono);font-size:9.5px;color:var(--muted)}
.setting-card .go{font-size:11px;font-family:var(--mono);color:var(--moss-deep);white-space:nowrap;text-decoration:none}
.setting-card a.go:hover{text-decoration:underline;color:var(--ink)}
.c-soul{left:24px;top:64px;--tone:var(--gold)}
.c-pinwei{left:24px;top:236px;--tone:var(--jade)}
.c-shengyi{left:24px;top:408px;--tone:var(--moss)}
.c-huaxiang{right:24px;top:64px;--tone:var(--ember)}
.c-zhanghao{right:24px;top:236px;--tone:var(--jade)}
.c-dongcha{right:24px;top:408px;--tone:var(--gold)}
.chamber-foot{position:absolute;left:0;right:0;bottom:0;z-index:6;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 24px 14px;background:linear-gradient(transparent,rgba(10,17,7,.72));pointer-events:none}
.avatar-pill{display:inline-flex;align-items:center;gap:9px;font-family:var(--mono);font-size:10.5px;color:var(--gold-soft);letter-spacing:.04em}
.avatar-pill i{width:7px;height:7px;border-radius:50%;background:var(--gold);box-shadow:0 0 0 4px rgba(232,176,46,.18)}
.foot-note{font-size:11.5px;color:rgba(253,248,233,.55);text-align:right}
.below{display:grid;grid-template-columns:1.05fr .95fr 1.1fr;gap:16px;margin-top:20px}
.below .card{display:flex;flex-direction:column;gap:6px}
.below .card h2{font-size:21px;margin:3px 0 2px}
.below .card p{color:var(--muted);font-size:13.5px;margin:0}
.below .card .card-foot{margin-top:auto;padding-top:10px;display:flex;align-items:center;justify-content:space-between;gap:10px}
.mini-stats{display:flex;gap:7px;flex-wrap:wrap;margin-top:4px}
.quote-line{font-family:var(--display);font-size:17px;line-height:1.35;color:var(--ink);margin:0}
.quote-src{font-family:var(--mono);font-size:10px;color:var(--muted);letter-spacing:.04em}
.detail-card{background:var(--card);border:1.5px solid var(--ink);border-radius:20px;box-shadow:8px 10px 0 rgba(23,34,15,.28);padding:24px 26px;color:var(--ink)}
.detail-card .d-top{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:6px}
.detail-card h2{font-size:32px;margin:2px 0 4px;line-height:1.1}
.detail-card .d-sub{color:var(--muted);font-size:13px;margin:0 0 14px}
.detail-card .d-body{font-size:14.5px;line-height:1.8;margin:0 0 16px;max-height:48vh;overflow:auto}
.detail-card .d-body .d-rich>:first-child{margin-top:0}
.detail-card .d-body h1{font-size:22px;margin:.2em 0}
.detail-card .d-body h2{font-size:19px;margin:1em 0 .3em}
.detail-card .d-body h3{font-size:17px;margin:.8em 0 .3em}
.detail-card .d-body p{margin:.4em 0}
.detail-card .d-body ul,.detail-card .d-body ol{margin:.3em 0;padding-left:1.4em}
.detail-card .d-body .d-insights{list-style:none;padding:0;margin:0}
.detail-card .d-body .d-insight{border:1.5px solid var(--line);border-radius:12px;padding:10px 12px;margin:0 0 10px;background:var(--paper)}
.detail-card .d-body .d-insight a{font-weight:700;margin-right:8px}
.detail-card .d-body .d-quote{margin:6px 0 0;color:var(--muted)}
.detail-card .d-rel{display:flex;flex-wrap:wrap;gap:7px;margin-bottom:18px}
.detail-card .d-actions{display:flex;justify-content:flex-end;gap:9px;flex-wrap:wrap}
.x-close{width:34px;height:34px;border-radius:10px;border:1.5px solid var(--line-strong);background:transparent;display:grid;place-items:center;font-size:15px;box-shadow:none;padding:0}
.x-close:hover{background:var(--faint);transform:none;box-shadow:none}
@media (max-width:1100px){
  .setting-card{width:224px;padding:11px 11px 10px 15px}
  .setting-card h3{font-size:17.5px}
  .below{grid-template-columns:1fr 1fr}
  .below .card:last-child{grid-column:1/-1}
}
@media (max-width:860px){
  .chamber{height:auto;padding-bottom:0}
  .chamber-top{position:static;padding:14px 16px 0}
  .chamber-hint{display:none}
  #avatar-wrap{position:relative;height:420px;inset:auto}
  .hm-rotor{padding:10px 0 8px}
  .veins{display:none}
  .vein-labels{display:none}
  .mobile-relations{display:flex;flex-wrap:wrap;gap:5px;padding:0 13px 12px;position:relative;z-index:4}
  .mobile-relations span{display:inline-flex;align-items:center;gap:5px;font-family:var(--mono);font-size:9px;letter-spacing:.02em;color:var(--gold-soft);background:rgba(13,21,9,.7);border:1px solid rgba(242,196,69,.32);border-radius:999px;padding:3px 8px}
  .mobile-relations span::before{content:"";width:5px;height:5px;border-radius:50%;background:var(--glow)}
  .cards-layer{position:static;display:grid;grid-template-columns:1fr 1fr;gap:10px;padding:4px 12px 18px;pointer-events:auto}
  .setting-card{position:relative;inset:auto !important;width:auto;min-height:0;box-shadow:2px 3px 0 rgba(0,0,0,.32)}
  .setting-card h3{font-size:17px}
  .chamber-foot{position:static;background:transparent;padding:8px 14px 12px;flex-direction:column;align-items:flex-start;gap:4px;border-top:1px dashed rgba(244,239,223,.16)}
  .foot-note{text-align:left}
  .below{grid-template-columns:1fr}
  .below .card:last-child{grid-column:auto}
  .head-side{width:100%}
  .growth-box{flex:1;min-width:0}
}
@media (max-width:520px){
  .cards-layer{grid-template-columns:1fr}
  #avatar-wrap{height:380px}
}
"""

DINGWEI_STYLE = """
.dw-back{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.report-card{margin:0 0 18px}
.report-title-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.report-title-row h2{margin:0;font-size:26px;line-height:1.2}
.report-sub{color:var(--muted);font-size:13px;margin:6px 0 0}
.report-summary{color:var(--muted);font-size:14px;margin:8px 0 0}
.version-bar{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 0}
.report-frame{width:100%;height:min(78vh,900px);min-height:520px;border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);background:var(--card);box-shadow:var(--shadow-hard-lg);display:block}
@media (max-width:760px){.report-frame{height:70vh;min-height:420px}}
"""


def _shell(title: str, body_html: str, style: str, script: str = "") -> str:
    """把本体相关页面装进一页自包含 HTML（共享设计系统 + 页面样式）。"""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_esc(title)}</title>",
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<style>{theme.css(False)}{brainview.STYLE}{style}</style>",
        "</head>",
        "<body>",
        body_html,
    ]
    if script:
        parts.append(f"<script>{script}</script>")
    parts += ["</body>", "</html>"]
    return "\n".join(parts) + "\n"


def _relation_lines(insights: list[InsightItem]) -> list[tuple[str, str, str, float, float]]:
    long_count = sum(1 for item in insights if item.rule == "长期规则")
    fourth = f"{long_count} 条长期规则改过设定" if long_count else "洞察会慢慢改过设定"
    lines: list[tuple[str, str, str, float, float]] = []
    for a, b, label, left, top in RELATIONS:
        if a == "dongcha":
            label = fourth
        lines.append((a, b, label, left, top))
    return lines


def _card_html(card: SettingCard) -> str:
    bars = "".join(
        f'<i class="{"on" if index < round(card.completeness / 100 * 6) else ""}"></i>' for index in range(6)
    )
    link_html = (
        f'<a class="go" href="{_esc(card.link)}">翻开 →</a>'
        if card.link
        else '<span class="go">还没写</span>'
    )
    return (
        f'<div class="setting-card c-{_esc(card.key)}" role="button" tabindex="0" '
        f'data-id="{_esc(card.key)}" data-rel="{_esc(card.relation_ids)}" data-completeness="{card.completeness}">'
        f'<div class="row1"><span class="kicker">{_esc(card.kicker)}</span>'
        f'<span class="tag {_esc(card.tone)}">{_esc(card.status)}</span></div>'
        f"<h3>{_esc(card.title)}</h3>"
        f'<p class="excerpt">{_esc(card.excerpt)}</p>'
        f'<div class="foot"><span class="meter" aria-hidden="true">{bars}</span>'
        f'<span class="pct">{card.completeness}%</span>{link_html}</div>'
        "</div>"
    )


def render_about(home: Path) -> str:
    """本体页：六块设定从真实大脑读取，带人形、成长三档、关系金线与卡片详情。"""
    from . import benti_growth

    return benti_growth.render(home)


def _legacy_render_about(home: Path) -> str:
    """旧的舞台版本暂留作迁移参考，不再由工作台调用。"""
    insights = _insight_items(home)
    cards = [_build_card(home, spec, insights) for spec in CARDS]
    brain_count = brain_accumulation(home)
    growth = growth_of(cards, brain_count)
    relations = _relation_lines(insights)
    sucai_total, sucai_kinds = _sucai_counts(home)

    card_data: dict[str, dict[str, str]] = {}
    for card in cards:
        card_data[card.key] = {
            "kicker": card.kicker,
            "title": card.title,
            "sub": card.sub,
            "html": card.detail_html,
            "rel": "".join(card.rel_tags),
            "link": card.link,
            "linkLabel": "打开我的洞察" if card.key == "dongcha" else "打开完整记录",
        }
    data_json = json.dumps(card_data, ensure_ascii=False).replace("</", "<\\/")

    growth_buttons = "".join(
        f'<button type="button" data-stage="{stage}" class="{"on" if stage == growth.stage else ""}" '
        f'aria-pressed="{"true" if stage == growth.stage else "false"}">{STAGE_NAMES[stage]}</button>'
        for stage in (1, 2, 3)
    )
    relation_labels = "".join(
        f'<span class="vein-label" data-a="{_esc(a)}" data-b="{_esc(b)}" '
        f'style="left:{left}%;top:{top}%">{_esc(label)}</span>'
        for a, b, label, left, top in relations
    )
    relation_mobile = "".join(
        f"<span>{_esc(label_text)}</span>"
        for label_text in (
            "人设 ↔ 账号档案 · 定下说话方式",
            "画像 ↔ 我的品味 · 决定什么值得讲",
            "我的生意 ↔ 画像 · 生意从哪来",
            f"我的洞察 → 我的品味 · {relations[3][2]}",
        )
    )
    cards_html = "".join(_card_html(card) for card in cards)

    if sucai_total:
        kind_order = (sucai.KIND_VIDEO, sucai.KIND_IMAGE, sucai.KIND_AUDIO, sucai.KIND_TEXT, sucai.KIND_DOCUMENT)
        stats = "".join(
            f'<span class="tag">{_esc(kind)} {sucai_kinds[kind]}</span>'
            for kind in kind_order
            if sucai_kinds.get(kind)
        )
        sucai_block = (
            f"<h2>{sucai_total} 条素材已收好</h2>"
            f'<div class="mini-stats">{stats}</div>'
            '<div class="card-foot"><span class="mono" style="font-size:10px;color:var(--muted)">'
            '按标签、描述或口播内容都能搜</span>'
            '<a class="btn sm" href="/brain/sucai">看全部素材 →</a></div>'
        )
    else:
        sucai_block = (
            '<h2>还没有素材</h2><p>把视频、图片、音频和文本交给我，素材库就会替你收好。</p>'
            '<div class="card-foot"><span class="mono" style="font-size:10px;color:var(--muted)">'
            '按标签、描述或口播内容都能搜</span>'
            '<a class="btn sm" href="/brain/sucai">打开素材库 →</a></div>'
        )

    if insights:
        latest = insights[0]
        quote = latest.quote or latest.title
        latest_block = (
            f'<p class="quote-line">「{_esc(_clip(quote, 60))}」</p>'
            f'<div class="card-foot"><span class="quote-src">来自 {_esc(latest.date or "最近")}'
            f' · {_esc(latest.rule)}</span>'
            '<a class="btn sm ghost" href="/brain/list/dongcha">全部洞察 →</a></div>'
        )
    else:
        latest_block = (
            '<p class="quote-line">还没有记下你的洞察</p>'
            '<div class="card-foot"><span class="quote-src">在对话里说说你的要求、判断或习惯</span>'
            '<a class="btn sm ghost" href="/brain/list/dongcha">全部洞察 →</a></div>'
        )

    body = (
        f'<div class="page-wrap benti" data-growth="{growth.stage}">'
        '<header class="page-head">'
        "<div>"
        '<span class="eyebrow">本体 · 六块设定</span>'
        "<h1>你的本体</h1>"
        '<p class="lede">六块设定拼成一个你。填得越全、大脑攒得越多，这里的你就越清晰。</p>'
        "</div>"
        '<div class="head-side"><div class="growth-box">'
        f'<div class="growth-head"><span class="gl">成长状态</span><span class="stage-name" id="stage-name">{growth.name}</span></div>'
        f'<div class="seg" role="group" aria-label="预览成长状态">{growth_buttons}</div>'
        f'<div class="growth-meta"><span>设定 {growth.active_cards} / 6 块</span><span>大脑 {growth.brain_count} 条</span></div>'
        "</div></div>"
        "</header>"
        '<section class="chamber stage-window window-corners" id="chamber" aria-label="本体人形">'
        '<div class="chamber-top">'
        '<div class="chamber-tag mono">我的舞台 · 本体</div>'
        '<div class="chamber-hint">拖动人形转一转 · 点卡片看设定 · 点一下打个招呼</div>'
        "</div>"
        '<div id="avatar-wrap">'
        f'<div class="avatar-figure" id="avatar-figure" data-stage="{growth.stage}">'
        '<div class="hm-rotor" id="hm-rotor" tabindex="0" role="img" aria-label="本体人形，拖拽可转动，点一下打个招呼">'
        f"{HM_SVG}</div></div></div>"
        '<svg class="veins" id="veins" aria-hidden="true"></svg>'
        f'<div class="vein-labels" id="vein-labels" aria-hidden="true">{relation_labels}</div>'
        f'<div class="mobile-relations" aria-label="设定关系">{relation_mobile}</div>'
        f'<div class="cards-layer">{cards_html}</div>'
        '<div class="chamber-foot">'
        f'<span class="avatar-pill"><i></i>你的分身 · <span id="foot-stage">{growth.name}档</span>'
        f" · 设定 {growth.active_cards}/6 · 大脑 {growth.brain_count} 条</span>"
        '<span class="foot-note">成长 = 设定填得全不全 × 大脑攒得多不多 · 只看你的设定，不展开大脑里的每一条内容</span>'
        "</div>"
        "</section>"
        '<section class="below">'
        '<article class="card">'
        '<span class="eyebrow">下一步</span>'
        "<h2>设定是根，内容是果</h2>"
        "<p>这里只呈现「你是什么样的人」。你的素材、对标、选题、逐字稿和洞察，都在大脑里。</p>"
        '<div class="card-foot">'
        f'<span class="mono" style="font-size:10px;color:var(--muted)">{growth.brain_count} 条内容</span>'
        '<a class="btn sm primary" href="/brain">打开我的大脑 →</a>'
        "</div></article>"
        f'<article class="card"><span class="eyebrow">素材库入口</span>{sucai_block}</article>'
        f'<article class="card"><span class="eyebrow">最近一条洞察</span>{latest_block}</article>'
        "</section>"
        "</div>"
        '<div class="scrim" id="scrim"></div>'
        '<div class="modal" id="modal" role="dialog" aria-modal="true" aria-label="设定详情">'
        '<div class="detail-card">'
        '<div class="d-top"><span class="eyebrow" id="d-kicker">设定</span>'
        '<button class="x-close" id="d-close" type="button" aria-label="关闭">✕</button></div>'
        '<h2 id="d-title">设定</h2>'
        '<p class="d-sub" id="d-sub"></p>'
        '<div class="d-body" id="d-body"></div>'
        '<div class="d-rel" id="d-rel"></div>'
        '<div class="d-actions"><button class="btn ghost" id="d-cancel" type="button">先看看</button>'
        '<a class="btn primary" id="d-open" href="#">去大脑里看 →</a></div>'
        "</div></div>"
    )
    script = (
        "(function(){\n"
        "var CARDS = " + data_json + ";\n"
        'var modal=document.getElementById("modal"),scrim=document.getElementById("scrim");\n'
        "function closeModal(){modal.classList.remove(\"open\");scrim.classList.remove(\"open\");}\n"
        "function openCard(id){var d=CARDS[id];if(!d)return;\n"
        'document.getElementById("d-kicker").textContent=d.kicker;\n'
        'document.getElementById("d-title").textContent=d.title;\n'
        'document.getElementById("d-sub").textContent=d.sub;\n'
        'document.getElementById("d-body").innerHTML=d.html;\n'
        'var rel=document.getElementById("d-rel");rel.innerHTML="";\n'
        'if(d.rel){d.rel.split("\\u0001").forEach(function(text){if(!text)return;var s=document.createElement("span");s.className="tag";s.textContent=text;rel.appendChild(s);});}\n'
        'var open=document.getElementById("d-open");\n'
        'if(d.link){open.href=d.link;open.textContent=(d.linkLabel||"打开完整记录")+" →";open.classList.remove("hidden");}else{open.classList.add("hidden");}\n'
        'modal.classList.add("open");scrim.classList.add("open");}\n'
        'document.querySelectorAll(".setting-card").forEach(function(card){\n'
        'card.addEventListener("click",function(ev){if(ev.target&&ev.target.closest&&ev.target.closest("a"))return;openCard(card.getAttribute("data-id"));});\n'
        'card.addEventListener("keydown",function(ev){if(ev.key==="Enter"||ev.key===" "){if(ev.target&&ev.target.closest&&ev.target.closest("a"))return;ev.preventDefault();openCard(card.getAttribute("data-id"));}});\n'
        "});\n"
        'document.getElementById("d-close").addEventListener("click",closeModal);\n'
        'document.getElementById("d-cancel").addEventListener("click",closeModal);\n'
        'scrim.addEventListener("click",closeModal);\n'
        'document.addEventListener("keydown",function(e){if(e.key==="Escape")closeModal();});\n'
        'var chamber=document.getElementById("chamber"),veins=document.getElementById("veins");\n'
        'function cardEl(id){return chamber.querySelector(".c-"+id);}\n'
        "function anchor(card,toward){var cr=card.getBoundingClientRect(),wr=chamber.getBoundingClientRect();"
        "var cx=cr.left-wr.left+cr.width/2,cy=cr.top-wr.top+cr.height/2;var left=cx<wr.width/2;"
        "var x=left?cr.right-wr.left:cr.left-wr.left;var y=cy;"
        "if(Math.abs(toward.x-cx)>Math.abs(toward.y-cy)*1.4){x=cx;y=cy<toward.y?cr.bottom-wr.top:cr.top-wr.top;}"
        "return {x:x,y:y};}\n"
        "function drawVeins(){if(!chamber.offsetWidth||window.innerWidth<=860){veins.innerHTML=\"\";return;}"
        "var wr=chamber.getBoundingClientRect();veins.setAttribute(\"viewBox\",\"0 0 \"+wr.width+\" \"+wr.height);"
        "var center={x:wr.width/2,y:wr.height/2-6};"
        "var html=\"<defs><radialGradient id='halo' cx='50%' cy='50%' r='50%'><stop offset='0%' stop-color='#F2C445' stop-opacity='.16'/><stop offset='100%' stop-color='#F2C445' stop-opacity='0'/></radialGradient></defs>\";"
        "html+=\"<circle cx='\"+center.x+\"' cy='\"+center.y+\"' r='235' fill='url(#halo)'/>\";"
        "html+=\"<ellipse cx='\"+center.x+\"' cy='\"+center.y+\"' rx='176' ry='158' fill='none' stroke='#F2C445' stroke-opacity='.22' stroke-width='1' stroke-dasharray='3 9'/>\";"
        '["soul","pinwei","shengyi","huaxiang","zhanghao","dongcha"].forEach(function(id){var card=cardEl(id);if(!card)return;'
        "var a=anchor(card,center);var dx=a.x-center.x,dy=a.y-center.y,len=Math.sqrt(dx*dx+dy*dy)||1;"
        "var tx=center.x+dx/len*172,ty=center.y+dy/len*152;"
        "html+=\"<line class='spoke' data-card='\"+id+\"' x1='\"+a.x+\"' y1='\"+a.y+\"' x2='\"+tx+\"' y2='\"+ty+\"' stroke='#F2C445' stroke-opacity='.20' stroke-width='1' stroke-dasharray='2 7'/>\";"
        "html+=\"<circle cx='\"+a.x+\"' cy='\"+a.y+\"' r='3.2' fill='#F2C445' fill-opacity='.75'/>\";});\n"
        'var labels=document.querySelectorAll(".vein-label");\n'
        "for(var i=0;i<labels.length;i++){var el=labels[i],ca=cardEl(el.getAttribute(\"data-a\")),cb=cardEl(el.getAttribute(\"data-b\"));if(!ca||!cb)continue;"
        "var pa=anchor(ca,center),pb=anchor(cb,center);var mx=(pa.x+pb.x)/2+(i%2?26:-26),my=(pa.y+pb.y)/2+(i<2?-34:40);"
        "var d=\"M\"+pa.x+\" \"+pa.y+\" Q\"+mx+\" \"+my+\" \"+pb.x+\" \"+pb.y;"
        "html+=\"<g class='rel' data-a='\"+el.getAttribute(\"data-a\")+\"' data-b='\"+el.getAttribute(\"data-b\")+\"'><path d='\"+d+\"' fill='none' stroke='#F2C445' stroke-opacity='.70' stroke-width='1.8' stroke-dasharray='5 7' class='vein-path'/></g>\";}\n"
        "veins.innerHTML=html;}\n"
        'document.querySelectorAll(".setting-card").forEach(function(card){var id=card.getAttribute("data-id");'
        'card.addEventListener("mouseenter",function(){chamber.querySelectorAll(".rel").forEach(function(g){var on=g.getAttribute("data-a")===id||g.getAttribute("data-b")===id;g.style.opacity=on?"1":".28";});'
        'chamber.querySelectorAll(".vein-label").forEach(function(el){var on=el.getAttribute("data-a")===id||el.getAttribute("data-b")===id;el.classList.toggle("hot",on);el.style.opacity=on?"1":".35";});'
        'chamber.querySelectorAll(".spoke").forEach(function(s){s.style.strokeOpacity=s.getAttribute("data-card")===id?".8":".08";});});'
        'card.addEventListener("mouseleave",function(){chamber.querySelectorAll(".rel").forEach(function(g){g.style.opacity="1";});'
        'chamber.querySelectorAll(".vein-label").forEach(function(el){el.classList.remove("hot");el.style.opacity="";});'
        'chamber.querySelectorAll(".spoke").forEach(function(s){s.style.strokeOpacity=".20";});});});\n'
        'window.addEventListener("resize",function(){setTimeout(drawVeins,60);});setTimeout(drawVeins,120);\n'
        'var hmWrap=document.getElementById("avatar-figure"),hmRotor=document.getElementById("hm-rotor");\n'
        "var stage=" + str(growth.stage) + ";\n"
        'function applyStage(next){stage=next;document.getElementById("stage-name").textContent={1:"初识",2:"熟悉",3:"默契"}[stage];'
        'document.getElementById("foot-stage").textContent={1:"初识",2:"熟悉",3:"默契"}[stage]+"档";'
        'document.querySelectorAll(".seg button").forEach(function(b){var on=Number(b.getAttribute("data-stage"))===stage;b.classList.toggle("on",on);b.setAttribute("aria-pressed",on?"true":"false");});'
        'if(hmWrap)hmWrap.dataset.stage=String(stage);}\n'
        'document.querySelectorAll(".seg button").forEach(function(b){b.addEventListener("click",function(){applyStage(Number(b.getAttribute("data-stage")));});});\n'
        'var dragging=false,startX=0,moved=0;\n'
        'function pulse(){hmRotor.classList.remove("pulse");void hmRotor.offsetWidth;hmRotor.classList.add("pulse");setTimeout(function(){hmRotor.classList.remove("pulse");},950);}\n'
        'hmRotor.addEventListener("pointerdown",function(e){dragging=true;moved=0;startX=e.clientX;hmRotor.classList.add("dragging");try{hmRotor.setPointerCapture(e.pointerId);}catch(err){}});\n'
        'hmRotor.addEventListener("pointermove",function(e){if(!dragging)return;var dx=e.clientX-startX;moved=Math.max(moved,Math.abs(dx));var tilt=Math.max(-20,Math.min(20,dx*0.22));hmWrap.style.setProperty("--hm-tilt",tilt+"deg");});\n'
        'function endDrag(){if(!dragging)return;dragging=false;hmRotor.classList.remove("dragging");hmWrap.style.setProperty("--hm-tilt","0deg");if(moved<6)pulse();}\n'
        'hmRotor.addEventListener("pointerup",endDrag);hmRotor.addEventListener("pointercancel",endDrag);\n'
        'hmRotor.addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){e.preventDefault();pulse();}});\n'
        "})();\n"
    )
    return _shell("本体 · MMB 工作台", body, BENTI_STYLE, script)


def _positioning_series(home: Path) -> list[PositioningVersion]:
    """定位报告交付物：取最新一份所属的那一组，版本新的在前。"""
    root = deliverable.folder(home)
    if not root.is_dir():
        return []
    found: list[PositioningVersion] = []
    try:
        manifests = sorted(root.glob("*/*/manifest.json"))
    except OSError:
        return []
    for manifest_path in manifests:
        spot = manifest_path.parent
        try:
            loaded: object = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(loaded, dict):
            continue
        data: dict[str, object] = {str(key): value for key, value in loaded.items()}
        skill = data.get("skill")
        kind = data.get("类型")
        title = data.get("标题")
        if not isinstance(skill, str) or not isinstance(kind, str) or not isinstance(title, str):
            continue
        if deliverable.check_manifest(data, spot.name, skill):
            continue
        if not (kind == "定位报告" or (skill == "mmb-caifang" and ("定位" in kind or "定位" in title))):
            continue
        version = data.get("版本")
        serial = data.get("编号")
        date = data.get("日期")
        entry_file = data.get("入口文件")
        if not isinstance(version, int) or not isinstance(serial, str) or not isinstance(date, str) or not isinstance(entry_file, str):
            continue
        summary = data.get("摘要")
        folder_name = f"{serial}-v{version}"
        href = f"/d/{brainview.encode_path(skill)}/{brainview.encode_path(folder_name)}/{brainview.encode_path(entry_file)}"
        found.append(
            PositioningVersion(
                skill=skill,
                serial=serial,
                version=version,
                title=title,
                date=date,
                summary=summary if isinstance(summary, str) else "",
                entry=entry_file,
                href=href,
            )
        )
    if not found:
        return []
    found.sort(key=lambda item: (item.date, item.version, item.serial, item.skill), reverse=True)
    latest = found[0]
    series = [item for item in found if item.skill == latest.skill and item.serial == latest.serial]
    series.sort(key=lambda item: item.version, reverse=True)
    return series


def render_dingwei(home: Path, version: str = "") -> str:
    """本体 → 定位：看最新一版定位报告并切换历史版本；没有时给正式提示与下一步说法。"""
    versions = _positioning_series(home)
    head = (
        '<header class="page-head">'
        "<div>"
        '<span class="eyebrow">本体 · 定位</span>'
        "<h1>我的定位</h1>"
        '<p class="lede">账号定位、推荐赛道与下一步验证，都在这里。</p>'
        "</div>"
        '<div class="actions"><a class="btn" href="/about">返回本体</a></div>'
        "</header>"
    )
    if not versions:
        body = (
            '<div class="page-wrap">'
            f"{head}"
            '<div class="empty-state">'
            "<h2>还没有定位报告</h2>"
            "<p>在对话里说「帮我梳理账号定位」，采访会先读你的本体和材料，一次只问一个缺口，聊完就会生成第一版定位报告。</p>"
            '<p><a class="btn primary" href="/about">先看本体 →</a></p>'
            "</div></div>"
        )
        return _shell("定位 · MMB 工作台", body, DINGWEI_STYLE)

    selected: PositioningVersion | None = None
    if version.strip():
        digits = version.strip()
        if digits.isdigit() and int(digits) >= 1:
            selected = next((item for item in versions if item.version == int(digits)), None)
        if selected is None:
            raise PositioningNotFound("没有这一版定位报告。")
    if selected is None:
        selected = versions[0]
    latest = versions[0]
    is_current = selected.version == latest.version

    tabs: list[str] = []
    for item in versions:
        current = item.version == selected.version
        css = "chip on" if current else "chip"
        current_attr = ' aria-current="true"' if current else ""
        tabs.append(
            f'<a class="{css}" href="/about/dingwei?v={item.version}"{current_attr}>'
            f"第 {item.version} 版</a>"
        )
    summary_html = f'<p class="report-summary">{_esc(selected.summary)}</p>' if selected.summary else ""
    current_tag = '<span class="tag gold">当前</span>' if is_current else '<span class="tag">历史版本</span>'
    body = (
        '<div class="page-wrap">'
        f"{head}"
        '<section class="card report-card">'
        f'<div class="report-title-row"><h2>{_esc(selected.title)}</h2>{current_tag}</div>'
        f'<p class="report-sub">第 {selected.version} 版 · {_esc(selected.date)}</p>'
        f"{summary_html}"
        f'<div class="version-bar" role="navigation" aria-label="定位报告的版本">{"".join(tabs)}</div>'
        "</section>"
        f'<iframe class="report-frame" src="{_esc(selected.href)}" title="定位报告 · {_esc(selected.title)}"></iframe>'
        "</div>"
    )
    return _shell(f"定位 · {selected.title}", body, DINGWEI_STYLE)
