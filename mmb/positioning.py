"""定位规划与定位报告：校验主稿、渲染「定位报告」交付物、回写会员本体与账号档案。

规矩沿用 mmb-caifang 的深度模式与 mmb-baogao 的渲染器：
- 报告主稿按十节写齐；赛道前景与推荐对标产品每一条都要标来源与日期，查不到就写「数据不足」。
- 交付物类型「定位报告」、skill「mmb-caifang」、同一份定位共用编号、版本递增，旧版不动。
- 结论回写我的生意（定位句、一句话定位、赛道、目标人群、内容支柱）与账号档案（定位）。
- 不改写会员自己写的其它内容：只替换对应的栏目行，时间线只追加。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import baogao, brain, deliverable
from .links import show

SKILL = "mmb-caifang"
KIND = "定位报告"
DEFAULT_SERIAL = "001"

REQUIRED_SECTIONS: tuple[str, ...] = (
    "优势分析",
    "推荐赛道",
    "赛道前景",
    "推荐对标产品",
    "需补充能力",
    "运营主理分析",
    "一句话定位",
    "定位句",
    "内容支柱",
    "90 天验证方案",
)

RESEARCH_SECTIONS: tuple[str, ...] = ("赛道前景", "推荐对标产品")

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
BULLET = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s+(.*)$")
DATE_IN_LINE = re.compile(r"20\d{2}-\d{2}-\d{2}")
SOURCE_IN_LINE = re.compile(r"来源\s*[:：]\s*\S+")


class PositioningError(Exception):
    """定位规划或定位报告出了问题。消息是给会员和 agent 看的中文。"""


@dataclass(frozen=True)
class PositioningDraft:
    """核验过的定位报告主稿里要回写的结论。"""

    one_line: str
    positioning: str
    audience: str
    track: str
    pillars: tuple[str, ...]


@dataclass(frozen=True)
class ReportVersion:
    """已生成的一版定位报告交付物。"""

    serial: str
    version: int
    title: str
    date: str
    summary: str
    folder: Path


@dataclass(frozen=True)
class PositioningSaved:
    """一次定位报告保存的结果。"""

    draft: PositioningDraft
    folder: Path
    serial: str
    version: int
    title: str
    logged: bool
    warning: str = ""


def _normalize(text: str) -> str:
    return " ".join(text.split())


def parse_sections(text: str) -> dict[str, list[str]]:
    """按二级标题把主稿切成小节；一级标题与别的内容不算小节。"""
    sections: dict[str, list[str]] = {}
    current = ""
    for raw in text.splitlines():
        found = HEADING.match(raw)
        if found:
            level = len(found.group(1))
            if level == 2:
                current = _normalize(found.group(2))
                sections.setdefault(current, [])
            elif level <= 2:
                current = ""
            continue
        if current:
            sections[current].append(raw)
    return sections


def _strip_bullet(line: str) -> str:
    text = line.strip()
    found = BULLET.match(text)
    value = found.group(1).strip() if found else text
    return value.replace("**", "").strip()


def _content_lines(lines: list[str]) -> list[str]:
    result: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.fullmatch(r"\|?[\s:|-]+\|?", stripped):
            continue
        result.append(stripped)
    return result


def _strip_label(text: str, labels: tuple[str, ...]) -> str:
    clean = _strip_bullet(text)
    for label in labels:
        for separator in ("：", ":"):
            prefix = f"{label}{separator}"
            if clean.startswith(prefix):
                return clean[len(prefix) :].strip()
    return clean


def _trim_end(text: str) -> str:
    return text.strip().rstrip("。．.!！;；")


def _first_text(section_lines: list[str], labels: tuple[str, ...], *, skip_labels: tuple[str, ...] = ()) -> str:
    for raw in _content_lines(section_lines):
        clean = _strip_bullet(raw)
        if any(clean.startswith(f"{label}：") or clean.startswith(f"{label}:") for label in skip_labels):
            continue
        value = _strip_label(raw, labels)
        if value:
            return value
    return ""


def _check_research(section: str, lines: list[str]) -> None:
    content = _content_lines(lines)
    if not content:
        raise PositioningError(f"「{section}」还是空的：写清调研结论，每条标来源与日期；查不到就写「数据不足」。")
    for raw in content:
        line = raw.strip()
        if "数据不足" in line:
            continue
        if "来源" not in line or not SOURCE_IN_LINE.search(line) or not DATE_IN_LINE.search(line):
            snippet = " ".join(line.split())[:60]
            raise PositioningError(
                f"「{section}」里的这一行没有标来源与日期，也没有写「数据不足」：{snippet}。"
                "每条调研结论写成「……。来源：……；日期：2026-12-15」，查不到就写「数据不足」。"
            )


def _extract_track(lines: list[str]) -> str:
    bullets = [_strip_bullet(raw) for raw in lines if BULLET.match(raw.strip())]
    if len(bullets) < 3:
        raise PositioningError(
            "「推荐赛道」至少写 3 条，并标出优先推荐。例如：\n"
            "  - 优先：AI 工具提效——理由……\n  - 备选：小店主记账——理由……\n  - 备选：咖啡入门教学——理由……"
        )
    priority = next((line for line in bullets if "优先" in line or "首选" in line), "")
    if not priority:
        raise PositioningError(
            "「推荐赛道」里要标出优先推荐：把最推荐的那条写成「- 优先：赛道名称——理由」，其它两条写「- 备选：……」。"
        )
    matched = re.match(r"^(?:优先推荐|优先|首选)[^：:]{0,6}[：:]\s*(.+)$", priority)
    rest = matched.group(1).strip() if matched else priority
    for separator in ("——", "--", "—", "：", ":"):
        if separator in rest:
            rest = rest.split(separator, 1)[0]
    track = rest.strip(" -*`「」")
    if not track:
        raise PositioningError("「推荐赛道」里优先推荐的那一条要写清赛道名称：「- 优先：赛道名称——理由」。")
    return track


def _extract_audience(lines: list[str], positioning: str) -> str:
    for raw in _content_lines(lines):
        clean = _strip_bullet(raw)
        if clean.startswith(("目标人群：", "目标人群:")):
            return _trim_end(clean.split("：", 1)[-1].split(":", 1)[-1].strip())
    matched = re.search(r"我帮(.+?)[，,在]", positioning)
    if matched:
        return _trim_end(matched.group(1))
    matched = re.search(r"帮(.+?)[，,在]", positioning)
    return _trim_end(matched.group(1)) if matched else ""


def validate_draft(text: str) -> PositioningDraft:
    """核验定位报告主稿：十节写齐、推荐赛道 3 条含优先、调研标来源与日期或数据不足。"""
    sections = parse_sections(text)
    missing = [name for name in REQUIRED_SECTIONS if name not in sections]
    if missing:
        raise PositioningError(
            f"定位报告主稿缺了这些小节：{'、'.join(missing)}。"
            f"十节要按约定写齐：{'、'.join(REQUIRED_SECTIONS)}。"
        )
    empty = [name for name in REQUIRED_SECTIONS if not _content_lines(sections[name])]
    if empty:
        raise PositioningError(f"定位报告主稿里这些小节还是空的：{'、'.join(empty)}。每一节都要写出内容。")
    for section in RESEARCH_SECTIONS:
        _check_research(section, sections[section])
    track = _extract_track(sections["推荐赛道"])
    one_line = _trim_end(_first_text(sections["一句话定位"], ("一句话定位",)))
    if not one_line:
        raise PositioningError("「一句话定位」里要写一句完整的定位，例如「- 一句话定位：帮小店主用 AI 三分钟理清进货账。」")
    positioning = _trim_end(_first_text(sections["定位句"], ("定位句",), skip_labels=("目标人群",)))
    if not positioning:
        raise PositioningError("「定位句」里要写完整的定位句，例如「- 定位句：我帮……，为什么是我：……。」")
    audience = _extract_audience(sections["定位句"], positioning)
    pillars = tuple(
        value
        for raw in sections["内容支柱"]
        if BULLET.match(raw.strip())
        for value in [_strip_bullet(raw)]
        if value
    )
    if len(pillars) < 3:
        raise PositioningError("「内容支柱」至少写 3 条，例如「- 晒过程：40%」「- 教知识：40%」「- 聊观点：20%」。")
    return PositioningDraft(
        one_line=one_line,
        positioning=positioning,
        audience=audience,
        track=track,
        pillars=pillars,
    )


def report_versions(home: Path) -> list[ReportVersion]:
    """从交付物清单里找出所有定位报告（同一份定位共用编号、版本递增）。"""
    root = deliverable.folder(home) / SKILL
    if not root.is_dir():
        return []
    found: list[ReportVersion] = []
    for manifest_path in sorted(root.glob("*/manifest.json")):
        try:
            loaded: object = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(loaded, dict):
            continue
        data: dict[str, object] = {str(key): value for key, value in loaded.items()}
        if data.get("skill") != SKILL or data.get("类型") != KIND:
            continue
        serial = data.get("编号")
        version = data.get("版本")
        title = data.get("标题")
        date = data.get("日期")
        entry = data.get("入口文件")
        summary = data.get("摘要")
        if not isinstance(serial, str) or not isinstance(version, int) or not isinstance(title, str):
            continue
        if not isinstance(date, str) or not isinstance(entry, str):
            continue
        if manifest_path.parent.name != f"{serial}-v{version}":
            continue
        if not (manifest_path.parent / entry).is_file():
            continue
        found.append(
            ReportVersion(
                serial=serial,
                version=version,
                title=title,
                date=date,
                summary=summary if isinstance(summary, str) else "",
                folder=manifest_path.parent,
            )
        )
    found.sort(key=lambda item: (item.version, item.date, item.serial))
    return found


def history_summary(home: Path) -> str:
    versions = report_versions(home)
    if not versions:
        return "还没有定位报告：这次保存会生成第 1 版。"
    latest = versions[-1]
    return f"已有定位报告：最新第 {latest.version} 版（{latest.date}）；再生成会递增为第 {latest.version + 1} 版，旧版保留。"


def save_positioning(home: Path, source: Path) -> PositioningSaved:
    """校验主稿，渲染成「定位报告」交付物，结论回写我的生意与账号档案，并记工作日志。"""
    try:
        text = source.read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise PositioningError(f"找不到定位报告主稿：{show(source)}。先把主稿写成一个 UTF-8 的 Markdown 文件。") from error
    except UnicodeDecodeError as error:
        raise PositioningError(f"定位报告主稿 {show(source)} 不是 UTF-8 编码，读不出来。把它另存为 UTF-8 再运行。") from error
    except OSError as error:
        raise PositioningError(f"定位报告主稿 {show(source)} 读不出来（{error.strerror or error}）。") from error
    draft = validate_draft(text)
    try:
        title, html = baogao.render(text, source.name)
    except baogao.ReportError as error:
        raise PositioningError(str(error)) from error
    versions = report_versions(home)
    serial = versions[-1].serial if versions else DEFAULT_SERIAL
    version = max((item.version for item in versions if item.serial == serial), default=0) + 1
    summary = f"推荐赛道：{draft.track}；{draft.one_line}"
    if len(summary) > 80:
        summary = summary[:79].rstrip() + "…"
    manifest: dict[str, object] = {
        "标题": title,
        "类型": KIND,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": ["brain/shengyi/main.md", "brain/zhanghao/main.md"],
        "来源": str(source),
        "摘要": summary,
    }
    try:
        folder = deliverable.write(home, SKILL, f"{serial}-v{version}", manifest, html)
    except deliverable.DeliverableError as error:
        raise PositioningError(str(error)) from error
    try:
        brain.make_skeleton(home)
        writes: list[tuple[str, str, str]] = [
            ("shengyi", "一句话定位", draft.one_line),
            ("shengyi", "定位句", draft.positioning),
            ("shengyi", "赛道", draft.track),
        ]
        if draft.audience:
            writes.append(("shengyi", "目标人群", draft.audience))
        writes += [
            ("shengyi", "内容支柱", "；".join(draft.pillars)),
            ("shengyi", "定位报告", f"deliverables/{SKILL}/{serial}-v{version}/index.html"),
            ("zhanghao", "定位", draft.positioning),
        ]
        for domain, field, value in writes:
            brain.correct(home, domain, field, value, note=f"定位报告第 {version} 版")
    except brain.BrainError as error:
        raise PositioningError(f"定位报告交付物已经生成，但回写我的生意/账号档案时出了问题：{error}") from error
    logged = True
    warning = ""
    try:
        brain.log(home, "采访", f"完成定位规划第 {version} 版：推荐赛道「{draft.track}」")
    except brain.BrainError as error:
        logged = False
        warning = str(error)
    return PositioningSaved(
        draft=draft,
        folder=folder,
        serial=serial,
        version=version,
        title=title,
        logged=logged,
        warning=warning,
    )


def saved_text(saved: PositioningSaved) -> str:
    lines = [
        f"定位报告第 {saved.version} 版已生成（编号 {saved.serial}，类型「{KIND}」）：",
        f"  入口：{show(saved.folder / 'index.html')}",
        f"  标题：{saved.title}",
        f"  推荐赛道：{saved.draft.track}",
        f"  定位句：{saved.draft.positioning}",
        "  结论已回写我的生意与账号档案（定位句、一句话定位、赛道、目标人群、内容支柱、定位）。",
    ]
    if saved.logged:
        lines.append("  工作日志：已记一条。")
    elif saved.warning:
        lines.append(f"  工作日志没记上（{saved.warning}），不影响报告与回写。")
    lines += [
        "",
        "跟会员说一句（用大白话）：定位报告做好了，工作台左边菜单「本体 → 定位」能看最新版；改一版再运行，就是下一版，旧版都留着。",
    ]
    return "\n".join(lines)
