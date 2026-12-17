"""大脑里的知识节点与关系：让内容不只躺在文件夹里，还能被反复引用和顺藤摸瓜。

这一层只认两样东西：

- ``gainian/`` 里的知识节点：一个以后会反复用到的概念、判断、方法或项目主题；
- ``guanxi/`` 里的关系记录：某页内容通过“支持、修正、示范、采用、属于”连到哪一页，以及原文依据。

Markdown 始终是事实来源，MMB 自己从这里读取和查询知识关系。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import brain

NODE_DOMAIN = "gainian"
RELATION_DOMAIN = "guanxi"


@dataclass(frozen=True)
class RelationType:
    """一种可以说出口、也有明确方向的关系。"""

    label: str
    inverse: str
    weight: float


RELATION_TYPES: dict[str, RelationType] = {
    "支持": RelationType("支持", "supported_by", 0.95),
    "修正": RelationType("修正", "refined_by", 0.95),
    "示范": RelationType("示范", "exemplified_by", 0.85),
    "采用": RelationType("采用", "used_by", 0.82),
    "属于": RelationType("属于", "includes", 0.72),
    "来源于": RelationType("来源于", "produced", 0.80),
    "参考": RelationType("参考", "source_of", 0.68),
    "关联": RelationType("关联", "related_to", 0.60),
}


class KnowledgeError(Exception):
    """这样知识连不起来。消息直接说明哪里不对、该怎么改。"""


@dataclass(frozen=True)
class KnowledgeNode:
    """一张可被反复引用的知识卡。"""

    id: str
    title: str
    kind: str
    summary: str
    aliases: tuple[str, ...]
    created: str
    updated: str
    path: Path


@dataclass(frozen=True)
class Relation:
    """一条带原文依据的关系。"""

    serial: str
    source: str
    relation: str
    target: str
    evidence: tuple[str, ...]
    status: str
    created: str
    source_name: str
    path: Path

    @property
    def active(self) -> bool:
        return self.status == "有效"


@dataclass(frozen=True)
class Graph:
    """星图和所有查询共同读取的一张小图。"""

    nodes: tuple[KnowledgeNode, ...]
    relations: tuple[Relation, ...]


@dataclass(frozen=True)
class BackfillReport:
    """把已有页面按明确字段接起来的结果；重复运行不会重复建。"""

    created_nodes: int
    created_relations: int
    skipped: int


_BAD_SLUG = re.compile(r"[^\w\u4e00-\u9fff.-]+", re.UNICODE)
_EDGE = re.compile(r"^r(\d+)\.md$")


def _clean(value: object = "", limit: int = 240) -> str:
    return " ".join(str(value).split())[:limit].rstrip()


def _slug(title: str) -> str:
    # 英文统一成小写，节点文件名保持稳定。
    text = _clean(title, 64).casefold().strip(".-_")
    text = _BAD_SLUG.sub("-", text).strip("-")
    return text[:48] or "未命名"


def _id_slug(page_id: str) -> str:
    value = _clean(page_id, 260).replace("\\", "/").strip("/")
    if value.endswith(".md"):
        value = value[:-3]
    return value


def _page_path(home: Path, page_id: str) -> Path:
    value = _id_slug(page_id)
    if not value or ".." in value.split("/"):
        raise KnowledgeError("页面编号要写成大脑里的相对路径，例如 dongcha/004，不能跑到大脑目录外面。")
    return brain.folder(home) / (value + ".md")


def _page_summary(text: str, limit: int = 240) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#"):
            if lines:
                break
            continue
        lines.append(clean)
        if sum(len(item) for item in lines) >= limit:
            break
    return _clean(" ".join(lines), limit)


@contextmanager
def _home_lock(home: Path) -> Iterator[None]:
    """同一台电脑上多个 skill 同时写知识时排队，避免把同一条关系写成两份。"""
    folder = home / ".mmb"
    folder.mkdir(parents=True, exist_ok=True)
    handle = open(folder / ".knowledge.lock", "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            getattr(msvcrt, "locking")(handle.fileno(), getattr(msvcrt, "LK_LOCK"), 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                getattr(msvcrt, "locking")(handle.fileno(), getattr(msvcrt, "LK_UNLCK"), 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def _read_node(path: Path) -> KnowledgeNode | None:
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    fields_ok = brain.read_field(path, "页面") == "知识节点"
    if not fields_ok:
        return None
    stem = path.relative_to(path.parents[1]).with_suffix("").as_posix()
    return KnowledgeNode(
        id=stem,
        title=brain.read_field(path, "标题") or path.stem,
        kind=brain.read_field(path, "类型") or "概念",
        summary=_page_summary(text),
        aliases=tuple(brain.read_list(path, "别名")),
        created=brain.read_field(path, "创建") or "",
        updated=brain.read_field(path, "更新") or "",
        path=path,
    )


def list_nodes(home: Path) -> tuple[KnowledgeNode, ...]:
    folder = brain.folder(home) / NODE_DOMAIN
    if not folder.is_dir():
        return ()
    return tuple(node for path in sorted(folder.glob("*.md")) if (node := _read_node(path)) is not None)


def _ensure_node(
    home: Path,
    *,
    title: str,
    kind: str = "概念",
    summary: str = "",
    aliases: Sequence[str] = (),
) -> KnowledgeNode:
    """找一张同名的知识卡；没有就建一张。别名只用来认回同一张卡，不另造节点。"""
    clean_title = _clean(title, 120)
    clean_kind = _clean(kind, 24) or "概念"
    clean_summary = _clean(summary, 600)
    clean_aliases = tuple(dict.fromkeys(item for raw in aliases if (item := _clean(raw, 80))))
    if not clean_title:
        raise KnowledgeError("知识卡得有一个标题，写清它是什么判断、概念或方法。")
    wanted = {clean_title.casefold(), *(item.casefold() for item in clean_aliases)}
    existing = list_nodes(home)
    for node in existing:
        names = {node.title.casefold(), *(item.casefold() for item in node.aliases)}
        if wanted & names:
            return node
    stem = _slug(clean_title)
    taken = {Path(node.path).stem for node in existing}
    if stem in taken:
        number = 2
        while f"{stem}-{number}" in taken:
            number += 1
        stem = f"{stem}-{number}"
    day = brain.today()
    page_id = f"{NODE_DOMAIN}/{stem}"
    path = _page_path(home, page_id)
    fields: dict[str, str | Sequence[str]] = {
        "页面": "知识节点",
        "编号": page_id,
        "标题": clean_title,
        "类型": clean_kind,
        "别名": clean_aliases,
        "创建": day,
        "更新": day,
    }
    body = [
        f"# {clean_title}",
        "",
        clean_summary or "这张知识卡还没写说明；以后相关内容会挂在这里。",
        "",
        "相关内容和原文依据由「知识关系」记录，不在这张卡里重复抄一份。",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    brain.write(path, brain.frontmatter(fields) + "\n\n" + "\n".join(body) + "\n", sync=False)
    created = _read_node(path)
    if created is None:
        raise KnowledgeError(f"知识卡 {path.name} 没写成，稍后再试一次。")
    return created


def ensure_node(
    home: Path,
    *,
    title: str,
    kind: str = "概念",
    summary: str = "",
    aliases: Sequence[str] = (),
) -> KnowledgeNode:
    with _home_lock(home):
        return _ensure_node(home, title=title, kind=kind, summary=summary, aliases=aliases)


def _read_relation(path: Path) -> Relation | None:
    if brain.read_field(path, "页面") != "知识关系":
        return None
    serial = brain.read_field(path, "编号") or path.stem
    relation = brain.read_field(path, "关系") or ""
    if relation not in RELATION_TYPES:
        return None
    source = _id_slug(brain.read_field(path, "起点") or "")
    target = _id_slug(brain.read_field(path, "终点") or "")
    if not source or not target:
        return None
    evidence: list[str] = []
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = ""
    in_evidence = False
    for line in text.splitlines():
        if line.strip() == "## 依据":
            in_evidence = True
            continue
        if in_evidence and line.startswith("## "):
            break
        if in_evidence and line.startswith("- "):
            item = line[2:].strip()
            if item:
                evidence.append(item)
    if not evidence:
        evidence = brain.read_list(path, "依据")
    return Relation(
        serial=serial,
        source=source,
        relation=relation,
        target=target,
        evidence=tuple(evidence),
        status=brain.read_field(path, "状态") or "有效",
        created=brain.read_field(path, "创建") or "",
        source_name=brain.read_field(path, "来源") or "",
        path=path,
    )


def list_relations(home: Path, *, active_only: bool = False) -> tuple[Relation, ...]:
    folder = brain.folder(home) / RELATION_DOMAIN
    if not folder.is_dir():
        return ()
    found = [item for path in sorted(folder.glob("*.md")) if (item := _read_relation(path)) is not None]
    if active_only:
        found = [item for item in found if item.active]
    return tuple(found)


def _next_serial(home: Path) -> str:
    folder = brain.folder(home) / RELATION_DOMAIN
    numbers = [
        int(match.group(1))
        for path in (folder.glob("*.md") if folder.is_dir() else [])
        if (match := _EDGE.match(path.name))
    ]
    return f"r{max(numbers, default=0) + 1:03d}"


def _render_relation(
    *,
    serial: str,
    source: str,
    relation: str,
    target: str,
    evidence: Sequence[str],
    status: str,
    created: str,
    source_name: str,
) -> str:
    fields: dict[str, str | Sequence[str]] = {
        "页面": "知识关系",
        "编号": serial,
        "起点": source,
        "关系": relation,
        "终点": target,
        "状态": status,
        "创建": created,
    }
    if source_name:
        fields["来源"] = source_name
    body = [
        f"# {relation}",
        "",
        f"`{source}` {relation} `{target}`。",
        "",
        "## 依据",
        "",
        *[f"- {item}" for item in evidence],
    ]
    return brain.frontmatter(fields) + "\n\n" + "\n".join(body) + "\n"


def _connect(
    home: Path,
    *,
    source: str,
    relation: str,
    target: str,
    evidence: str,
    source_name: str = "",
    refresh: bool = True,
    replace_evidence: bool = False,
) -> Relation:
    """把两页真正连起来。同一条关系再加新证据就合并，不把星图撑成重复的线。"""
    clean_source = _id_slug(source)
    clean_target = _id_slug(target)
    clean_relation = relation.strip()
    clean_evidence = _clean(evidence, 1200)
    clean_source_name = _clean(source_name, 120)
    if clean_relation not in RELATION_TYPES:
        known = "、".join(RELATION_TYPES)
        raise KnowledgeError(f"不认识关系「{relation}」。现在能用的是：{known}。")
    if not clean_evidence:
        raise KnowledgeError("建立关系要写原文依据：是哪句话、哪个动作或哪份材料让这两页连起来？")
    if clean_source == clean_target:
        raise KnowledgeError("一张内容不能连到它自己。")
    for page_id in (clean_source, clean_target):
        if not _page_path(home, page_id).is_file():
            raise KnowledgeError(f"大脑里找不到要连接的页面：{page_id}。先把内容写进大脑，再连关系。")
    for existing in list_relations(home):
        if (
            existing.source == clean_source
            and existing.target == clean_target
            and existing.relation == clean_relation
            and existing.status == "有效"
        ):
            if clean_evidence in existing.evidence:
                return existing
            evidence_items = (clean_evidence,) if replace_evidence else (*existing.evidence, clean_evidence)
            text = _render_relation(
                serial=existing.serial,
                source=existing.source,
                relation=existing.relation,
                target=existing.target,
                evidence=evidence_items,
                status=existing.status,
                created=existing.created,
                source_name=clean_source_name or existing.source_name,
            )
            brain.write(existing.path, text, sync=False)
            updated = _read_relation(existing.path)
            if updated is None:
                raise KnowledgeError(f"关系 {existing.serial} 更新后读不回来。")
            return updated
    serial = _next_serial(home)
    day = brain.today()
    path = brain.folder(home) / RELATION_DOMAIN / f"{serial}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = _render_relation(
        serial=serial,
        source=clean_source,
        relation=clean_relation,
        target=clean_target,
        evidence=(clean_evidence,),
        status="有效",
        created=day,
        source_name=clean_source_name,
    )
    brain.write(path, text, sync=False)
    saved = _read_relation(path)
    if saved is None:
        raise KnowledgeError(f"关系 {serial} 没写成，稍后再试一次。")
    return saved


def connect(
    home: Path,
    *,
    source: str,
    relation: str,
    target: str,
    evidence: str,
    source_name: str = "",
    refresh: bool = True,
    replace_evidence: bool = False,
) -> Relation:
    with _home_lock(home):
        return _connect(
            home,
            source=source,
            relation=relation,
            target=target,
            evidence=evidence,
            source_name=source_name,
            refresh=refresh,
            replace_evidence=replace_evidence,
        )


def _withdraw(home: Path, serial: str, *, reason: str = "", refresh: bool = True) -> Relation:
    """撤销一条连错的关系；记录和原依据都留着，只是不再进入当前知识图。"""
    clean_serial = serial.strip().removesuffix(".md")
    path = brain.folder(home) / RELATION_DOMAIN / f"{clean_serial}.md"
    existing = _read_relation(path)
    if existing is None:
        raise KnowledgeError(f"找不到知识关系：{serial}。")
    text = _render_relation(
        serial=existing.serial,
        source=existing.source,
        relation=existing.relation,
        target=existing.target,
        evidence=existing.evidence,
        status="已撤销",
        created=existing.created,
        source_name=existing.source_name,
    )
    clean_reason = _clean(reason, 600)
    if clean_reason:
        text = text.rstrip() + f"\n\n## 撤销原因\n\n{clean_reason}\n"
    brain.write(path, text, sync=False)
    updated = _read_relation(path)
    if updated is None:
        raise KnowledgeError(f"关系 {clean_serial} 撤销后读不回来。")
    return updated


def withdraw(home: Path, serial: str, *, reason: str = "", refresh: bool = True) -> Relation:
    with _home_lock(home):
        return _withdraw(home, serial, reason=reason, refresh=refresh)


def redirect(home: Path, old_id: str, new_id: str, *, reason: str = "") -> int:
    """把旧页面的有效关系改挂到新页面；旧关系撤销但保留原依据。"""
    old = _id_slug(old_id)
    new = _id_slug(new_id)
    if not old or not new or old == new:
        return 0
    if not _page_path(home, new).is_file():
        raise KnowledgeError(f"新页面不存在，关系不能改挂：{new}")
    moved = 0
    with _home_lock(home):
        for relation in list_relations(home, active_only=True):
            if relation.source != old and relation.target != old:
                continue
            source = new if relation.source == old else relation.source
            target = new if relation.target == old else relation.target
            moved += 1
            if source != target and _page_path(home, source).is_file() and _page_path(home, target).is_file():
                for proof in relation.evidence or ("旧记录已改挂到新记录。",):
                    _connect(
                        home,
                        source=source,
                        relation=relation.relation,
                        target=target,
                        evidence=proof,
                        source_name="记录改挂",
                        refresh=False,
                    )
            _withdraw(
                home,
                relation.serial,
                reason=reason or f"记录已改挂到 {new}，原关系留作历史。",
                refresh=False,
            )
    return moved


def deduplicate(home: Path) -> int:
    """把并发写入留下的同一条关系并回最早那份；其他份撤销但保留历史。"""
    with _home_lock(home):
        groups: dict[tuple[str, str, str], list[Relation]] = {}
        for item in list_relations(home, active_only=True):
            groups.setdefault((item.source, item.target, item.relation), []).append(item)
        merged = 0
        for items in groups.values():
            if len(items) < 2:
                continue
            keeper, extras = items[0], items[1:]
            evidence = list(keeper.evidence)
            for extra in extras:
                for proof in extra.evidence:
                    if proof not in evidence:
                        evidence.append(proof)
            brain.write(
                keeper.path,
                _render_relation(
                    serial=keeper.serial,
                    source=keeper.source,
                    relation=keeper.relation,
                    target=keeper.target,
                    evidence=evidence,
                    status="有效",
                    created=keeper.created,
                    source_name=keeper.source_name,
                ),
                sync=False,
            )
            for extra in extras:
                _withdraw(
                    home,
                    extra.serial,
                    reason=f"与 {keeper.serial} 重复，证据已经合并。",
                    refresh=False,
                )
                merged += 1
        return merged


def prune_missing(home: Path) -> int:
    """撤销两端有页面已经被移走的旧关系；保留关系文件和原依据，只退出当前图谱。

    自动整理会删掉不再成立的临时资料页；指向它的关系也要退出当前图谱。
    """
    removed = 0
    withdraw_relation = globals().get("withdraw") or _withdraw
    for relation in list_relations(home, active_only=True):
        if not _page_path(home, relation.source).is_file() or not _page_path(home, relation.target).is_file():
            withdraw_relation(home, relation.serial, reason="关系的一端页面已经移走，自动退出当前图谱。", refresh=False)
            removed += 1
    return removed


def load_graph(home: Path) -> Graph:
    """把知识卡和关系读成一张只含真实连接的图。"""
    return Graph(nodes=list_nodes(home), relations=list_relations(home, active_only=True))


def related(
    graph: Graph,
    target: str,
    *,
    relation: str = "",
    depth: int = 1,
    direction: str = "both",
) -> tuple[tuple[Relation, int, int], ...]:
    """沿有效关系查找一个页面、节点或关系编号周围的连接。

    每一项是（关系，出发点往终点为 +1／反向为 -1，距起点的层数）。查询只读
    MMB 自己的关系记录，不依赖任何外部索引。
    """
    if direction not in {"both", "in", "out"}:
        raise KnowledgeError("方向只能是 both、in 或 out。")
    if not 1 <= depth <= 3:
        raise KnowledgeError("一次最多沿关系走三层。")
    if relation and relation not in RELATION_TYPES:
        known = "、".join(RELATION_TYPES)
        raise KnowledgeError(f"不认识关系「{relation}」。现在能用的是：{known}。")

    clean_target = _id_slug(target)
    exact = next((item for item in graph.relations if item.serial == clean_target), None)
    if exact is not None:
        return ((exact, 1, 1),)
    frontier = {clean_target}
    found: list[tuple[Relation, int, int]] = []
    seen: set[str] = set()
    for level in range(1, depth + 1):
        following: set[str] = set()
        for item in graph.relations:
            if item.serial in seen or (relation and item.relation != relation):
                continue
            outgoing = item.source in frontier
            incoming = item.target in frontier
            if outgoing and direction in {"both", "out"}:
                found.append((item, 1, level))
                following.add(item.target)
            if incoming and direction in {"both", "in"}:
                found.append((item, -1, level))
                following.add(item.source)
            if outgoing or incoming:
                seen.add(item.serial)
        frontier = following
        if not frontier:
            break
    return tuple(found)


def _page_id(home: Path, path: Path) -> str:
    return path.relative_to(brain.folder(home)).with_suffix("").as_posix()


def _reference_id(value: str, *, default_domain: str = "") -> str:
    text = value.strip().strip('"').strip("'").replace("\\", "/")
    for prefix in ("~/.mmb/brain/", ".mmb/brain/", "brain/"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if default_domain and "/" not in text:
        text = f"{default_domain}/{text}"
    return _id_slug(text)


def _split_refs(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(item.strip() for item in re.split(r"[；;\n]+", value) if item.strip())


def backfill(home: Path, *, notify: bool = True) -> BackfillReport:
    """按大脑里已经写明的字段补关系：归属项目、写回栏目、对标账号和内容来源。

    只使用系统本来就写下来的确定事实，不猜正文含义。含糊内容留给 agent 或会员确认后再 connect。
    """
    root = brain.folder(home)
    if not root.is_dir():
        return BackfillReport(0, 0, 0)
    before_nodes = {node.id for node in list_nodes(home)}
    before_edges = {
        (item.source, item.relation, item.target, evidence)
        for item in list_relations(home, active_only=True)
        for evidence in item.evidence
    }
    skipped = 0

    def node_for(title: str, *, kind: str) -> KnowledgeNode:
        return ensure_node(home, title=title, kind=kind)

    def relate(source: str, relation: str, target: str, evidence: str) -> None:
        nonlocal skipped
        if not _page_path(home, source).is_file() or not _page_path(home, target).is_file():
            skipped += 1
            return
        connect(
            home,
            source=source,
            relation=relation,
            target=target,
            evidence=evidence,
            source_name="已有记录回填",
            refresh=False,
            replace_evidence=False,
        )

    # 洞察 -> 它写回或归入的栏目。
    for path in sorted((root / "dongcha").glob("*.md")) if (root / "dongcha").is_dir() else []:
        # 新版整理洞察没有“写回栏目”，来源在结构化出现记录里；旧回填不能替它猜主题。
        if brain.read_field(path, "记录形式") == "整理洞察":
            continue
        source = _page_id(home, path)
        label = (brain.read_field(path, "写回") or "").strip()
        if not label:
            category = (brain.read_field(path, "类别") or "判断").strip()
            label = f"洞察 · {category}"
        node = node_for(label, kind="主题")
        if not (brain.read_field(path, "写回") or "").strip() and any(
            item.source == source and item.target != node.id
            for item in list_relations(home, active_only=True)
        ):
            continue
        quote = brain.read_field(path, "原话") or brain.read_field(path, "标题") or path.stem
        relate(source, "属于", node.id, f"洞察原话：{_clean(quote, 500)}")

    # 资料 -> 所属项目；真的存在项目页时直接挂项目，否则建一个项目主题节点。
    if (root / "ziliao").is_dir():
        for path in sorted((root / "ziliao").rglob("*.md")):
            project = (brain.read_field(path, "项目") or "").strip()
            if not project:
                continue
            direct = f"xiangmu/{_slug(project)}"
            target = direct if _page_path(home, direct).is_file() else node_for(project, kind="项目").id
            relate(_page_id(home, path), "属于", target, f"资料页标注所属项目：{project}")

    # 对标视频 -> 对标账号。
    if (root / "duibiao").is_dir():
        for path in sorted((root / "duibiao").glob("*.md")):
            account = brain.read_field(path, "对标账号")
            if not account:
                continue
            target = _reference_id(account, default_domain="duibiao")
            relate(_page_id(home, path), "属于", target, f"对标页标注对标账号：{account}")

    # 逐字稿 / 内容记录 -> 它从哪条选题或逐字稿来的。
    for domain, fields in (
        ("zhuizigao", ("关联选题",)),
        ("shipin", ("关联选题", "关联逐字稿")),
    ):
        spot = root / domain
        for path in sorted(spot.glob("*.md")) if spot.is_dir() else []:
            source = _page_id(home, path)
            for field in fields:
                for raw in _split_refs(brain.read_field(path, field)):
                    target = _reference_id(raw)
                    target = target if target.startswith(("xuanti/", "zhuizigao/")) else f"zhuizigao/{target}"
                    relate(source, "来源于", target, f"页面字段「{field}」指向：{raw}")

    # 选题 -> 明确写下的参考对标或报告。
    spot = root / "xuanti"
    for path in sorted(spot.glob("*.md")) if spot.is_dir() else []:
        source = _page_id(home, path)
        for field in ("参考对标", "关联报告"):
            for raw in _split_refs(brain.read_field(path, field)):
                candidates = [_reference_id(raw)]
                for prefix in ("duibiao/", "ziliao/"):
                    candidates.append(prefix + _slug(raw))
                target = next((item for item in candidates if _page_path(home, item).is_file()), candidates[0])
                relate(source, "参考", target, f"选题字段「{field}」写明参考：{raw}")

    after_nodes = {node.id for node in list_nodes(home)}
    after_edges = {
        (item.source, item.relation, item.target, evidence)
        for item in list_relations(home, active_only=True)
        for evidence in item.evidence
    }
    report = BackfillReport(
        created_nodes=len(after_nodes - before_nodes),
        created_relations=len(after_edges - before_edges),
        skipped=skipped,
    )
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="knowledge.py",
        description="MMB 知识关系：把结论建成节点，再把原话、材料、选题和成品用有依据的关系连起来。",
    )
    commands = parser.add_subparsers(dest="command")

    node = commands.add_parser("node", help="找一张知识卡；没有就建一张")
    node.add_argument("title")
    node.add_argument("--kind", default="概念", help="概念、判断、方法或项目")
    node.add_argument("--summary", default="")
    node.add_argument("--alias", action="append", default=[])

    link = commands.add_parser("link", help="给两页建立一条有原文依据的关系")
    link.add_argument("source", help="起点页面，如 dongcha/004")
    link.add_argument("relation", help="支持、修正、示范、采用、属于、来源于或参考")
    link.add_argument("target", help="终点页面或知识节点，如 gainian/主画面持续出现")
    link.add_argument("--evidence", required=True, help="原文、动作或材料里的依据")
    link.add_argument("--source-name", default="", help="来源，如对话纠偏、某个对标或资料")

    withdraw = commands.add_parser("withdraw", help="撤销一条连错的关系，历史和依据保留")
    withdraw.add_argument("serial", help="关系编号，如 r003")
    withdraw.add_argument("--reason", default="")

    commands.add_parser("backfill", help="按已有字段补项目、写回栏目、对标账号和来源关系")
    commands.add_parser("status", help="看现在有多少知识节点和关系")
    around = commands.add_parser("related", help="沿 MMB 自己的有效关系查依据、来源和成品")
    around.add_argument("target", help="页面、知识节点或关系编号")
    around.add_argument("--relation", default="", help="只看支持、修正、示范、采用、属于、来源于或参考")
    around.add_argument("--depth", type=int, default=1, help="最多走几层，默认 1，最多 3")
    around.add_argument("--direction", choices=("both", "in", "out"), default="both")
    return parser


def run(home: Path, argv: Sequence[str] | None = None) -> int:
    """供 skill 调用的命令行入口；说人话，退出码 0 表示已经处理好。"""
    args = _parser().parse_args(list(argv if argv is not None else []))
    try:
        if args.command == "node":
            node = ensure_node(home, title=args.title, kind=args.kind, summary=args.summary, aliases=args.alias)
            print(f"知识节点：{node.title}")
            print(f"  编号：{node.id}")
            return 0
        if args.command == "link":
            relation = connect(
                home,
                source=args.source,
                relation=args.relation,
                target=args.target,
                evidence=args.evidence,
                source_name=args.source_name,
            )
            print(f"已连上：{relation.source} —{relation.relation}→ {relation.target}")
            print(f"  关系编号：{relation.serial}")
            return 0
        if args.command == "withdraw":
            relation = withdraw(home, args.serial, reason=args.reason)
            print(f"已撤销：{relation.serial}（{relation.source} —{relation.relation}→ {relation.target}）")
            return 0
        if args.command == "backfill":
            report = backfill(home)
            print(
                f"已有内容已整理：新建 {report.created_nodes} 张知识卡、"
                f"{report.created_relations} 条关系；{report.skipped} 处目标还没进大脑，先跳过。"
            )
            return 0
        if args.command == "related":
            graph = load_graph(home)
            rows = related(
                graph,
                args.target,
                relation=args.relation,
                depth=args.depth,
                direction=args.direction,
            )
            if not rows:
                print("大脑里还没有沿这项查询找到有效关系。")
                return 0
            for item, way, level in rows:
                arrow = "→" if way > 0 else "←"
                print(f"{item.serial} · 第 {level} 层：{item.source} —{item.relation}{arrow} {item.target}")
                for evidence in item.evidence:
                    print(f"  依据：{evidence}")
            return 0
        graph = load_graph(home)
        linked = {item.source for item in graph.relations} | {item.target for item in graph.relations}
        nodes = [node for node in graph.nodes if node.kind != "主题"]
        print(f"知识节点：{len(graph.nodes)} 张；关系：{len(graph.relations)} 条。")
        print(f"图上已经连到的页面：{len(linked)} 个；单独的知识卡：{sum(1 for node in nodes if node.id not in linked)} 张。")
        return 0
    except KnowledgeError as error:
        print(f"问题：{error}")
        return 1
    except brain.BrainError as error:
        print(f"问题：读写大脑时出了问题（{error}）。看看家目录是不是有读写权限。")
        return 1


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    return run(Path.home(), sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
