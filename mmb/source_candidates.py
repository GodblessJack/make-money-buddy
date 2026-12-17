"""知识来源候选：扫描只收集并清洗，不写正式事实或洞察。"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from . import atomic, diagnose, dongcha


@dataclass(frozen=True)
class Candidate:
    id: str
    source: str
    source_id: str
    message_id: str
    text: str
    observed_at: str
    date: str
    location: str
    fingerprint: str
    kind: str = "历史消息"
    first_seen: str = ""
    updated_at: str = ""

    def stored(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ScanReport:
    candidates: tuple[Candidate, ...]
    new: int
    updated: int
    unchanged: int
    unreadable: tuple[str, ...] = ()


def _fingerprint(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()[:16]


def _candidate(*, source: str, source_id: str, message_id: str, text: str, timestamp: str, location: str, kind: str) -> Candidate | None:
    clean = dongcha.normalize_history_request(text) if kind == "历史消息" else " ".join(text.split())
    if not clean:
        return None
    anchor = f"{source}:{source_id}:{message_id}"
    candidate_id = "history:" + hashlib.sha256(anchor.encode("utf-8")).hexdigest()[:20] if kind == "历史消息" else "document:" + hashlib.sha256(anchor.encode("utf-8")).hexdigest()[:20]
    date = timestamp[:10] if len(timestamp) >= 10 else ""
    return Candidate(
        id=candidate_id,
        source=source,
        source_id=source_id,
        message_id=message_id,
        text=clean,
        observed_at=timestamp,
        date=date,
        location=location,
        fingerprint=_fingerprint(clean),
        kind=kind,
        first_seen=timestamp,
        updated_at=timestamp,
    )


def _history_files(home: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for name, folder in (("Codex", home / ".codex" / "sessions"), ("Codex", home / ".codex" / "archived_sessions")):
        if folder.is_dir():
            found.extend((name, p) for p in sorted(folder.rglob("*.jsonl")))
    claude = home / ".claude" / "projects"
    if claude.is_dir():
        found.extend(("Claude Code", p) for p in sorted(claude.glob("*/*.jsonl")))
    return found


def _codex_candidates(home: Path, path: Path) -> list[Candidate]:
    relative = path.relative_to(home).as_posix()
    found: list[Candidate] = []
    for line_no, line in enumerate(diagnose.lines_of(path), start=1):
        if b'"role":"user"' not in line and b'"role": "user"' not in line:
            continue
        row = diagnose.parse(line)
        if not isinstance(row, dict) or row.get("type") != "response_item":
            continue
        payload = row.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "message" or payload.get("role") != "user":
            continue
        text = diagnose.block_text(payload.get("content"))
        message_id = str(payload.get("id") or f"line:{line_no}")
        timestamp = str(row.get("timestamp") or "")
        candidate = _candidate(source="Codex", source_id=relative, message_id=message_id, text=text, timestamp=timestamp, location=f"{relative}:{line_no}", kind="历史消息")
        if candidate is not None:
            found.append(candidate)
    return found


def _claude_candidates(home: Path, path: Path) -> list[Candidate]:
    relative = path.relative_to(home).as_posix()
    found: list[Candidate] = []
    for line_no, line in enumerate(diagnose.lines_of(path), start=1):
        if b'"type":"user"' not in line and b'"type": "user"' not in line:
            continue
        row = diagnose.parse(line)
        if not isinstance(row, dict) or row.get("type") != "user" or row.get("isSidechain") or row.get("isCompactSummary"):
            continue
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not diagnose.spoken_by_member(row, content):
            continue
        text = diagnose.member_text(content if isinstance(content, str) else diagnose.block_text(content))
        message_id = str(row.get("uuid") or (message.get("id") if isinstance(message, dict) else "") or f"line:{line_no}")
        timestamp = str(row.get("timestamp") or "")
        candidate = _candidate(source="Claude Code", source_id=relative, message_id=message_id, text=text, timestamp=timestamp, location=f"{relative}:{line_no}", kind="历史消息")
        if candidate is not None:
            found.append(candidate)
    return found


def extract_history(home: Path, *, files: Sequence[Path] | None = None) -> tuple[list[Candidate], list[str]]:
    """只提取清洗后的历史消息候选，不持久化，也不接触正式大脑。"""
    home = home.expanduser()
    items = [(name, path) for name, path in _history_files(home)] if files is None else [("Codex" if ".codex" in p.parts else "Claude Code", p) for p in files]
    candidates: list[Candidate] = []
    unreadable: list[str] = []
    for name, path in items:
        try:
            rows = _codex_candidates(home, path) if name == "Codex" else _claude_candidates(home, path)
        except (OSError, ValueError) as error:
            unreadable.append(f"{path.name}：{getattr(error, 'strerror', None) or type(error).__name__}")
            continue
        candidates.extend(rows)
    # 同一条消息在同一份日志中可能被记录成多种事件；稳定编号只保留最新一份。
    by_id = {item.id: item for item in candidates}
    return list(by_id.values()), unreadable


def scan_documents(home: Path, paths: Sequence[Path]) -> list[Candidate]:
    """从明确给出的资料文件生成候选；不写候选库或大脑。"""
    home = home.expanduser()
    result: list[Candidate] = []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for raw in paths:
        path = Path(raw).expanduser().resolve()
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        try:
            source_id = path.relative_to(home).as_posix() if home in path.parents else str(path)
        except ValueError:
            source_id = str(path)
        stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
        candidate = _candidate(source="资料", source_id=source_id, message_id=source_id, text=text, timestamp=stamp, location=str(path), kind="资料")
        if candidate is not None:
            result.append(Candidate(**{**candidate.stored(), "observed_at": now, "updated_at": now}))
    return result


def _load_store(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = data.get("candidates") if isinstance(data, dict) else None
    return rows if isinstance(rows, dict) else {}


def load_candidates(home: Path) -> dict[str, dict[str, Any]]:
    """读取历史、文档和采访候选；只是候选，不是正式事实或洞察。"""
    root = home.expanduser() / ".mmb" / "candidates"
    result: dict[str, dict[str, Any]] = {}
    for name in ("history.json", "documents.json"):
        result.update(_load_store(root / name))
    return result


def store_text_candidate(
    home: Path,
    text: str,
    *,
    source: str,
    source_id: str,
    message_id: str,
    location: str = "",
    kind: str = "采访素材",
    store: Path | None = None,
) -> Candidate | None:
    """把采访、纠偏或扫描结果保存为待整理候选，不写正式事实或洞察。"""
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    candidate = _candidate(
        source=source,
        source_id=source_id,
        message_id=message_id,
        text=text,
        timestamp=stamp,
        location=location or f"{source_id}:{message_id}",
        kind=kind,
    )
    if candidate is None:
        return None
    target = store.expanduser() if store else home.expanduser() / ".mmb" / "candidates" / "documents.json"
    _merge_candidates(target, [candidate])
    return candidate


def scan_and_store(home: Path, store: Path, *, files: Sequence[Path] | None = None) -> ScanReport:
    """扫描并合并保存候选。相同候选不变，内容变化更新同一编号，绝不写正式洞察或事实。"""
    extracted, unreadable = extract_history(home, files=files)
    report = _merge_candidates(store, extracted)
    return ScanReport(report.candidates, report.new, report.updated, report.unchanged, tuple(unreadable))


def _merge_candidates(store: Path, extracted: Sequence[Candidate]) -> ScanReport:
    existing = _load_store(store)
    ignored_path = store.parent / "ignored.json"
    try:
        ignored_rows = json.loads(ignored_path.read_text(encoding="utf-8")).get("ignored", {})
    except (OSError, ValueError, AttributeError):
        ignored_rows = {}
    if not isinstance(ignored_rows, dict):
        ignored_rows = {}
    new = updated = unchanged = 0
    saved: list[Candidate] = []
    for item in extracted:
        if item.id in ignored_rows:
            continue
        old = existing.get(item.id)
        if old is None:
            new += 1
            result = item
        elif old.get("fingerprint") == item.fingerprint:
            unchanged += 1
            result = Candidate(**{**item.stored(), "first_seen": str(old.get("first_seen") or item.first_seen)})
        else:
            updated += 1
            result = Candidate(**{**item.stored(), "first_seen": str(old.get("first_seen") or item.first_seen), "updated_at": item.observed_at})
        existing[item.id] = result.stored()
        saved.append(result)
    store.parent.mkdir(parents=True, exist_ok=True)
    atomic.write(store, (json.dumps({"version": 1, "candidates": existing}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return ScanReport(tuple(saved), new, updated, unchanged)


def scan_documents_and_store(home: Path, store: Path, paths: Sequence[Path]) -> ScanReport:
    """保存资料文件候选；同路径修改只更新原候选，不写正式事实。"""
    return _merge_candidates(store, scan_documents(home, paths))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mmb.source_candidates")
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--store", type=Path, default=None)
    parser.add_argument("--document", action="append", default=[])
    args = parser.parse_args(list(argv) if argv is not None else None)
    home = args.home.expanduser()
    store = args.store.expanduser() if args.store else home / ".mmb" / "candidates" / ("documents.json" if args.document else "history.json")
    report = scan_documents_and_store(home, store, [Path(item) for item in args.document]) if args.document else scan_and_store(home, store)
    print(json.dumps({"candidates": [item.stored() for item in report.candidates], "new": report.new, "updated": report.updated, "unchanged": report.unchanged, "unreadable": list(report.unreadable)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
