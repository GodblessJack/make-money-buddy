"""问问的路由表：routes.md 怎么写、怎么读。

路由表放在问问自己的 skill 目录里（skills/rukou/mmb-wenwen/routes.md），是问问指路的依据，
也是「路由器不说谎」检查的对象（规格书 Testing Decisions）：

- 每个已发布（Promoted）的 skill 都要在表里，标「已发布」——包括问问自己；verify.py 会查。
- 还没做出来的 skill 也列出来，标「还没上线」：只能如实说，绝不能指，也不许有触发词。
- 每个已发布的 skill 带触发词与 ≥5 条自然语言意图样例（正例与反例都有）；
  tests/test_wenwen_routes.py 拿它们跑路由评测——正例命中自己、不命中别人，反例不命中自己。

写法照初始化的题目文件（questions.md）的样子：一块一个 skill，块里几行固定的字段，
其余文字（说明、备注）原样忽略。一块长这样：

    ## 中文名（/mmb-拼音）

    状态：已发布            （或：还没上线）
    管什么：一句话说清它做什么、什么时候用
    触发词：词一、词二、词三   （只有已发布的写；还没上线的不许写）

    - 正：一条该指过来的自然语言样例
    - 反：一条不该指过来的自然语言样例

只用 Python 标准库，读不懂时的提示全部是中文。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .manifest import SKILL_NAME

# 路由表在问问的 skill 目录里的文件名。
ROUTES_FILE = "routes.md"

# 一块的开头：## 中文名（/mmb-拼音）
HEADING = re.compile(r"^##\s+(.+?)（/([^）\s]+)）\s*$")

# 块里的字段行：状态：已发布 / 管什么：…… / 触发词：词一、词二
FIELD_LINE = re.compile(r"^(状态|管什么|触发词)\s*[：:]\s*(.*?)\s*$")

# 意图样例行：- 正：…… / - 反：……
SAMPLE_LINE = re.compile(r"^-\s*(正|反)\s*[：:]\s*(.+?)\s*$")

# 触发词之间的分隔：中文顿号、逗号，或英文逗号。
TRIGGER_SPLIT = re.compile(r"[、，,]")

STATUS_PUBLISHED = "已发布"
STATUS_OFFLINE = "还没上线"


class RouteError(Exception):
    """路由表读不懂。消息是给维护者看的中文，写明是哪一块、缺了什么。"""


@dataclass(frozen=True)
class Route:
    """路由表里的一块：一个 skill 管什么、什么状态、靠什么词认出来、钉住它的样例。"""

    title: str  # 中文名，例如「采访」
    name: str  # skill 名，例如 mmb-caifang
    published: bool  # 已发布（真的能指）还是还没上线（只能如实说）
    what: str  # 管什么
    triggers: tuple[str, ...] = ()
    positives: tuple[str, ...] = ()
    negatives: tuple[str, ...] = ()


def matches(route: Route, text: str) -> bool:
    """这句话沾不沾得上这个 skill 的触发词（子串匹配；评测与「不抢话」检查用它）。"""
    return any(trigger in text for trigger in route.triggers)


@dataclass
class _Draft:
    """解析中的一块：字段凑齐、 heading 换块时才算数。"""

    title: str
    name: str
    fields: dict[str, str] = field(default_factory=dict)
    positives: list[str] = field(default_factory=list)
    negatives: list[str] = field(default_factory=list)


def _finish(draft: _Draft, shown: str, order: int) -> Route:
    """把解析完的一块定下来：缺的、写错的都在这儿报出来。"""
    where = f"{shown} 里第 {order} 块（{draft.title}）"
    missing = [name for name in ("状态", "管什么") if not draft.fields.get(name)]
    if missing:
        raise RouteError(f"路由表 {where} 缺了：{'、'.join(missing)}。补上这一行。")
    status = draft.fields["状态"]
    if status not in (STATUS_PUBLISHED, STATUS_OFFLINE):
        raise RouteError(f"路由表 {where} 的状态看不懂：{status}。只写「{STATUS_PUBLISHED}」或「{STATUS_OFFLINE}」。")
    if SKILL_NAME.match(draft.name) is None:
        raise RouteError(f"路由表 {where} 的 skill 名看不懂：{draft.name}。要写成 mmb- 加拼音，例如 mmb-caifang。")
    triggers = tuple(word.strip() for word in TRIGGER_SPLIT.split(draft.fields.get("触发词", "")) if word.strip())
    published = status == STATUS_PUBLISHED
    if published and not triggers:
        raise RouteError(f"路由表 {where} 标了「已发布」却没有触发词。已发布的 skill 要有触发词与意图样例。")
    if not published and triggers:
        raise RouteError(f"路由表 {where} 标了「还没上线」却写了触发词。没做出来的 skill 绝不能指，把触发词删掉。")
    if published and not (draft.positives and draft.negatives):
        raise RouteError(f"路由表 {where} 标了「已发布」，正例与反例却凑不齐。至少各写一条（规格书要求 ≥5 条样例）。")
    return Route(
        title=draft.title,
        name=draft.name,
        published=published,
        what=draft.fields["管什么"],
        triggers=triggers,
        positives=tuple(draft.positives),
        negatives=tuple(draft.negatives),
    )


def parse_routes(path: Path) -> list[Route]:
    """读一份路由表。找不到、读不懂时抛 RouteError，说清是哪一块、缺了什么。"""
    shown = path.as_posix()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise RouteError(f"路由表 {shown} 读不出来（{error.strerror or error}）。") from error
    drafts: list[_Draft] = []
    for line in lines:
        heading = HEADING.match(line)
        if heading:
            drafts.append(_Draft(title=heading.group(1).strip(), name=heading.group(2).strip()))
            continue
        if not drafts:
            continue  # 第一块之前的文字是这份表自己的说明
        field_line = FIELD_LINE.match(line)
        if field_line:
            drafts[-1].fields[field_line.group(1)] = field_line.group(2)
            continue
        sample = SAMPLE_LINE.match(line)
        if sample:
            (drafts[-1].positives if sample.group(1) == "正" else drafts[-1].negatives).append(sample.group(2))
        # 其余行（说明、备注）原样忽略——照 questions.md 的样子，块里允许给维护者看的文字
    if not drafts:
        raise RouteError(
            f"路由表 {shown} 里一块都没有。一块一个二级标题（## 中文名（/mmb-拼音）），"
            "下面写「状态：」「管什么：」，已发布的再写「触发词：」与「- 正：」「- 反：」样例。"
        )
    routes = [_finish(draft, shown, order) for order, draft in enumerate(drafts, start=1)]
    seen: set[str] = set()
    for route in routes:
        if route.name in seen:
            raise RouteError(f"路由表 {shown} 里 {route.name} 出现了两次。一个 skill 只占一块。")
        seen.add(route.name)
    return routes
