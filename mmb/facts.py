"""整理后的“知道的事”：事实卡与原始资料分开保存，事实可以有多条出处。

原始长文档继续留在 ``~/.mmb/brain/ziliao/``，作为来源资料。可独立引用的事实
保存在 ``ziliao/facts/f###.md``；程序只维护结构、来源和关联，不判断事实真假
或价值。
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import brain, brain_engine, knowledge

DOMAIN = "ziliao"
FORM = "事实"
SOURCE_FORM = "知识来源"
FACTS_FOLDER = "facts"
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FACT_ID = re.compile(r"^f(\d+)\.md$")
_SOURCE_ID = re.compile(r"^s(\d+)\.md$")


class FactError(RuntimeError):
    """事实卡结构不完整，不能写入。"""


@dataclass(frozen=True)
class Evidence:
    """一条出处：它来自哪份资料、哪一处、原文怎么说。"""

    source_id: str = ""
    title: str = ""
    location: str = ""
    snippet: str = ""
    date: str = ""
    acquired_at: str = ""
    url: str = ""


@dataclass(frozen=True)
class Fact:
    id: str
    statement: str
    topics: tuple[str, ...]
    acquired_at: str
    sources: tuple[Evidence, ...]
    related: tuple[str, ...]
    path: Path
    origin_key: str = ""


@dataclass(frozen=True)
class SourceDocument:
    id: str
    title: str
    date: str
    origin: str
    path: Path


def _facts_folder(home: Path) -> Path:
    return brain.folder(home) / DOMAIN / FACTS_FOLDER


def _check_date(value: str, label: str) -> str:
    clean = str(value or "").strip()
    if clean and not _DATE.fullmatch(clean):
        raise FactError(f"{label}要写成 2026-12-17，不知道就留空。")
    return clean


def _clean(value: object, limit: int = 8000) -> str:
    return " ".join(str(value or "").split()).strip()[:limit]


def _normalise_topics(topics: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(item for raw in topics if (item := _clean(raw, 60))))


def _normalise_related(related: Sequence[str]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            item
            for raw in related
            if (item := _clean(raw, 260).replace("\\", "/").strip("/").removesuffix(".md"))
        )
    )


def _evidence(value: Evidence | Mapping[str, Any]) -> Evidence:
    if isinstance(value, Evidence):
        raw = asdict(value)
    elif isinstance(value, Mapping):
        raw = dict(value)
    else:
        raise FactError("每条出处都要写清来源、位置和原文片段。")
    date = _check_date(str(raw.get("date") or ""), "资料日期")
    acquired = _check_date(str(raw.get("acquired_at") or ""), "取得时间")
    return Evidence(
        source_id=_clean(raw.get("source_id"), 260).replace("\\", "/").strip("/").removesuffix(".md"),
        title=_clean(raw.get("title"), 300),
        location=_clean(raw.get("location"), 500),
        snippet=_clean(raw.get("snippet"), 8000),
        date=date,
        acquired_at=acquired,
        url=_clean(raw.get("url"), 1200),
    )


def _evidence_key(item: Evidence) -> tuple[str, str, str, str, str]:
    return item.source_id, item.title, item.location, item.snippet, item.date


def _deduplicate_sources(sources: Sequence[Evidence]) -> tuple[Evidence, ...]:
    seen: set[tuple[str, str, str, str, str]] = set()
    result: list[Evidence] = []
    for item in sources:
        key = _evidence_key(item)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return tuple(result)


def _render_evidence(item: Evidence) -> dict[str, Any]:
    return asdict(item)


def _read(path: Path) -> Fact | None:
    if brain.read_field(path, "记录形式") != FORM:
        return None
    try:
        raw_sources = json.loads(brain.read_field(path, "_来源记录") or "[]")
    except ValueError:
        return None
    sources = tuple(
        _evidence(row)
        for row in raw_sources
        if isinstance(row, Mapping)
    ) if isinstance(raw_sources, list) else ()
    return Fact(
        id=brain.read_field(path, "编号") or path.stem,
        statement=brain.read_field(path, "陈述") or brain.read_field(path, "标题") or "",
        topics=tuple(brain.read_list(path, "主题")),
        acquired_at=brain.read_field(path, "取得时间") or "",
        sources=sources,
        related=tuple(brain.read_list(path, "关联")),
        path=path,
        origin_key=brain.read_field(path, "来源键") or "",
    )


def list_facts(home: Path) -> list[Fact]:
    folder = _facts_folder(home)
    if not folder.is_dir():
        return []
    return [item for path in sorted(folder.glob("f*.md")) if (item := _read(path)) is not None]


def get_fact(home: Path, fact_id: str) -> Fact:
    wanted = str(fact_id).removesuffix(".md").split("/")[-1]
    for item in list_facts(home):
        if item.id == wanted:
            return item
    raise FactError(f"知道的事里找不到事实：{fact_id}")


def find_by_origin_key(home: Path, origin_key: str) -> Fact | None:
    for item in list_facts(home):
        if item.origin_key == origin_key:
            return item
    return None


def _next_id(home: Path, prefix: str = "f") -> str:
    folder = _facts_folder(home)
    pattern = _FACT_ID if prefix == "f" else _SOURCE_ID
    numbers = [
        int(match.group(1))
        for path in (folder.glob("*.md") if folder.is_dir() else [])
        if (match := pattern.match(path.name))
    ]
    return f"{prefix}{max(numbers, default=0) + 1:03d}"


def _render(fact: Fact) -> str:
    encoded = json.dumps([_render_evidence(item) for item in fact.sources], ensure_ascii=False)
    fields: dict[str, str | Sequence[str]] = {
        "页面": "知道的事",
        "记录形式": FORM,
        "编号": fact.id,
        "标题": fact.statement,
        "陈述": fact.statement,
        "主题": fact.topics,
        "取得时间": fact.acquired_at,
        "关联": fact.related,
        "来源": "整理事实",
        "更新": brain.today(),
        "_来源记录": encoded,
    }
    if fact.origin_key:
        fields["来源键"] = fact.origin_key
    body = [
        f"# {fact.statement}",
        "",
        "## 事实",
        "",
        fact.statement,
        "",
        "## 来源",
        "",
    ]
    if not fact.sources:
        body.extend(["- 来源未记录。", ""])
    for index, source in enumerate(fact.sources, start=1):
        body.extend(
            [
                f"### {index}. {source.title or '来源未记录'}",
                "",
                f"- 来源位置：{source.location or '未记录'}",
                f"- 资料日期：{source.date or '未记录'}",
                f"- 取得时间：{source.acquired_at or fact.acquired_at or '未记录'}",
                f"- 来源编号：{source.source_id or '未记录'}",
            ]
        )
        if source.url:
            body.append(f"- 来源链接：{source.url}")
        body.extend(["- 原文片段：", f"> {source.snippet or '未记录'}", ""])
    if fact.related:
        body.extend(["## 相关记录", "", *[f"- {item}" for item in fact.related]])
    return brain.frontmatter(fields) + "\n\n" + "\n".join(body).rstrip() + "\n"


def _save(home: Path, fact: Fact) -> Fact:
    statement = _clean(fact.statement)
    if not statement:
        raise FactError("事实得有一句能独立看懂的陈述。")
    acquired = _check_date(fact.acquired_at, "取得时间")
    path = _facts_folder(home) / f"{fact.id}.md"
    saved = Fact(
        id=fact.id,
        statement=statement,
        topics=_normalise_topics(fact.topics),
        acquired_at=acquired,
        sources=_deduplicate_sources(fact.sources),
        related=_normalise_related(fact.related),
        path=path,
        origin_key=fact.origin_key,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    brain.write(path, _render(saved), sync=True)
    return saved


def create_fact(
    home: Path,
    statement: str,
    *,
    topics: Sequence[str] = (),
    acquired_at: str = "",
    sources: Sequence[Evidence | Mapping[str, Any]] = (),
    related: Sequence[str] = (),
    origin_key: str = "",
) -> Fact:
    """新建一条事实；未知日期和来源留空，不替用户猜测。"""
    with brain_engine.locked(home):
        if origin_key and (existing := find_by_origin_key(home, origin_key)) is not None:
            return existing
        item = Fact(
            id=_next_id(home),
            statement=statement,
            topics=tuple(topics),
            acquired_at=acquired_at,
            sources=tuple(_evidence(row) for row in sources),
            related=tuple(related),
            path=_facts_folder(home),
            origin_key=origin_key,
        )
        return _save(home, item)


def add_sources(home: Path, fact_id: str, sources: Sequence[Evidence | Mapping[str, Any]]) -> Fact:
    """给同一事实补出处；相同来源记录重复加入不会增加一条。"""
    with brain_engine.locked(home):
        item = get_fact(home, fact_id)
        added = tuple(_evidence(row) for row in sources)
        return _save(
            home,
            Fact(
                item.id,
                item.statement,
                item.topics,
                item.acquired_at,
                (*item.sources, *added),
                item.related,
                item.path,
                item.origin_key,
            ),
        )


def revise_fact(
    home: Path,
    fact_id: str,
    *,
    statement: str | None = None,
    topics: Sequence[str] | None = None,
    acquired_at: str | None = None,
    related: Sequence[str] | None = None,
) -> Fact:
    """纠错或改挂相关记录；来源记录不会因改陈述被悄悄删除。"""
    with brain_engine.locked(home):
        item = get_fact(home, fact_id)
        return _save(
            home,
            Fact(
                item.id,
                item.statement if statement is None else statement,
                item.topics if topics is None else tuple(topics),
                item.acquired_at if acquired_at is None else acquired_at,
                item.sources,
                item.related if related is None else tuple(related),
                item.path,
                item.origin_key,
            ),
        )


def _source_folder(home: Path) -> Path:
    return brain.folder(home) / DOMAIN


def list_sources(home: Path) -> list[SourceDocument]:
    """列出仍作为原始资料的页面；已提取的事实不在这里冒充来源。"""
    root = _source_folder(home)
    if not root.is_dir():
        return []
    result: list[SourceDocument] = []
    for path in sorted(root.rglob("*.md")):
        if _facts_folder(home) in path.parents:
            continue
        relative = path.relative_to(root).with_suffix("").as_posix()
        result.append(
            SourceDocument(
                id=relative,
                title=brain.read_field(path, "标题") or brain.read_field(path, "title") or path.stem,
                date=brain.read_field(path, "资料日期") or brain.read_field(path, "日期") or brain.read_field(path, "取回日期") or "",
                origin=brain.read_field(path, "来源") or brain.read_field(path, "来源文件") or "",
                path=path,
            )
        )
    return result


def _next_source_id(home: Path) -> str:
    folder = _source_folder(home)
    numbers = [
        int(match.group(1))
        for path in (folder.glob("s*.md") if folder.is_dir() else [])
        if (match := _SOURCE_ID.match(path.name))
    ]
    return f"s{max(numbers, default=0) + 1:03d}"


def create_source(
    home: Path,
    title: str,
    body: str,
    *,
    origin: str = "",
    date: str = "",
    acquired_at: str = "",
    url: str = "",
) -> SourceDocument:
    """登记原始资料；全文原样保留，尚未拆出的事实时明确标为来源资料。"""
    clean_title = _clean(title, 300)
    if not clean_title:
        raise FactError("来源资料需要一个标题。")
    folder = _source_folder(home)
    clean_date = _check_date(date, "资料日期")
    clean_acquired = _check_date(acquired_at, "取得时间")
    fields: dict[str, str | Sequence[str]] = {
        "页面": "知道的事",
        "记录形式": SOURCE_FORM,
        "标题": clean_title,
        "资料日期": clean_date,
        "取得时间": clean_acquired,
        "来源": origin,
        "更新": brain.today(),
    }
    if url:
        fields["来源链接"] = url
    with brain_engine.locked(home):
        identifier = _next_source_id(home)
        fields = {"页面": "知道的事", "记录形式": SOURCE_FORM, "编号": identifier, **fields}
        path = folder / f"{identifier}.md"
        text = brain.frontmatter(fields) + "\n\n" + body.strip() + "\n"
        folder.mkdir(parents=True, exist_ok=True)
        brain.write(path, text, sync=True)
    return SourceDocument(identifier, clean_title, clean_date, origin, path)


def link(home: Path, fact_id: str, target_id: str, evidence: str, *, relation: str = "参考") -> dict[str, Any]:
    """把事实明确连到另一条真实记录；关系带依据，不替具体任务判断价值。"""
    fact = get_fact(home, fact_id)
    target = _clean(target_id, 260).replace("\\", "/").strip("/").removesuffix(".md")
    fact_record_id = f"{DOMAIN}/{FACTS_FOLDER}/{fact.id}"
    saved = knowledge.connect(
        home,
        source=fact_record_id,
        relation=relation,
        target=target,
        evidence=_clean(evidence, 1200),
        source_name="事实整理",
    )
    if target not in fact.related:
        revise_fact(home, fact.id, related=(*fact.related, target))
    return {
        "serial": saved.serial,
        "source": saved.source,
        "relation": saved.relation,
        "target": saved.target,
        "evidence": list(saved.evidence),
    }


def related_records(home: Path, fact: Fact) -> list[dict[str, Any]]:
    """把事实显式写下的关联和带依据的知识关系合在一起给页面读。"""
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for target in fact.related:
        key = ("", target)
        if key not in seen:
            seen.add(key)
            found.append({"target": target, "relation": "关联", "evidence": []})
    fact_record_id = f"{DOMAIN}/{FACTS_FOLDER}/{fact.id}"
    for row in brain_engine.related(home, fact_record_id, direction="both"):
        other = row["target"] if row["source"] == fact_record_id else row["source"]
        key = (row["relation"], other)
        if key in seen:
            continue
        seen.add(key)
        found.append({"target": other, "relation": row["relation"], "evidence": row["evidence"]})
    return found


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mmb.facts")
    parser.add_argument("--home", type=Path, default=Path.home())
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("statement")
    create.add_argument("--topic", action="append", default=[])
    create.add_argument("--acquired", default="")
    create.add_argument("--source-json", default="")
    add = commands.add_parser("add-source")
    add.add_argument("id")
    add.add_argument("--source-json", required=True)
    source = commands.add_parser("source")
    source.add_argument("title")
    source.add_argument("body")
    source.add_argument("--origin", default="")
    source.add_argument("--date", default="")
    source.add_argument("--acquired", default="")
    source.add_argument("--url", default="")
    link_cmd = commands.add_parser("link")
    link_cmd.add_argument("id")
    link_cmd.add_argument("target")
    link_cmd.add_argument("--evidence", required=True)
    link_cmd.add_argument("--relation", default="参考")
    commands.add_parser("list-sources")
    commands.add_parser("list")
    show = commands.add_parser("show")
    show.add_argument("id")
    args = parser.parse_args(list(argv) if argv is not None else None)
    home = args.home.expanduser()
    if args.command == "create":
        raw = json.loads(args.source_json) if args.source_json else []
        answer: Any = asdict(create_fact(home, args.statement, topics=args.topic, acquired_at=args.acquired, sources=raw))
    elif args.command == "add-source":
        raw = json.loads(args.source_json)
        answer = asdict(add_sources(home, args.id, raw if isinstance(raw, list) else [raw]))
    elif args.command == "source":
        answer = asdict(create_source(home, args.title, args.body, origin=args.origin, date=args.date, acquired_at=args.acquired, url=args.url))
    elif args.command == "link":
        answer = link(home, args.id, args.target, args.evidence, relation=args.relation)
    elif args.command == "list-sources":
        answer = [asdict(item) for item in list_sources(home)]
    elif args.command == "show":
        answer = asdict(get_fact(home, args.id))
    else:
        answer = [asdict(item) for item in list_facts(home)]
    print(json.dumps(answer, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
