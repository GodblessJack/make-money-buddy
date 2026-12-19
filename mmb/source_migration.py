"""把现有资料登记为“知识来源”，并按 Agent 决定分批抽取事实。

登记只给原资料补结构化字段，正文一个字节不改。每批写入前都有大脑快照，
事实用稳定来源键去重，中断后可以继续，不会复制事实或丢掉未提取的资料。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import atomic, brain, brain_engine, facts


class SourceMigrationError(RuntimeError):
    """资料迁移无法安全继续。"""


def _root(home: Path) -> Path:
    return home.expanduser() / ".mmb" / "migrations" / "sources"


def _manifest_path(home: Path) -> Path:
    return _root(home) / "manifest.json"


def _manifest(home: Path) -> dict[str, Any]:
    try:
        raw = json.loads(_manifest_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    raw.setdefault("version", 1)
    raw.setdefault("sources", {})
    raw.setdefault("facts", {})
    raw.setdefault("runs", [])
    raw.setdefault("active", None)
    return raw


def _write_manifest(home: Path, manifest: Mapping[str, Any]) -> None:
    atomic.write(_manifest_path(home), (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _source_pages(home: Path) -> list[tuple[str, Path]]:
    root = brain.folder(home) / facts.DOMAIN
    if not root.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for path in sorted(root.rglob("*.md")):
        if facts.FACTS_FOLDER in path.relative_to(root).parts:
            continue
        relative = path.relative_to(root).with_suffix("").as_posix()
        found.append((f"{facts.DOMAIN}/{relative}", path))
    return found


def _marked_text(text: str, source_id: str) -> str:
    lines = text.splitlines()
    fields = {
        "记录形式": facts.SOURCE_FORM,
        "编号": source_id,
        "更新": brain.today(),
    }
    if brain.frontmatter_span(lines) is None:
        prefix = brain.frontmatter({"页面": "知道的事", **fields})
        return prefix + "\n\n" + text
    has_page = any(
        line.partition(":")[0].strip() == "页面"
        for line in lines[1 : brain.frontmatter_span(lines) or 0]
    )
    updated = text
    if not has_page:
        updated = brain.set_field(updated, "页面", "知道的事")
    for key, value in fields.items():
        updated = brain.set_field(updated, key, value)
    return updated


def _source_row(source_id: str, path: Path, before: bytes, after: bytes) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "path": source_id.removeprefix(f"{facts.DOMAIN}/") + ".md",
        "title": brain.read_field(path, "标题") or brain.read_field(path, "title") or path.stem,
        "date": brain.read_field(path, "资料日期") or brain.read_field(path, "日期") or "",
        "origin": brain.read_field(path, "来源") or brain.read_field(path, "来源文件") or "",
        "before": hashlib.sha256(before).hexdigest(),
        "after": hashlib.sha256(after).hexdigest(),
    }


def _start_run(home: Path, manifest: dict[str, Any], kind: str, label: str) -> dict[str, Any]:
    active = manifest.get("active")
    if isinstance(active, dict) and active.get("kind") == kind:
        run_id = str(active.get("run_id") or "")
        for run in manifest["runs"]:
            if isinstance(run, dict) and run.get("id") == run_id:
                return run
    snapshot = brain_engine.snapshot(home, label=label)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    base = run_id
    suffix = 2
    existing = {str(row.get("id") or "") for row in manifest["runs"] if isinstance(row, dict)}
    while run_id in existing:
        run_id = f"{base}-{suffix}"
        suffix += 1
    run = {"id": run_id, "kind": kind, "time": time.time(), "snapshot": str(snapshot), "items": [], "created": []}
    manifest["runs"].append(run)
    manifest["active"] = {"kind": kind, "run_id": run_id}
    _write_manifest(home, manifest)
    return run


def _finish_run(home: Path, manifest: dict[str, Any]) -> None:
    manifest["active"] = None
    _write_manifest(home, manifest)


def register_sources(home: Path) -> dict[str, Any]:
    """把现有资料全部登记为知识来源；正文不改，重复执行不增加记录。"""
    home = home.expanduser()
    manifest = _manifest(home)
    pages = _source_pages(home)
    missing = [(source_id, path) for source_id, path in pages if source_id not in manifest["sources"]]
    already_formed = [
        (source_id, path)
        for source_id, path in missing
        if brain.read_field(path, "记录形式") == facts.SOURCE_FORM
    ]
    if not missing:
        checked = brain_engine.maintain(home)
        return {
            "ok": checked["ok"],
            "changed": False,
            "registered": len(manifest["sources"]),
            "remaining": 0,
            "issues": checked["issues"],
        }
    run = _start_run(home, manifest, "register", "登记资料来源前")
    changed = 0
    for source_id, path in missing:
        before = path.read_bytes()
        text = before.decode("utf-8-sig", errors="replace")
        updated = text if (source_id, path) in already_formed else _marked_text(text, source_id)
        after = updated.encode("utf-8")
        if updated != text:
            brain.write(path, updated, sync=True)
            changed += 1
        manifest["sources"][source_id] = _source_row(source_id, path, before, after)
        if source_id not in run["items"]:
            run["items"].append(source_id)
        _write_manifest(home, manifest)
    _finish_run(home, manifest)
    checked = brain_engine.maintain(home)
    return {
        "ok": checked["ok"],
        "changed": changed > 0 or bool(missing),
        "run": run["id"],
        "snapshot": run["snapshot"],
        "registered": len(manifest["sources"]),
        "remaining": max(0, len(pages) - len(manifest["sources"])),
        "issues": checked["issues"],
    }


def _fact_rows(decisions: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = decisions.get("facts")
    if not isinstance(raw, list):
        raise SourceMigrationError("事实决定文件里要有 facts 列表。")
    rows: list[dict[str, Any]] = []
    keys: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            raise SourceMigrationError(f"第 {index} 条事实不是对象。")
        key = str(item.get("key") or f"fact-{index}").strip()
        if not key or key in keys:
            raise SourceMigrationError("每条事实都需要唯一 key。")
        keys.add(key)
        statement = " ".join(str(item.get("statement") or "").split())
        if not statement:
            raise SourceMigrationError(f"事实 {key} 缺少陈述。")
        sources = item.get("sources")
        if sources is None:
            sources = []
        if not isinstance(sources, list):
            raise SourceMigrationError(f"事实 {key} 的 sources 要是列表。")
        rows.append(
            {
                "key": key,
                "statement": statement,
                "topics": item.get("topics") or [],
                "acquired_at": str(item.get("acquired_at") or ""),
                "sources": sources,
                "related": item.get("related") or [],
            }
        )
    return rows


def apply_facts(home: Path, decisions: Mapping[str, Any]) -> dict[str, Any]:
    """按稳定 key 分批写入带出处的事实；已存在 key 直接跳过。"""
    home = home.expanduser()
    manifest = _manifest(home)
    rows = _fact_rows(decisions)
    for row in rows:
        for source in row["sources"]:
            if not isinstance(source, Mapping):
                raise SourceMigrationError(f"事实 {row['key']} 的来源不是对象。")
            source_id = str(source.get("source_id") or "").replace("\\", "/").strip("/").removesuffix(".md")
            if source_id and source_id not in manifest["sources"]:
                candidate = home.expanduser() / ".mmb" / "brain" / f"{source_id}.md"
                if not candidate.is_file():
                    raise SourceMigrationError(f"事实 {row['key']} 引用了未登记来源：{source_id}。先执行资料登记。")
    pending = [row for row in rows if row["key"] not in manifest["facts"]]
    if not pending:
        checked = brain_engine.maintain(home)
        return {"ok": checked["ok"], "changed": False, "created": [], "skipped": len(rows), "issues": checked["issues"]}
    run = _start_run(home, manifest, "facts", "抽取资料事实前")
    created: list[str] = []
    for row in pending:
        fact = facts.create_fact(
            home,
            row["statement"],
            topics=row["topics"],
            acquired_at=row["acquired_at"],
            sources=row["sources"],
            related=row["related"],
            origin_key=f"source-migration:{row['key']}",
        )
        manifest["facts"][row["key"]] = fact.id
        if fact.id not in run["created"]:
            run["created"].append(fact.id)
        _write_manifest(home, manifest)
        created.append(fact.id)
    _finish_run(home, manifest)
    checked = brain_engine.maintain(home)
    return {
        "ok": checked["ok"],
        "changed": True,
        "run": run["id"],
        "snapshot": run["snapshot"],
        "created": created,
        "skipped": len(rows) - len(pending),
        "issues": checked["issues"],
    }


def status(home: Path) -> dict[str, Any]:
    home = home.expanduser()
    manifest = _manifest(home)
    pages = _source_pages(home)
    citations: set[str] = set()
    for fact in facts.list_facts(home):
        citations.update(source.source_id.removesuffix(".md") for source in fact.sources if source.source_id)
    unextracted = [source_id for source_id, _ in pages if source_id not in citations]
    return {
        "sources": len(pages),
        "registered": len(manifest["sources"]),
        "facts": len(facts.list_facts(home)),
        "extracted_sources": len(pages) - len(unextracted),
        "unextracted": unextracted,
    }


def undo_last_run(home: Path) -> dict[str, Any]:
    """撤销最近一次登记或事实抽取，恢复迁移前的完整大脑。"""
    home = home.expanduser()
    manifest = _manifest(home)
    runs = manifest.get("runs") if isinstance(manifest.get("runs"), list) else []
    if not runs or not isinstance(runs[-1], dict):
        raise SourceMigrationError("没有可以撤销的资料迁移。")
    run = runs[-1]
    snapshot = Path(str(run.get("snapshot") or ""))
    if not snapshot.is_file():
        raise SourceMigrationError("这次迁移的快照不在了，不能自动撤销。")
    restored = brain_engine.restore_snapshot(home, snapshot)
    if run.get("kind") == "register":
        for source_id in run.get("items") or []:
            manifest["sources"].pop(source_id, None)
    else:
        for key in list(manifest["facts"]):
            if manifest["facts"][key] in (run.get("created") or []):
                manifest["facts"].pop(key, None)
    manifest["runs"].pop()
    manifest["active"] = None
    _write_manifest(home, manifest)
    return {"ok": bool(restored.get("ok")), "run": run.get("id", ""), "issues": restored.get("issues", [])}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mmb.source_migration")
    parser.add_argument("--home", type=Path, default=Path.home())
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("register")
    extract = commands.add_parser("extract")
    extract.add_argument("decisions", type=Path)
    commands.add_parser("status")
    commands.add_parser("undo")
    args = parser.parse_args(list(argv) if argv is not None else None)
    home = args.home.expanduser()
    if args.command == "register":
        answer: Any = register_sources(home)
    elif args.command == "extract":
        try:
            decisions = json.loads(args.decisions.expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise SourceMigrationError("事实决定文件读不出来。") from error
        answer = apply_facts(home, decisions)
    elif args.command == "status":
        answer = status(home)
    else:
        answer = undo_last_run(home)
    print(json.dumps(answer, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
