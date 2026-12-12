"""提示词：口播/访谈/跟拍类 AI 视频 prompt 的三级检索、五段结构组装与音频驱动删台词。

模板内容与检索规则都在 skill 目录的 references/ 里（``index.json`` 是索引，模板全文按文件收着），
这个模块只做确定性的那几步：

- 三级检索：精选模板全文（离线可用）→ 分类索引（只作出处与线索，不联网抓取）→ 五段结构组装。
- 五段组装：① 人物锁定段 → ② 场景光线 → ③ 镜头语言 → ④ 动作节拍与台词 → ⑤ 约束尾。
- 音频驱动：用 pi-H3 / MiniMax H3 这类「台词交给音频链路」的模型时，删掉台词段——脚本删整行
  台词与说话人标签；嵌在动作描述里的句子由 agent 按 ``references/structure.md`` 的分工原则删。

只用 Python 标准库，提示全部是中文；不联网、不上传。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any

from .usage import Parser

# 这个 skill 的名字。
SKILL = "mmb-tishici"

# 机器索引与它指向的参考文件。
INDEX_FILE = "references/index.json"
TEMPLATE_FILES = (
    "references/template-talking-head.md",
    "references/template-interview.md",
    "references/template-walking-vlog.md",
)

# 五段结构的固定顺序（与 references/structure.md 一致）。
FIVE_SECTIONS: tuple[str, ...] = (
    "① 人物锁定段",
    "② 场景光线",
    "③ 镜头语言",
    "④ 动作节拍与台词",
    "⑤ 约束尾",
)

# 音频驱动模式下第四段的标题：台词不写进 prompt。
AUDIO_SECTION = "④ 动作节拍（台词交给音频链路，不写进 prompt）"

# 精选模板一次最多摆几条全文（内容多，默认挑最相关的三条；--all 全摆）。
MAX_FEATURED = 3

# 分类索引一次最多列几条。
MAX_CATALOG = 8

# 三类视频的中文名：索引与分类索引小节都照它们认。
TYPE_SPOKEN = "口播"
TYPE_INTERVIEW = "访谈"
TYPE_FOLLOW = "跟拍"
TYPES = (TYPE_SPOKEN, TYPE_INTERVIEW, TYPE_FOLLOW)

# 自检的体积与二进制预算：这个库是纯 Markdown，突然变大或出现大件就要停下问清。
MAX_BYTES = 2 * 1024 * 1024
BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ttf", ".otf", ".woff", ".woff2", ".mp4", ".mov", ".zip", ".gz", ".wasm")

# 一眼能认出的整行台词：整行就是一句引号里的话（允许句尾还有逗号/句号等标点）。
QUOTED_DIALOGUE = re.compile(r'^["“「『].*["”」』][，,。.；;：:！!？?]*$')

# 一眼能认出的说话人标签：Interviewer: "…" / She says: "…" / 台词：…
SPEAKER_DIALOGUE = re.compile(
    r"^(?:[-*]\s*)?"
    r"(?:Interviewer|Interviewee|Dialogue|Spoken lines?|She|He|They|"
    r"人物|采访者|受访者|主播|台词)"
    r"(?:\s+(?:says?|asks?|replies?|说|说道|问道|回答))?"
    r"\s*[:：].*$",
    re.IGNORECASE,
)


class TishiciError(Exception):
    """提示词库读不出来，或检索参数有问题。消息是给会员和 agent 看的中文。"""


@dataclass(frozen=True)
class Featured:
    """一条精选模板：全文在 ``文件`` 的 ``小节`` 里，检索靠 ``关键词``。"""

    number: str
    title: str
    file: str
    section: str
    video_type: str
    models: tuple[str, ...]
    keywords: tuple[str, ...]
    summary: str


@dataclass(frozen=True)
class CatalogEntry:
    """分类索引里的一条：只有出处与线索，全文不一定随包。"""

    category: str
    model: str
    entry: str
    source: str
    link: str


class Level(IntEnum):
    """三级检索的层级。"""

    FEATURED = 1  # 精选模板
    CATALOG = 2  # 分类索引
    ASSEMBLE = 3  # 五段结构组装


@dataclass(frozen=True)
class SearchResult:
    """一次三级检索的结果：命中的是哪一级、命中了什么、没有命中时组装出来的 prompt。"""

    query: str
    video_types: tuple[str, ...]
    level: Level
    audio_driven: bool
    featured: tuple[Featured, ...]
    catalog: tuple[CatalogEntry, ...]
    prompt: str


# ---- 读索引 ----


def _read_json(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise TishiciError(f"找不到提示词索引：{path}。这份 MMB 可能不完整，试试在它的目录里运行 git pull。") from error
    except UnicodeDecodeError as error:
        raise TishiciError(f"提示词索引不是 UTF-8 编码，读不出来：{path}。") from error
    except OSError as error:
        raise TishiciError(f"提示词索引读不出来（{path}）：{error.strerror or error}。") from error
    try:
        loaded: Any = json.loads(text)
    except ValueError as error:
        raise TishiciError(f"提示词索引不是合法的 JSON（{path}）：{error}。") from error
    if not isinstance(loaded, dict):
        raise TishiciError(f"提示词索引的内容应该是一个对象：{path}。")
    return {str(key): value for key, value in loaded.items()}


def load_index(skill_dir: Path) -> dict[str, Any]:
    """读 skill 目录里的 references/index.json。"""
    return _read_json(skill_dir / INDEX_FILE)


def _object(value: object, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TishiciError(f"{where}应该是一个对象。")
    return value


def _text(data: Mapping[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise TishiciError(f"{where}里缺了「{key}」：要写一段文字。")
    return value


def _text_list(data: Mapping[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise TishiciError(f"{where}里的「{key}」应该是一个由字符串组成的数组。")
    return tuple(value)


def featured_entries(index: Mapping[str, Any]) -> tuple[Featured, ...]:
    """索引里的全部精选模板，保持索引里的顺序（同分时按这个顺序挑）。"""
    raw = index.get("精选模板")
    if not isinstance(raw, list):
        raise TishiciError("提示词索引里缺了「精选模板」数组。")
    entries: list[Featured] = []
    for number, item in enumerate(raw, start=1):
        where = f"精选模板第 {number} 条"
        data = _object(item, where)
        entries.append(
            Featured(
                number=_text(data, "编号", where),
                title=_text(data, "标题", where),
                file=_text(data, "文件", where),
                section=_text(data, "小节", where),
                video_type=_text(data, "类型", where),
                models=_text_list(data, "模型", where),
                keywords=_text_list(data, "关键词", where),
                summary=_text(data, "摘要", where),
            )
        )
    return tuple(entries)


def known_types(index: Mapping[str, Any]) -> tuple[str, ...]:
    """索引里登记的视频类型。"""
    return _text_list(index, "视频类型", "提示词索引")


def type_aliases(index: Mapping[str, Any]) -> Mapping[str, tuple[str, ...]]:
    """视频类型 → 认出它的关键词。"""
    raw = _object(index.get("类型关键词"), "提示词索引")
    aliases: dict[str, tuple[str, ...]] = {}
    for video_type, words in raw.items():
        if not isinstance(video_type, str) or not isinstance(words, list) or not all(isinstance(word, str) for word in words):
            raise TishiciError("提示词索引里的「类型关键词」应该写成「类型: [关键词, …]」。")
        aliases[video_type] = tuple(words)
    return aliases


def infer_types(query: str, index: Mapping[str, Any]) -> tuple[str, ...]:
    """从会员的话里认出视频类型；一个都认不出时返回空（不限制类型）。"""
    said = query.lower()
    found = [video_type for video_type, words in type_aliases(index).items() if any(word.lower() in said for word in words)]
    return tuple(found)


def _model_hit(query: str, models: Sequence[str]) -> bool:
    """会员的话里有没有点名某个模型（Seedance / Veo / Kling / H3 / 即梦……）。"""
    said = query.lower()
    for model in models:
        name = model.lower()
        if name in said:
            return True
        for token in re.split(r"[\s/]+", name):
            token = token.strip("()（）·")
            if not token:
                continue
            if re.search(r"[一-鿿]", token) or len(token) >= 3 or re.search(r"\d", token):
                if token in said:
                    return True
    return False


def _catalog_type(heading: str) -> str:
    """分类索引的小节标题 → 视频类型；泛库与工具类算「通用」。"""
    if any(word in heading for word in ("更多检索", "第三方", "全文未抓取")):
        return "通用"
    if TYPE_SPOKEN in heading:
        return TYPE_SPOKEN
    if TYPE_INTERVIEW in heading:
        return TYPE_INTERVIEW
    if TYPE_FOLLOW in heading or "vlog" in heading.lower():
        return TYPE_FOLLOW
    return "通用"


def catalog_entries(skill_dir: Path, index: Mapping[str, Any]) -> tuple[CatalogEntry, ...]:
    """读分类索引里的表格行。只认四列的表（模型 / 条目 / 来源 / 链接），链接只作出处。"""
    section = _object(index.get("分类索引"), "提示词索引")
    path = skill_dir / _text(section, "文件", "提示词索引的「分类索引」")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise TishiciError(f"分类索引不是 UTF-8 编码，读不出来：{path}。") from error
    except OSError as error:
        raise TishiciError(f"分类索引读不出来（{path}）：{error.strerror or error}。") from error

    entries: list[CatalogEntry] = []
    category = "通用"
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            category = _catalog_type(line[3:].strip())
            continue
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 4:
            continue
        first = cells[0]
        if first in {"模型", "---"} or set(first) <= {"-", ":"} or not cells[3].startswith("http"):
            continue
        entries.append(CatalogEntry(category=category, model=first, entry=cells[1], source=cells[2], link=cells[3]))
    return tuple(entries)


def _search_terms(text: str) -> tuple[str, ...]:
    """把一句话拆成能模糊匹配的词：英文词，以及中文长词拆出的二字词。"""
    terms: list[str] = []
    for chunk in re.findall(r"[a-z0-9]{3,}|[一-鿿]{2,}", text.lower()):
        terms.append(chunk)
        if re.search(r"[一-鿿]", chunk) and len(chunk) > 2:
            terms.extend(chunk[index : index + 2] for index in range(len(chunk) - 1))
    return tuple(dict.fromkeys(terms))


def _catalog_matches(
    skill_dir: Path, index: Mapping[str, Any], query: str, scene_clues: str, video_types: Sequence[str]
) -> tuple[CatalogEntry, ...]:
    """在分类索引里找会员的话：类型对得上、条目里带着关键词（按命中词数排序）。"""
    said = query.lower()
    terms = _search_terms(scene_clues or query)
    scored: list[tuple[int, int, CatalogEntry]] = []
    for order, entry in enumerate(catalog_entries(skill_dir, index)):
        if video_types and entry.category != "通用" and entry.category not in video_types:
            continue
        haystack = f"{entry.model} {entry.entry} {entry.source}".lower()
        hits = sum(1 for term in terms if term in haystack)
        if video_types and not said:
            hits = 1  # 只给了类型：把这个类型下的索引条目摆出来
        if hits:
            scored.append((hits, order, entry))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return tuple(entry for _, _, entry in scored[:MAX_CATALOG])


# ---- 五段结构组装 ----


def _scene_defaults(defaults: Mapping[str, Any], scene: str) -> Mapping[str, Any]:
    """按会员说的场景挑一组镜头与光线默认值；没点名就用类型默认值。"""
    raw = defaults.get("场景")
    if not isinstance(raw, Mapping):
        return {}
    for key, value in raw.items():
        if isinstance(key, str) and key in scene:
            return _object(value, f"组装默认值里的场景「{key}」")
    return {}


def _type_defaults(defaults: Mapping[str, Any], video_type: str) -> Mapping[str, Any]:
    raw = defaults.get("类型")
    if not isinstance(raw, Mapping):
        raise TishiciError("提示词索引里缺了「组装默认值」的「类型」。")
    value = raw.get(video_type)
    if value is None:
        choices = "、".join(str(key) for key in raw)
        raise TishiciError(f"没有「{video_type}」这种视频类型；可以用的是：{choices}。")
    return _object(value, f"组装默认值里的「{video_type}」")


def assemble_prompt(
    video_type: str,
    *,
    skill_dir: Path,
    scene: str = "",
    character: str = "",
    setting: str = "",
    camera: str = "",
    tail: str = "",
    beats: Sequence[str] = (),
    lines: Sequence[str] = (),
    audio_driven: bool = False,
    duration: str = "",
    aspect: str = "",
) -> str:
    """拼出五段结构的 prompt。给了台词就逐句内嵌到动作节拍；音频驱动时台词不写进去。"""
    index = load_index(skill_dir)
    defaults = _object(index.get("组装默认值"), "提示词索引")
    typed = _type_defaults(defaults, video_type)
    scene_defaults = _scene_defaults(defaults, scene)

    person = character.strip() or _text(typed, "人物", f"组装默认值里的「{video_type}」")
    light = setting.strip() or str(scene_defaults.get("场景光线") or _text(typed, "场景光线", f"组装默认值里的「{video_type}」"))
    shot = camera.strip() or str(scene_defaults.get("镜头") or _text(typed, "镜头", f"组装默认值里的「{video_type}」"))
    tail_text = tail.strip() or _text(typed, "约束尾", f"组装默认值里的「{video_type}」")
    if duration.strip():
        tail_text = re.sub(r"\b\d+\s+seconds\b", f"{duration.strip()} seconds", tail_text)
    if aspect.strip():
        tail_text = tail_text.replace("9:16", aspect.strip())

    if beats:
        timeline = [beat.strip() for beat in beats if beat.strip()]
    else:
        timeline = list(_text_list(defaults, "节拍", "提示词索引的「组装默认值」"))
    if not timeline:
        timeline = ["0-2s: [动作：人物对镜头微笑]"]

    if audio_driven:
        fourth = AUDIO_SECTION
        body = list(timeline)
    else:
        fourth = FIVE_SECTIONS[3]
        body = []
        for number, beat in enumerate(timeline):
            if number < len(lines):
                body.append(f'{beat} "{lines[number].strip()}"')
            else:
                body.append(beat)
        for extra in lines[len(timeline) :]:
            body.append(f'[动作：续接上一个节拍] "{extra.strip()}"')

    return "\n\n".join(
        [
            f"{FIVE_SECTIONS[0]}\n{person}",
            f"{FIVE_SECTIONS[1]}\n{light}",
            f"{FIVE_SECTIONS[2]}\n{shot}",
            f"{fourth}\n" + "\n".join(body),
            f"{FIVE_SECTIONS[4]}\n{tail_text}",
        ]
    )


def remove_dialogue(text: str) -> str:
    """删掉一眼能认出的台词行：整行引号、说话人标签。

    嵌在动作描述里的台词（「她笑着说：……」）不在这里硬删——那是语义判断，由 agent 照
    references/structure.md 的分工原则处理。
    """
    kept: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and (QUOTED_DIALOGUE.match(stripped) or SPEAKER_DIALOGUE.match(stripped)):
            continue
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


# ---- 三级检索 ----


def _scene_clues(query: str, video_types: Sequence[str]) -> str:
    """去掉「提示词」「视频模板」这类只说类别的词，留下真正的场景线索。

    「访谈提示词」只剩空串——这时按类型摆模板；「纪录片访谈」留下「纪录片」——继续走分类索引。
    """
    text = query.lower()
    for word in ("提示词", "prompt", "视频", "模板", "帮我", "写一个", "写条", "生成", *video_types):
        text = text.replace(word.lower(), "")
    return text.strip()


def search(
    skill_dir: Path,
    query: str,
    *,
    video_type: str | None = None,
    audio_driven: bool = False,
    all_matches: bool = False,
) -> SearchResult:
    """按会员的话做三级检索：精选模板 → 分类索引 → 五段结构组装。"""
    index = load_index(skill_dir)
    types = known_types(index)
    if video_type is not None and video_type not in types:
        raise TishiciError(f"没有「{video_type}」这种视频类型；可以用的是：{'、'.join(types)}。")
    said = " ".join(query.split())
    lowered = said.lower()

    chosen: tuple[str, ...]
    if video_type is not None:
        chosen = (video_type,)
    else:
        chosen = infer_types(lowered, index)
    clues = _scene_clues(lowered, types)

    scored: list[tuple[int, int, Featured]] = []
    for order, entry in enumerate(featured_entries(index)):
        if chosen and entry.video_type not in chosen:
            continue
        keyword_hits = sum(1 for keyword in entry.keywords if keyword.lower() in lowered)
        model_hit = _model_hit(lowered, entry.models) if lowered else False
        qualifies = keyword_hits > 0 or model_hit or (not clues and bool(chosen))
        if not qualifies:
            continue
        score = keyword_hits * 3 + (2 if model_hit else 0) + (1 if video_type is not None else 0)
        scored.append((score, order, entry))
    scored.sort(key=lambda item: (-item[0], item[1]))
    limit = len(scored) if all_matches else MAX_FEATURED
    featured = tuple(entry for _, _, entry in scored[:limit])
    if featured:
        return SearchResult(
            query=said,
            video_types=chosen,
            level=Level.FEATURED,
            audio_driven=audio_driven,
            featured=featured,
            catalog=(),
            prompt="",
        )

    catalog = _catalog_matches(skill_dir, index, said, clues, chosen)
    if catalog:
        return SearchResult(
            query=said,
            video_types=chosen,
            level=Level.CATALOG,
            audio_driven=audio_driven,
            featured=(),
            catalog=catalog,
            prompt="",
        )

    assembled_type = video_type or (chosen[0] if len(chosen) == 1 else TYPE_SPOKEN)
    prompt = assemble_prompt(assembled_type, skill_dir=skill_dir, scene=said, audio_driven=audio_driven)
    return SearchResult(
        query=said,
        video_types=chosen,
        level=Level.ASSEMBLE,
        audio_driven=audio_driven,
        featured=(),
        catalog=(),
        prompt=prompt,
    )


def _template_text(skill_dir: Path, entry: Featured) -> str:
    path = skill_dir / entry.file
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise TishiciError(f"精选模板不是 UTF-8 编码，读不出来：{path}。") from error
    except OSError as error:
        raise TishiciError(f"精选模板读不出来（{path}）：{error.strerror or error}。") from error


def _section_text(text: str, section: str) -> str:
    """从模板文件里取出命中的那一节，不要把整份文件的其它模板重复摆三遍。"""
    lines = text.splitlines()
    start = next((number for number, line in enumerate(lines) if line.strip() == f"## {section}"), None)
    if start is None:
        return text
    end = len(lines)
    for number in range(start + 1, len(lines)):
        if lines[number].startswith("## ") or lines[number].strip() == "---":
            end = number
            break
    return "\n".join(lines[start:end]).strip()


def describe(skill_dir: Path, result: SearchResult) -> str:
    """把一次检索摆给 agent 看。"""
    audio_driven = result.audio_driven
    lines: list[str] = [f"MMB 提示词：检索「{result.query}」" if result.query else "MMB 提示词：按视频类型检索"]

    if result.level == Level.FEATURED:
        lines.append("")
        lines.append("第一级 · 精选模板（全文随包，离线可用）")
        lines.append(f"命中 {len(result.featured)} 条：")
        for entry in result.featured:
            lines.append("")
            lines.append(f"—— {entry.title}（{entry.video_type}；{'、'.join(entry.models)}）")
            lines.append(f"文件：{entry.file}（小节：{entry.section}）")
            lines.append(entry.summary)
            text = _section_text(_template_text(skill_dir, entry), entry.section)
            if audio_driven:
                lines.append("音频驱动版（已删整行台词与说话人标签；嵌在动作里的台词由 agent 按 references/structure.md 删）：")
                text = remove_dialogue(text)
            lines.append("")
            lines.append(text)
        if audio_driven:
            lines.append("")
            lines.append("配合音频驱动模型：台词交给音频链路，prompt 只留 ①②③⑤ 与 ④ 的动作部分。")
        return "\n".join(lines)

    if result.level == Level.CATALOG:
        lines.append("")
        lines.append("第一级 · 精选模板：没有命中。")
        lines.append("第二级 · 分类索引（references/catalog.md，只作出处与线索，不联网抓取）")
        lines.append(f"命中 {len(result.catalog)} 条：")
        for item in result.catalog:
            lines.append(f"- [{item.category}] {item.model}｜{item.entry}｜来源：{item.source}｜{item.link}")
        lines.append("")
        lines.append("索引里的链接只是出处；MMB 不联网抓取。精选已收的条目有全文随包，其余条目用条目说明 + 五段结构现场组装。")
        return "\n".join(lines)

    lines.append("")
    lines.append("第一级 · 精选模板：没有命中。")
    lines.append("第二级 · 分类索引：没有命中。")
    lines.append("第三级 · 五段结构组装（references/structure.md + references/by-model.md）")
    lines.append("")
    lines.append(result.prompt)
    lines.append("")
    lines.append("把占位符替换成会员的人物、场景与动作；模型特有的引用写法查 references/by-model.md。")
    if audio_driven:
        lines.append("已按音频驱动删掉台词段：台词由音频链路驱动，不写进 prompt。")
    return "\n".join(lines)


# ---- 自检：索引与随包内容对得上 ----


def check_index(skill_dir: Path) -> tuple[str, ...]:
    """检查索引与随包内容：每个索引项都找得到文件与章节，模板文件里的全文没有漏收。"""
    problems: list[str] = []
    try:
        index = load_index(skill_dir)
        entries = featured_entries(index)
    except TishiciError as error:
        return (str(error),)

    for path in (skill_dir / INDEX_FILE, skill_dir / "references" / "structure.md", skill_dir / "references" / "by-model.md", skill_dir / "references" / "failure-modes.md"):
        if not path.is_file():
            problems.append(f"缺少文件：{path.relative_to(skill_dir).as_posix()}")

    catalog_section = index.get("分类索引")
    if not isinstance(catalog_section, Mapping):
        problems.append("索引里缺了「分类索引」。")
    else:
        catalog_path = skill_dir / str(catalog_section.get("文件", ""))
        if not catalog_path.is_file():
            problems.append(f"分类索引指向的文件不在包里：{catalog_section.get('文件')}")
        else:
            catalog_text = catalog_path.read_text(encoding="utf-8")
            categories = catalog_section.get("分类")
            if isinstance(categories, list):
                for category in categories:
                    if isinstance(category, str) and f"## {category}" not in catalog_text:
                        problems.append(f"分类索引里缺少分类：{category}")
            expected = catalog_section.get("条目数")
            try:
                actual = len(catalog_entries(skill_dir, index))
            except TishiciError as error:
                problems.append(str(error))
            else:
                if isinstance(expected, int) and actual != expected:
                    problems.append(f"分类索引里应有 {expected} 条四列条目，实际读到 {actual} 条")

    indexed_sections = {entry.section for entry in entries}
    for name in TEMPLATE_FILES:
        path = skill_dir / name
        if not path.is_file():
            problems.append(f"缺少模板文件：{name}")
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.match(r"^## \d+\. ", line):
                section = line[3:]
                if section not in indexed_sections:
                    problems.append(f"模板文件 {name} 里的「{section}」没有进索引")

    for entry in entries:
        path = skill_dir / entry.file
        if not path.is_file():
            problems.append(f"精选模板 {entry.number} 指向的文件不在包里：{entry.file}")
            continue
        if f"## {entry.section}" not in path.read_text(encoding="utf-8"):
            problems.append(f"精选模板 {entry.number} 的章节在文件里找不到：{entry.section}")

    total = 0
    for path in skill_dir.rglob("*"):
        if path.is_symlink():
            problems.append(f"skill 目录里不该有符号链接：{path.relative_to(skill_dir).as_posix()}")
            continue
        if not path.is_file():
            continue
        total += path.stat().st_size
        if path.suffix.lower() in BINARY_SUFFIXES:
            problems.append(f"提示词库不该带这种二进制文件：{path.relative_to(skill_dir).as_posix()}")
    if total > MAX_BYTES:
        problems.append(f"提示词库超过体积预算（{_size_hint(skill_dir)}，上限 {MAX_BYTES // (1024 * 1024)} MB）")
    return tuple(problems)


def _size_hint(skill_dir: Path) -> str:
    total = sum(path.stat().st_size for path in skill_dir.rglob("*") if path.is_file())
    if total >= 1024 * 1024:
        return f"约 {total / (1024 * 1024):.1f} MB"
    return f"约 {total / 1024:.0f} KB"


# ---- 命令行 ----


USAGE = (
    "用法：python3 <本 skill 的目录>/scripts/tishici.py [会员说的话] [选项]\n"
    "按会员说的话和视频类型做三级检索：精选模板全文 → 分类索引 → 五段结构组装；全程离线。\n"
    "\n"
    "示例：\n"
    "  python3 …/scripts/tishici.py 带货口播\n"
    "  python3 …/scripts/tishici.py 街头访谈 --audio-driven\n"
    "  python3 …/scripts/tishici.py --type 口播\n"
    "  python3 …/scripts/tishici.py --assemble --type 口播 --scene 带货 --line \"大家好，今天给你们看一个东西\"\n"
    "  python3 …/scripts/tishici.py --check\n"
    "\n"
    "选项：\n"
    "  --type 口播/访谈/跟拍   指定视频类型；不写就从会员的话里认\n"
    "  --scene 场景            带货/数字人/播客/街头/走路：换一组镜头与光线默认值\n"
    "  --model 模型            给组装提示用；模型写法查 references/by-model.md\n"
    "  --audio-driven          音频驱动：删掉台词段，台词交给音频链路\n"
    "  --all                   精选模板不只摆最相关的三条，全摆出来\n"
    "  --assemble              跳过检索，直接用五段结构组装\n"
    "  --character 人物       组装用：人物锁定段\n"
    "  --setting 场景光线     组装用：场景与光线\n"
    "  --camera 镜头          组装用：镜头语言\n"
    "  --tail 约束尾          组装用：画幅/时长/手/字幕等约束\n"
    "  --beat 节拍            组装用：动作节拍，可重复写\n"
    "  --line 台词            组装用：台词，可重复写；与节拍按顺序配对\n"
    "  --duration 15          组装用：时长（秒）\n"
    "  --aspect 9:16          组装用：画幅\n"
    "  --check                自检：索引与随包内容对不对得上\n"
    "  -h, --help             看这份用法说明\n"
)


def build_parser() -> Parser:
    parser = Parser(prog="python3 tishici.py", usage_text=USAGE, entry="python3 …/scripts/tishici.py")
    parser.add_argument("words", nargs="*", metavar="会员说的话")
    parser.add_argument("--type", dest="video_type", metavar="类型")
    parser.add_argument("--scene", default="", metavar="场景")
    parser.add_argument("--model", default="", metavar="模型")
    parser.add_argument("--audio-driven", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--assemble", action="store_true")
    parser.add_argument("--character", default="", metavar="人物")
    parser.add_argument("--setting", default="", metavar="场景光线")
    parser.add_argument("--camera", default="", metavar="镜头")
    parser.add_argument("--tail", default="", metavar="约束尾")
    parser.add_argument("--beat", action="append", default=[], metavar="节拍")
    parser.add_argument("--line", action="append", default=[], metavar="台词")
    parser.add_argument("--duration", default="", metavar="秒")
    parser.add_argument("--aspect", default="", metavar="画幅")
    parser.add_argument("--check", action="store_true")
    return parser


def _intro(skill_dir: Path, index: Mapping[str, Any], entries: Sequence[Featured]) -> str:
    counts: dict[str, int] = {}
    for entry in entries:
        counts[entry.video_type] = counts.get(entry.video_type, 0) + 1
    by_type = "、".join(f"{name} {counts.get(name, 0)}" for name in known_types(index))
    return "\n".join(
        [
            "MMB 提示词：口播/访谈/跟拍的 AI 视频提示词库（离线全文 + 分类索引 + 五段结构）。",
            f"视频类型：{'、'.join(known_types(index))}",
            f"精选模板：{len(entries)} 条全文随包（{by_type}）；分类索引 {len(catalog_entries(skill_dir, index))} 条只作出处与线索。",
            f"体积：{_size_hint(skill_dir)}；全程离线，不联网抓取。",
            "",
            "给一句话或视频类型就能检索；用法见 -h。",
        ]
    )


def run(repo: Path, skill_dir: Path, args: list[str]) -> int:
    """启动脚本调进来的入口：解析参数，跑检索、组装或自检。"""
    parser = build_parser()
    try:
        options = parser.parse_args(args)
    except SystemExit as done:
        return int(done.code or 0)

    try:
        if options.check:
            problems = check_index(skill_dir)
            if problems:
                print("提示词库自检发现问题：")
                for problem in problems:
                    print(f"- {problem}")
                return 1
            index = load_index(skill_dir)
            entries = featured_entries(index)
            print(f"提示词库自检：{len(entries)} 条精选模板、{len(catalog_entries(skill_dir, index))} 条分类索引，索引完整。")
            return 0

        query = " ".join(options.words)
        if options.assemble:
            prompt = assemble_prompt(
                options.video_type or TYPE_SPOKEN,
                skill_dir=skill_dir,
                scene=options.scene or query,
                character=options.character,
                setting=options.setting,
                camera=options.camera,
                tail=options.tail,
                beats=options.beat,
                lines=options.line,
                audio_driven=options.audio_driven,
                duration=options.duration,
                aspect=options.aspect,
            )
            print("第三级 · 五段结构组装（references/structure.md + references/by-model.md）")
            print()
            print(prompt)
            print()
            if options.audio_driven:
                print("已按音频驱动删掉台词段：台词由音频链路驱动，不写进 prompt。")
            if options.model:
                print(f"模型写法：在 references/by-model.md 里找「{options.model}」一节。")
            return 0

        if not query and not options.video_type:
            index = load_index(skill_dir)
            print(_intro(skill_dir, index, featured_entries(index)))
            return 0

        result = search(
            skill_dir,
            query,
            video_type=options.video_type,
            audio_driven=options.audio_driven,
            all_matches=options.all,
        )
        print(describe(skill_dir, result))
        if options.model:
            print()
            print(f"模型写法：在 references/by-model.md 里找「{options.model}」一节。")
        return 0
    except TishiciError as error:
        print(f"MMB 提示词：{error}")
        return 1
    except Exception as error:  # noqa: BLE001 —— 会员不该看到 traceback；说清楚没做成、让他再试
        print(f"MMB 提示词：出了点问题，没能完成（系统说：{error}）。先重试一次；还不行就运行 /mmb-zhenduan 查一下。")
        return 1


def main() -> int:
    """直接运行 mmb/tishici.py 时用（维护者调试用）；会员走 skill 里的启动脚本。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    repo = Path(__file__).resolve().parents[1]
    return run(repo, repo / "skills" / "zhizuo" / SKILL, sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
