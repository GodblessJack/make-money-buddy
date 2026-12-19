"""整理后的“我的洞察”：一条要求保留多次出现记录，程序计算次数与时间。"""

from __future__ import annotations

import argparse
import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import atomic, brain, brain_engine, knowledge

DOMAIN = "dongcha"
FORM = "整理洞察"


class InsightError(RuntimeError):
    pass


class CandidateAlreadyAssigned(InsightError):
    pass


class CandidateUnavailable(InsightError):
    pass


@dataclass(frozen=True)
class Occurrence:
    candidate_id: str
    quote: str
    date: str
    observed_at: str
    source: str
    source_id: str
    location: str
    fingerprint: str


@dataclass(frozen=True)
class Insight:
    id: str
    statement: str
    status: str
    occurrences: tuple[Occurrence, ...]
    first_date: str
    last_date: str
    path: Path
    origin_key: str = ""


def _candidate_paths(home: Path) -> list[Path]:
    root = home.expanduser() / ".mmb" / "candidates"
    return [root / "history.json", root / "documents.json"]


def _task_path(home: Path) -> Path:
    return home.expanduser() / ".mmb" / "candidates" / "tasks.json"


def _ignored_path(home: Path) -> Path:
    return home.expanduser() / ".mmb" / "candidates" / "ignored.json"


def _journal_path(home: Path) -> Path:
    return home.expanduser() / ".mmb" / "candidates" / "insight_operations.json"


def _read_json(path: Path, key: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        rows = value.get(key)
        return rows if isinstance(rows, dict) else {}
    except (OSError, ValueError):
        return {}


def _candidates(home: Path) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for path in _candidate_paths(home):
        result.update(_read_json(path, "candidates"))
    return result


def _tasks(home: Path) -> dict[str, Any]:
    return _read_json(_task_path(home), "tasks")


def _ignored(home: Path) -> dict[str, Any]:
    return _read_json(_ignored_path(home), "ignored")


def _capture_state(home: Path) -> dict[str, Any]:
    """记下洞察目录与任务库，供一次整理操作精确撤销。"""
    root = _folder(home)
    pages = (
        [
            {"path": path.relative_to(root).as_posix(), "text": path.read_text(encoding="utf-8-sig", errors="replace")}
            for path in sorted(root.rglob("*.md"))
        ]
        if root.is_dir()
        else []
    )
    tasks = _task_path(home)
    ignored = _ignored_path(home)
    return {
        "pages": pages,
        "tasks": tasks.read_text(encoding="utf-8-sig", errors="replace") if tasks.is_file() else None,
        "ignored": ignored.read_text(encoding="utf-8-sig", errors="replace") if ignored.is_file() else None,
    }


def _read_journal(home: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(_journal_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("operations") if isinstance(data, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _write_journal(home: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path = _journal_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "operations": list(rows)[-50:]}
    atomic.write(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _record_operation(home: Path, action: str, before: Mapping[str, Any]) -> None:
    rows = _read_journal(home)
    rows.append(
        {
            "id": len(rows) + 1,
            "time": time.time(),
            "action": action,
            "before": dict(before),
        }
    )
    _write_journal(home, rows)


def history(home: Path) -> list[dict[str, Any]]:
    """返回整理操作历史；每项代表可以整体撤销的一步。"""
    return [
        {"id": row.get("id"), "time": row.get("time"), "action": row.get("action")}
        for row in _read_journal(home)
    ]


def undo_last(home: Path) -> dict[str, Any]:
    """撤销最近一步新建、归并、拆分或标任务，不碰其他正式记录。"""
    with brain_engine.locked(home):
        rows = _read_journal(home)
        if not rows:
            raise InsightError("没有可以撤销的洞察整理操作。")
        operation = rows.pop()
        before = operation.get("before")
        if not isinstance(before, dict) or not isinstance(before.get("pages"), list):
            raise InsightError("这条操作历史不完整，不能自动撤销。")
        root = _folder(home)
        root.mkdir(parents=True, exist_ok=True)
        wanted: set[str] = set()
        for entry in before["pages"]:
            relative = str(entry.get("path") or "") if isinstance(entry, dict) else ""
            if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
                raise InsightError("操作历史包含不安全的记录路径，不能自动撤销。")
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic.write(target, str(entry.get("text") or "").encode("utf-8"))
            wanted.add(relative)
        for path in list(root.rglob("*.md")):
            if path.relative_to(root).as_posix() not in wanted:
                path.unlink()
        tasks = _task_path(home)
        if before.get("tasks") is None:
            tasks.unlink(missing_ok=True)
        else:
            atomic.write(tasks, str(before["tasks"]).encode("utf-8"))
        ignored = _ignored_path(home)
        if before.get("ignored") is None:
            ignored.unlink(missing_ok=True)
        else:
            atomic.write(ignored, str(before["ignored"]).encode("utf-8"))
        _write_journal(home, rows)
        return {"ok": True, "undone": operation.get("action") or "", "remaining": len(rows)}


def _status(occurrences: Sequence[Occurrence], confirmed: bool = False) -> str:
    if confirmed:
        return "用户确认"
    return "反复出现" if len(occurrences) >= 2 else "候选"


def _dates(occurrences: Sequence[Occurrence]) -> tuple[str, str]:
    dates = sorted(item.date for item in occurrences if item.date)
    return (dates[0], dates[-1]) if dates else ("", "")


def _page(insight: Insight) -> str:
    encoded = json.dumps([asdict(item) for item in insight.occurrences], ensure_ascii=False)
    fields: dict[str, str | Sequence[str]] = {
        "页面": "洞察",
        "记录形式": FORM,
        "编号": insight.id,
        "标题": insight.statement,
        "陈述": insight.statement,
        "状态": insight.status,
        "出现次数": str(len(insight.occurrences)),
        "首次": insight.first_date,
        "最近": insight.last_date,
        "来源": "整理洞察",
        "更新": brain.today(),
        "_出现记录": encoded,
    }
    if insight.origin_key:
        fields["来源键"] = insight.origin_key
    body = [
        f"# {insight.statement}",
        "",
        "## 整理陈述",
        "",
        insight.statement,
        "",
        "## 出现记录",
        "",
    ]
    for index, item in enumerate(insight.occurrences, start=1):
        body.extend(
            [
                f"### {index}. {item.date or '日期未记录'} · {item.source}",
                "",
                f"- 出现编号：{item.candidate_id}",
                f"- 原话：{item.quote}",
                f"- 来源位置：{item.location}",
                "",
            ]
        )
    return brain.frontmatter(fields) + "\n\n" + "\n".join(body).rstrip() + "\n"


def _read(path: Path) -> Insight | None:
    if brain.read_field(path, "记录形式") != FORM:
        return None
    try:
        raw = json.loads(brain.read_field(path, "_出现记录") or "[]")
    except ValueError:
        return None
    occurrences = tuple(
        Occurrence(
            candidate_id=str(item.get("candidate_id") or ""),
            quote=str(item.get("quote") or ""),
            date=str(item.get("date") or ""),
            observed_at=str(item.get("observed_at") or ""),
            source=str(item.get("source") or ""),
            source_id=str(item.get("source_id") or ""),
            location=str(item.get("location") or ""),
            fingerprint=str(item.get("fingerprint") or ""),
        )
        for item in raw
        if isinstance(item, dict) and item.get("candidate_id")
    )
    first, last = _dates(occurrences)
    return Insight(
        id=brain.read_field(path, "编号") or path.stem,
        statement=brain.read_field(path, "陈述") or brain.read_field(path, "标题") or "",
        status=brain.read_field(path, "状态") or _status(occurrences),
        occurrences=occurrences,
        first_date=first,
        last_date=last,
        path=path,
        origin_key=brain.read_field(path, "来源键") or "",
    )


def _folder(home: Path) -> Path:
    return brain.folder(home) / DOMAIN


def list_insights(home: Path) -> list[Insight]:
    folder = _folder(home)
    return [item for path in sorted(folder.glob("*.md")) if (item := _read(path)) is not None] if folder.is_dir() else []


def get_insight(home: Path, insight_id: str) -> Insight:
    for item in list_insights(home):
        if item.id == insight_id:
            return item
    raise InsightError("找不到这条整理后的洞察。")


def find_by_origin_key(home: Path, origin_key: str) -> Insight | None:
    for item in list_insights(home):
        if item.origin_key == origin_key:
            return item
    return None


def _assigned(home: Path) -> dict[str, str]:
    return {occ.candidate_id: item.id for item in list_insights(home) for occ in item.occurrences}


def _next_id(home: Path) -> str:
    numbers = [int(m.group(1)) for item in list_insights(home) if (m := re.fullmatch(r"i(\d+)", item.id))]
    return f"i{max(numbers, default=0) + 1:03d}"


def _occurrences(home: Path, ids: Sequence[str], assigned: Mapping[str, str] | None = None) -> tuple[Occurrence, ...]:
    candidates = _candidates(home)
    tasks = _tasks(home)
    ignored = _ignored(home)
    occupied = dict(assigned or {})
    result: list[Occurrence] = []
    seen: set[str] = set()
    for candidate_id in ids:
        if candidate_id in seen:
            continue
        seen.add(candidate_id)
        if candidate_id in tasks:
            raise CandidateUnavailable("这个候选已标为一次性任务，不能进入我的洞察。")
        if candidate_id in ignored:
            raise CandidateUnavailable("这个候选已经标为忽略，不能进入我的洞察。")
        if candidate_id in occupied:
            raise CandidateAlreadyAssigned("这个候选已经属于另一条洞察。")
        item = candidates.get(candidate_id)
        if not isinstance(item, dict):
            raise CandidateUnavailable(f"候选库里找不到这个候选：{candidate_id}")
        date = str(item.get("date") or str(item.get("observed_at") or "")[:10])
        result.append(
            Occurrence(
                candidate_id=candidate_id,
                quote=str(item.get("text") or ""),
                date=date,
                observed_at=str(item.get("observed_at") or ""),
                source=str(item.get("source") or ""),
                source_id=str(item.get("source_id") or ""),
                location=str(item.get("location") or ""),
                fingerprint=str(item.get("fingerprint") or ""),
            )
        )
    if not result:
        raise InsightError("一条洞察至少要保留一次出现记录。")
    return tuple(sorted(result, key=lambda item: (item.observed_at, item.candidate_id)))


def _deduplicate(occurrences: Iterable[Occurrence]) -> tuple[Occurrence, ...]:
    """同一来源、同一内容只计一次；换了消息编号也不能增加出现次数。"""
    result: dict[str, Occurrence] = {}
    identities: set[tuple[str, str]] = set()
    for item in occurrences:
        identity = (item.source_id, item.fingerprint)
        if item.source_id and item.fingerprint and identity in identities:
            continue
        if item.source_id and item.fingerprint:
            identities.add(identity)
        result[item.candidate_id] = item
    return tuple(sorted(result.values(), key=lambda item: (item.observed_at, item.candidate_id)))


def _save(
    home: Path,
    ident: str,
    statement: str,
    occurrences: Sequence[Occurrence],
    *,
    confirmed: bool = False,
    origin_key: str = "",
) -> Insight:
    clean = " ".join(statement.split())
    if not clean:
        raise InsightError("整理后的洞察陈述不能为空。")
    first, last = _dates(occurrences)
    path = _folder(home) / f"{ident}.md"
    item = Insight(ident, clean, _status(occurrences, confirmed), tuple(occurrences), first, last, path, origin_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    brain.write(path, _page(item), sync=True)
    return item


def create_from_candidates(home: Path, statement: str, candidate_ids: Sequence[str], *, confirmed: bool = False) -> Insight:
    with brain_engine.locked(home):
        before = _capture_state(home)
        occurrences = _occurrences(home, candidate_ids, _assigned(home))
        result = _save(home, _next_id(home), statement, occurrences, confirmed=confirmed)
        _record_operation(home, "新建洞察", before)
        return result


def import_occurrences(
    home: Path,
    statement: str,
    occurrences: Sequence[Occurrence],
    *,
    confirmed: bool = False,
    origin_key: str = "",
) -> Insight:
    """导入已整理的完整出现记录；相同来源键重复执行会返回原记录。"""
    with brain_engine.locked(home):
        if origin_key and (existing := find_by_origin_key(home, origin_key)) is not None:
            return existing
        before = _capture_state(home)
        occupied = _assigned(home)
        tasks = _tasks(home)
        ignored = _ignored(home)
        clean: list[Occurrence] = []
        seen: set[str] = set()
        for occurrence in occurrences:
            if not occurrence.candidate_id or occurrence.candidate_id in seen:
                continue
            seen.add(occurrence.candidate_id)
            if occurrence.candidate_id in tasks:
                raise CandidateUnavailable("这个候选已标为一次性任务，不能进入我的洞察。")
            if occurrence.candidate_id in ignored:
                raise CandidateUnavailable("这个候选已经标为忽略，不能进入我的洞察。")
            if occurrence.candidate_id in occupied:
                raise CandidateAlreadyAssigned("这个候选已经属于另一条洞察。")
            clean.append(occurrence)
        values = _deduplicate(clean)
        if not values:
            raise InsightError("一条洞察至少要保留一次出现记录。")
        result = _save(home, _next_id(home), statement, values, confirmed=confirmed, origin_key=origin_key)
        _record_operation(home, "导入整理洞察", before)
        return result


def add_occurrences(home: Path, insight_id: str, candidate_ids: Sequence[str]) -> Insight:
    with brain_engine.locked(home):
        before = _capture_state(home)
        item = get_insight(home, insight_id)
        assigned = {key: value for key, value in _assigned(home).items() if value != insight_id}
        added = _occurrences(home, candidate_ids, assigned)
        merged = {occ.candidate_id: occ for occ in (*item.occurrences, *added)}
        occurrences = _deduplicate(merged.values())
        result = _save(
            home,
            item.id,
            item.statement,
            occurrences,
            confirmed=item.status == "用户确认",
            origin_key=item.origin_key,
        )
        _record_operation(home, "补充出现记录", before)
        return result


def mark_tasks(home: Path, candidate_ids: Sequence[str], *, reason: str = "") -> None:
    with brain_engine.locked(home):
        before = _capture_state(home)
        occupied = _assigned(home)
        for candidate_id in candidate_ids:
            if candidate_id in occupied:
                raise CandidateAlreadyAssigned("已属于洞察的候选不能改标为一次性任务，请先拆分或移除。")
        rows = _tasks(home)
        for candidate_id in candidate_ids:
            rows[candidate_id] = {"reason": reason, "marked": brain.today()}
        path = _task_path(home)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic.write(path, (json.dumps({"version": 1, "tasks": rows}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        _record_operation(home, "标为一次性任务", before)


def mark_ignored(home: Path, candidate_ids: Sequence[str], *, reason: str = "") -> None:
    """把无关、包装或无需记录的候选留在候选库并标为忽略，不进入正式记忆。"""
    with brain_engine.locked(home):
        before = _capture_state(home)
        occupied = _assigned(home)
        tasks = _tasks(home)
        for candidate_id in candidate_ids:
            if candidate_id in occupied:
                raise CandidateAlreadyAssigned("已属于洞察的候选不能标为忽略，请先拆分或移除。")
            if candidate_id in tasks:
                raise CandidateUnavailable("这个候选已经标为一次性任务；如需忽略，请先撤销该任务标记。")
        rows = _ignored(home)
        for candidate_id in candidate_ids:
            rows[candidate_id] = {"reason": reason, "marked": brain.today()}
        path = _ignored_path(home)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic.write(path, (json.dumps({"version": 1, "ignored": rows}, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        _record_operation(home, "忽略候选", before)


def merge_insights(home: Path, target_id: str, *other_ids: str, statement: str = "") -> Insight:
    with brain_engine.locked(home):
        before = _capture_state(home)
        target = get_insight(home, target_id)
        others = [get_insight(home, ident) for ident in other_ids if ident != target_id]
        occurrences = {occ.candidate_id: occ for occ in target.occurrences}
        occurrences.update({occ.candidate_id: occ for item in others for occ in item.occurrences})
        result = _save(
            home,
            target.id,
            " ".join(statement.split()) or target.statement,
            _deduplicate(occurrences.values()),
            confirmed=target.status == "用户确认" or any(item.status == "用户确认" for item in others),
            origin_key=target.origin_key,
        )
        for item in others:
            _remap_relations(home, f"{DOMAIN}/{item.path.name.removesuffix('.md')}", f"{DOMAIN}/{result.path.name.removesuffix('.md')}")
            item.path.unlink(missing_ok=True)
        _record_operation(home, "合并洞察", before)
        return result


def split_insight(home: Path, insight_id: str, candidate_ids: Sequence[str], *, statement: str) -> Insight:
    with brain_engine.locked(home):
        before = _capture_state(home)
        source = get_insight(home, insight_id)
        selected = set(candidate_ids)
        moving = [occ for occ in source.occurrences if occ.candidate_id in selected]
        staying = [occ for occ in source.occurrences if occ.candidate_id not in selected]
        if not moving or not staying:
            raise InsightError("拆分要同时保留原洞察和新建洞察的至少一次出现记录。")
        result = _save(home, _next_id(home), statement, moving, confirmed=False)
        _save(
            home,
            source.id,
            source.statement,
            staying,
            confirmed=source.status == "用户确认",
            origin_key=source.origin_key,
        )
        _record_operation(home, "拆分洞察", before)
        return result


def _remap_relations(home: Path, old_id: str, new_id: str) -> None:
    """合并洞察时把旧页面的关系原样改挂到保留页，依据和历史不丢。"""
    if old_id == new_id:
        return
    knowledge.redirect(home, old_id, new_id, reason="洞察已合并，关系改挂到保留的洞察。")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mmb.insights")
    parser.add_argument("--home", type=Path, default=Path.home())
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("statement")
    create.add_argument("--candidate", action="append", required=True)
    create.add_argument("--confirmed", action="store_true")
    add = commands.add_parser("add")
    add.add_argument("id")
    add.add_argument("--candidate", action="append", required=True)
    task = commands.add_parser("task")
    task.add_argument("--candidate", action="append", required=True)
    task.add_argument("--reason", default="")
    ignore = commands.add_parser("ignore")
    ignore.add_argument("--candidate", action="append", required=True)
    ignore.add_argument("--reason", default="")
    merge = commands.add_parser("merge")
    merge.add_argument("target")
    merge.add_argument("others", nargs="+")
    merge.add_argument("--statement", default="")
    split = commands.add_parser("split")
    split.add_argument("id")
    split.add_argument("--candidate", action="append", required=True)
    split.add_argument("--statement", required=True)
    commands.add_parser("list")
    commands.add_parser("history")
    commands.add_parser("undo")
    args = parser.parse_args(list(argv) if argv is not None else None)
    home = args.home.expanduser()
    if args.command == "create":
        answer: Any = asdict(create_from_candidates(home, args.statement, args.candidate, confirmed=args.confirmed))
    elif args.command == "add":
        answer = asdict(add_occurrences(home, args.id, args.candidate))
    elif args.command == "task":
        mark_tasks(home, args.candidate, reason=args.reason)
        answer = {"ok": True, "tasks": args.candidate}
    elif args.command == "ignore":
        mark_ignored(home, args.candidate, reason=args.reason)
        answer = {"ok": True, "ignored": args.candidate}
    elif args.command == "merge":
        answer = asdict(merge_insights(home, args.target, *args.others, statement=args.statement))
    elif args.command == "split":
        answer = asdict(split_insight(home, args.id, args.candidate, statement=args.statement))
    elif args.command == "history":
        answer = history(home)
    elif args.command == "undo":
        answer = undo_last(home)
    else:
        answer = [asdict(item) for item in list_insights(home)]
    print(json.dumps(answer, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
