"""MMB 本地大脑入口：准确读取、按需切片搜索、查询关联和维护检查。

正式记录始终是 ``~/.mmb/brain/`` 下的 Markdown。本模块不建立第二份索引，
每次调用都从当前页面生成临时结构；因此修改页面后立即可以读取和搜索。
"""

from __future__ import annotations

import contextlib
import argparse
import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import atomic, brain, knowledge

TYPE_BY_FOLDER = {
    "xiangmu": "项目",
    "gainian": "知识节点",
    "sucai": "素材库",
    "ziliao": "知道的事",
    "duibiao": "对标库",
    "dongcha": "我的洞察",
    "xuanti": "选题",
    "zhuizigao": "逐字稿",
    "shipin": "内容记录",
    "shengyi": "我的生意",
    "pinwei": "我的品味",
    "zhanghao": "账号档案",
}
ONTOLOGY_FILES = {
    "USER.md": "画像",
    "SOUL.md": "人设",
    "MEMORY.md": "长期记忆",
}
_WORD = re.compile(r"[a-zA-Z0-9_.-]+|[\u4e00-\u9fff]+")


@dataclass(frozen=True)
class Section:
    heading: str
    text: str


class ConflictError(RuntimeError):
    """读取后已有另一个任务修改了同一条记录。"""


def _record_id(root: Path, path: Path) -> str:
    return path.relative_to(root).with_suffix("").as_posix()


def _record_type(relative: str) -> str:
    first = relative.split("/", 1)[0]
    if "/" not in relative and relative in ONTOLOGY_FILES:
        return ONTOLOGY_FILES[relative]
    return TYPE_BY_FOLDER.get(first, "大脑记录")


def _record_form(path: Path) -> str:
    """页面自己的记录形式；事实卡与原始资料都在 ziliao，靠它可靠区分。"""
    return brain.read_field(path, "记录形式") or ""


def _json_rows(path: Path, field: str) -> list[dict[str, Any]]:
    try:
        value = json.loads(brain.read_field(path, field) or "[]")
    except ValueError:
        return []
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _metadata(path: Path, form: str) -> dict[str, Any]:
    """给 Agent 返回可直接使用的结构；页面正文仍是唯一的正式存储。"""
    if form == "事实":
        return {
            "陈述": brain.read_field(path, "陈述") or "",
            "主题": brain.read_list(path, "主题"),
            "取得时间": brain.read_field(path, "取得时间") or "",
            "来源": _json_rows(path, "_来源记录"),
            "关联": brain.read_list(path, "关联"),
        }
    if form == "整理洞察":
        return {
            "陈述": brain.read_field(path, "陈述") or "",
            "状态": brain.read_field(path, "状态") or "",
            "出现次数": brain.read_field(path, "出现次数") or "",
            "首次": brain.read_field(path, "首次") or "",
            "最近": brain.read_field(path, "最近") or "",
            "出现记录": _json_rows(path, "_出现记录"),
        }
    return {}


def _metadata_text(path: Path, form: str) -> str:
    """把统计、时间与来源数做成可搜索的临时切片，不写任何索引文件。"""
    if form == "事实":
        metadata = _metadata(path, form)
        return "\n".join(
            (
                f"事实陈述：{metadata.get('陈述', '')}",
                f"主题：{' '.join(metadata.get('主题') or [])}",
                f"取得时间：{metadata.get('取得时间', '')}",
                f"来源数：{len(metadata.get('来源') or [])}",
            )
        )
    if form == "整理洞察":
        metadata = _metadata(path, form)
        return "\n".join(
            (
                f"整理陈述：{metadata.get('陈述', '')}",
                f"状态：{metadata.get('状态', '')}",
                f"出现次数：{metadata.get('出现次数', '')}",
                f"首次：{metadata.get('首次', '')}",
                f"最近：{metadata.get('最近', '')}",
            )
        )
    if form == "知识来源":
        return "\n".join(
            (
                "来源资料",
                f"资料日期：{brain.read_field(path, '资料日期') or ''}",
                f"取得时间：{brain.read_field(path, '取得时间') or ''}",
                f"来源：{brain.read_field(path, '来源') or ''}",
            )
        )
    return ""


def _body(text: str) -> str:
    lines = text.splitlines()
    closing = brain.frontmatter_span(lines)
    return "\n".join(lines[closing + 1 :]) if closing is not None else text


def sections(text: str) -> tuple[Section, ...]:
    """把一页按 Markdown 标题切开；没有标题的引文也单独保留。"""
    found: list[tuple[str, list[str]]] = [("", [])]
    for line in _body(text).splitlines():
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            if title:
                found.append((title, []))
                continue
        found[-1][1].append(line)
    return tuple(
        Section(heading, "\n".join(lines).strip())
        for heading, lines in found
        if heading or "\n".join(lines).strip()
    )


def _terms(query: str) -> tuple[str, ...]:
    raw = [item.casefold() for item in _WORD.findall(query) if item.strip()]
    terms: list[str] = []
    for item in raw:
        if item not in terms:
            terms.append(item)
        if re.fullmatch(r"[\u4e00-\u9fff]+", item) and len(item) > 2:
            for size in (2,):
                for start in range(len(item) - size + 1):
                    part = item[start : start + size]
                    if part not in terms:
                        terms.append(part)
    return tuple(terms)


def _excerpt(text: str, terms: Sequence[str], limit: int) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    lower = clean.casefold()
    positions = [lower.find(term) for term in terms if term and lower.find(term) >= 0]
    if not positions:
        return clean[:limit].rstrip() + "…"
    at = max(0, min(positions) - limit // 3)
    piece = clean[at : at + limit].strip()
    return ("…" if at else "") + piece + ("…" if at + limit < len(clean) else "")


def records(home: Path, *, types: Sequence[str] = ()) -> list[dict[str, Any]]:
    """读取当前记录目录；这是临时目录，不写索引文件。"""
    root = brain.folder(home)
    if not root.is_dir():
        return []
    wanted = {str(item).casefold() for item in types if str(item).strip()}
    result: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root).as_posix()
        if relative.startswith("guanxi/") and path.parent.name == "guanxi":
            continue
        kind = _record_type(relative)
        if wanted and kind.casefold() not in wanted:
            continue
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        form = _record_form(path)
        result.append(
            {
                "id": _record_id(root, path),
                "type": kind,
                "form": form,
                "title": brain.read_field(path, "标题") or path.stem,
                "text": text,
                "path": path,
                "source": brain.read_field(path, "来源") or brain.read_field(path, "来源文件") or "",
                "date": brain.read_field(path, "更新") or brain.read_field(path, "日期") or brain.read_field(path, "创建") or "",
                "tags": brain.read_list(path, "标签"),
            }
        )
    return result


def read_record(home: Path, record_id: str) -> dict[str, Any] | None:
    """按编号准确读取一页，不允许绝对路径或跳出大脑目录。"""
    root = brain.folder(home).resolve()
    relative = record_id.strip().replace("\\", "/").strip("/")
    if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        return None
    if not relative.endswith(".md"):
        relative += ".md"
    path = (root / relative).resolve()
    if root not in path.parents or path.suffix != ".md" or not path.is_file():
        return None
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    relative = path.relative_to(root).as_posix()
    form = _record_form(path)
    return {
        "id": relative[:-3],
        "type": _record_type(relative),
        "form": form,
        "title": brain.read_field(path, "标题") or path.stem,
        "text": text,
        "source": brain.read_field(path, "来源") or brain.read_field(path, "来源文件") or "",
        "date": brain.read_field(path, "更新") or brain.read_field(path, "日期") or brain.read_field(path, "创建") or "",
        "tags": brain.read_list(path, "标签"),
        "metadata": _metadata(path, form),
        "version": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
    }


def write_record(
    home: Path,
    record_id: str,
    text: str,
    *,
    expected_version: str | None = None,
) -> dict[str, Any]:
    """经过统一写入锁保存一条正式记录；已有记录必须带读取时拿到的版本。"""
    root = brain.folder(home).resolve()
    relative = record_id.strip().replace("\\", "/").strip("/")
    if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError("记录编号必须是大脑目录内的相对编号。")
    if not relative.endswith(".md"):
        relative += ".md"
    path = (root / relative).resolve()
    if root not in path.parents:
        raise ValueError("记录编号不能离开大脑目录。")
    with locked(home):
        old = path.read_text(encoding="utf-8-sig", errors="replace") if path.is_file() else None
        current = hashlib.sha256(old.encode("utf-8")).hexdigest()[:16] if old is not None else None
        if old is not None and expected_version is None:
            raise ConflictError("已有记录必须带上读取时的版本才能更新。")
        if expected_version is not None and expected_version != current:
            raise ConflictError("这条记录在读取后已经被另一个任务修改，请重新读取后再保存。")
        if old is None and expected_version is not None:
            raise ConflictError("要更新的记录已经不存在，请重新读取。")
        atomic.write(path, text.encode("utf-8"))
        version = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        marker = pending(home)
        marker.parent.mkdir(parents=True, exist_ok=True)
        atomic.write(marker, f"{record_id}\n".encode("utf-8"))
    return {"id": relative[:-3], "version": version}


def snapshot(home: Path, *, label: str = "brain") -> Path:
    """把正式 Markdown 记录和关系做成可恢复快照；附件仍留在原处。"""
    home = home.expanduser()
    root = brain.folder(home)
    if not root.is_dir():
        raise FileNotFoundError("大脑目录还不存在。")
    safe = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "-", label).strip("-") or "brain"
    folder = home / ".mmb" / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = folder / f"{safe}-{stamp}.tar.gz"
    suffix = 2
    while target.exists():
        target = folder / f"{safe}-{stamp}-{suffix}.tar.gz"
        suffix += 1
    files = sorted(root.rglob("*.md"))
    manifest = {
        "created": time.time(),
        "files": [{"path": item.relative_to(root).as_posix(), "sha256": hashlib.sha256(item.read_bytes()).hexdigest()} for item in files],
    }
    handle, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=folder)
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        with tarfile.open(temporary, "w:gz") as archive:
            for item in files:
                archive.add(item, arcname=f"brain/{item.relative_to(root).as_posix()}", recursive=False)
            payload = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
            info = tarfile.TarInfo("manifest.json")
            info.size = len(payload)
            import io

            archive.addfile(info, io.BytesIO(payload))
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def restore_snapshot(home: Path, archive: Path) -> dict[str, Any]:
    """验证快照哈希后恢复 Markdown；恢复前先保存当前状态作为回滚点。"""
    home = home.expanduser()
    archive = archive.expanduser().resolve()
    if not archive.is_file():
        raise FileNotFoundError("快照文件不存在。")
    root = brain.folder(home)
    with tarfile.open(archive, "r:gz") as bundle:
        try:
            manifest_member = bundle.getmember("manifest.json")
            manifest_stream = bundle.extractfile(manifest_member)
            if manifest_stream is None:
                raise AttributeError("快照清单不是普通文件。")
            manifest = json.loads(manifest_stream.read().decode("utf-8"))
        except (KeyError, tarfile.TarError, ValueError, AttributeError) as error:
            raise ValueError("快照缺少可读取的清单。") from error
        entries = manifest.get("files") if isinstance(manifest, dict) else None
        if not isinstance(entries, list):
            raise ValueError("快照清单无效。")
        staged: dict[str, bytes] = {}
        for item in entries:
            relative = str(item.get("路径") or item.get("path") or "") if isinstance(item, dict) else ""
            if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts or not relative.endswith(".md"):
                raise ValueError("快照包含不安全的文件路径。")
            try:
                member = bundle.getmember(f"brain/{relative}")
                stream = bundle.extractfile(member)
                if stream is None:
                    raise AttributeError("快照记录不是普通文件。")
                data = stream.read()
            except (KeyError, AttributeError, tarfile.TarError) as error:
                raise ValueError(f"快照缺少记录：{relative}") from error
            if hashlib.sha256(data).hexdigest() != item.get("sha256"):
                raise ValueError(f"快照文件校验失败：{relative}")
            staged[relative] = data
    with locked(home):
        rollback = snapshot(home, label="恢复前") if root.is_dir() else None
        for relative, data in staged.items():
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic.write(target, data)
        # 新内容全部落盘后才清理快照外的旧文件；中途失败不会先丢掉旧记录。
        for old in list(root.rglob("*.md")):
            relative = old.relative_to(root).as_posix()
            if relative not in staged:
                old.unlink()
        marker = pending(home)
        marker.parent.mkdir(parents=True, exist_ok=True)
        atomic.write(marker, b"restore\n")
    checked = maintain(home)
    return {"ok": checked["ok"], "restored": len(staged), "rollback": str(rollback) if rollback else "", "issues": checked["issues"]}


def search(
    home: Path,
    query: str,
    *,
    types: Sequence[str] = (),
    where: Mapping[str, str] | None = None,
    limit: int = 10,
    snippet_chars: int = 240,
) -> list[dict[str, Any]]:
    """从当前页面生成临时切片并返回最相关的记录小节。"""
    _settle_pending(home)
    terms = _terms(query)
    if not terms:
        return []
    hits: list[tuple[float, dict[str, Any]]] = []
    for record in records(home, types=types):
        if where and any(
            str(brain.read_field(record["path"], key) or "") != str(value)
            for key, value in where.items()
        ):
            continue
        title = record["title"].casefold()
        tags = " ".join(record["tags"]).casefold()
        record_id = record["id"].casefold()
        search_sections = list(sections(record["text"]))
        meta_text = _metadata_text(record["path"], record["form"])
        if meta_text:
            search_sections.append(Section("记录信息", meta_text))
        for section in search_sections:
            heading = section.heading.casefold()
            body = section.text.casefold()
            matched = 0
            score = 0.0
            for term in terms:
                found = False
                if term in record_id:
                    score += 12
                    found = True
                if term in title:
                    score += 9
                    found = True
                if term in tags:
                    score += 7
                    found = True
                if term in heading:
                    score += 5
                    found = True
                count = body.count(term)
                if count:
                    score += min(count, 5)
                    found = True
                matched += int(found)
            if not matched:
                continue
            # 多词命中和标题命中先于单次正文命中；分数只影响查找顺序，不判断内容价值。
            score += (matched / len(terms)) * 6
            hits.append(
                (
                    score,
                    {
                        "id": record["id"],
                        "type": record["type"],
                        "form": record["form"],
                        "title": record["title"],
                        "section": section.heading or "正文",
                        "excerpt": _excerpt(section.text, terms, snippet_chars),
                        "source": record["source"],
                        "date": record["date"],
                        "score": round(score, 3),
                    },
                )
            )
    hits.sort(key=lambda item: (-item[0], item[1]["id"], item[1]["section"]))
    return [item for _, item in hits[: max(1, min(int(limit), 50))]]


def related(
    home: Path,
    target: str,
    *,
    relation: str = "",
    depth: int = 1,
    direction: str = "both",
) -> list[dict[str, Any]]:
    _settle_pending(home)
    graph = knowledge.load_graph(home)
    rows = knowledge.related(graph, target, relation=relation, depth=depth, direction=direction)
    return [
        {
            "serial": item.serial,
            "source": item.source,
            "relation": item.relation,
            "target": item.target,
            "direction": "out" if way > 0 else "in",
            "depth": level,
            "evidence": list(item.evidence),
        }
        for item, way, level in rows
    ]


def context(
    home: Path,
    *,
    exact: Sequence[str] = (),
    queries: Sequence[str] = (),
    types: Sequence[str] = (),
    limit: int = 8,
) -> dict[str, Any]:
    """一个 Skill 一次取得准确记录与相关候选；只读取，不把候选当作事实。"""
    loaded: list[dict[str, Any]] = []
    missing: list[str] = []
    for record_id in exact:
        item = read_record(home, record_id)
        if item is None:
            missing.append(record_id)
        else:
            loaded.append({"id": item["id"], "type": item["type"], "title": item["title"], "text": item["text"], "source": item["source"], "version": item["version"]})
    found: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for query in queries:
        for hit in search(home, query, types=types, limit=limit):
            key = (hit["id"], hit["section"])
            if key not in seen:
                seen.add(key)
                found.append({**hit, "query": query})
    return {"records": loaded, "missing": missing, "search": found[: max(1, min(int(limit), 50))]}


def validate(home: Path) -> dict[str, Any]:
    root = brain.folder(home)
    graph = knowledge.load_graph(home)
    issues: list[str] = []
    for item in graph.relations:
        if not (root / f"{item.source}.md").is_file() or not (root / f"{item.target}.md").is_file():
            issues.append(f"{item.serial} 指向不存在的页面")
        if not item.evidence or any(not str(text).strip() for text in item.evidence):
            issues.append(f"{item.serial} 没有原文依据")
    seen: set[tuple[str, str, str]] = set()
    for item in graph.relations:
        key = (item.source, item.relation, item.target)
        if key in seen:
            issues.append(f"{item.serial} 与已有关系重复")
        seen.add(key)
    return {"ok": not issues, "pages": len(list(root.rglob("*.md"))) if root.is_dir() else 0, "nodes": len(graph.nodes), "relations": len(graph.relations), "issues": issues}


def pending(home: Path) -> Path:
    return home.expanduser() / ".mmb" / "brain-maintenance.pending"


def _settle_pending(home: Path) -> None:
    """有写入标记时在当前调用内补维护；失败保留标记，下一次继续。"""
    if pending(home).is_file():
        try:
            maintain(home)
        except Exception:
            return


@contextlib.contextmanager
def locked(home: Path) -> Iterator[None]:
    """同一台电脑上的跨进程写入锁，保证读改写不会交错。"""
    path = home.expanduser() / ".mmb" / "brain.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import msvcrt

        stream = path.open("a+b")
        try:
            stream.seek(0)
            getattr(msvcrt, "locking")(stream.fileno(), getattr(msvcrt, "LK_LOCK"), 1)
            yield
        finally:
            stream.seek(0)
            try:
                getattr(msvcrt, "locking")(stream.fileno(), getattr(msvcrt, "LK_UNLCK"), 1)
            finally:
                stream.close()
        return
    import fcntl

    stream = path.open("a+b")
    try:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        stream.close()


def maintain(home: Path) -> dict[str, Any]:
    """只运行确定性维护，不解释内容、不判断关系含义。"""
    home = home.expanduser()
    marker = pending(home)
    with locked(home):
        try:
            removed = knowledge.prune_missing(home)
            report = knowledge.backfill(home, notify=False)
            checked = validate(home)
            if not checked["ok"]:
                return {"ok": False, "removed": removed, "created_relations": report.created_relations, **checked}
            marker.unlink(missing_ok=True)
            return {
                "ok": True,
                "removed": removed,
                "created_nodes": report.created_nodes,
                "created_relations": report.created_relations,
                **checked,
            }
        except Exception as error:
            marker.parent.mkdir(parents=True, exist_ok=True)
            atomic.write(marker, json.dumps({"time": time.time(), "error": type(error).__name__}).encode("utf-8"))
            raise


def main(argv: Sequence[str] | None = None) -> int:
    """Agent 使用的统一命令行入口；输出 JSON，不把内部路径当作内容答案。"""
    parser = argparse.ArgumentParser(prog="python3 -m mmb.brain_engine")
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--type", action="append", default=[])
    find.add_argument("--limit", type=int, default=10)
    find.add_argument("--snippet-chars", type=int, default=240)
    gather = commands.add_parser("context")
    gather.add_argument("--read", action="append", default=[])
    gather.add_argument("--query", action="append", default=[])
    gather.add_argument("--type", action="append", default=[])
    gather.add_argument("--limit", type=int, default=8)
    get = commands.add_parser("read")
    get.add_argument("record_id")
    around = commands.add_parser("related")
    around.add_argument("target")
    around.add_argument("--relation", default="")
    around.add_argument("--depth", type=int, default=1)
    around.add_argument("--direction", choices=("both", "in", "out"), default="both")
    commands.add_parser("validate")
    commands.add_parser("maintain")
    commands.add_parser("snapshot")
    restore = commands.add_parser("restore")
    restore.add_argument("archive")
    args = parser.parse_args(list(argv) if argv is not None else None)
    home = Path.home()
    if args.command == "search":
        answer: Any = search(home, args.query, types=args.type, limit=args.limit, snippet_chars=args.snippet_chars)
    elif args.command == "context":
        answer = context(home, exact=args.read, queries=args.query, types=args.type, limit=args.limit)
    elif args.command == "read":
        answer = read_record(home, args.record_id)
        if answer is None:
            parser.exit(2, "大脑里没有这条记录。\n")
    elif args.command == "related":
        answer = related(home, args.target, relation=args.relation, depth=args.depth, direction=args.direction)
    elif args.command == "snapshot":
        answer = {"snapshot": str(snapshot(home))}
    elif args.command == "restore":
        answer = restore_snapshot(home, Path(args.archive))
    elif args.command == "maintain":
        answer = maintain(home)
    else:
        answer = validate(home)
    print(json.dumps(answer, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
