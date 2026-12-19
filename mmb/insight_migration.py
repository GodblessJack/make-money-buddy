"""把旧的“一条消息一页洞察”迁成“整理陈述＋多次出现”。

迁移先生成只读方案；应用方案前自动保存完整快照和辅助状态。旧页面原文进入
迁移归档，关系改挂到新洞察，整个过程可以按最近一次迁移整体撤销。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import atomic, brain, brain_engine, insights, knowledge


class MigrationError(RuntimeError):
    """迁移方案或当前状态不允许继续。"""


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _root(home: Path) -> Path:
    return home.expanduser() / ".mmb" / "migrations" / "insights"


def _manifest_path(home: Path) -> Path:
    return _root(home) / "manifest.json"


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, value: Any) -> None:
    atomic.write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _manifest(home: Path) -> dict[str, Any]:
    value = _read_json(_manifest_path(home), {})
    if not isinstance(value, dict):
        value = {}
    value.setdefault("version", 1)
    value.setdefault("legacy", {})
    value.setdefault("applied", {})
    value.setdefault("runs", [])
    return value


def _legacy_id(value: str) -> str:
    return str(value or "").strip().removesuffix(".md").split("/")[-1]


def _date_from(path: Path) -> str:
    raw = brain.read_field(path, "对话") or brain.read_field(path, "对话日期") or brain.read_field(path, "日期") or ""
    found = _DATE.search(raw)
    return found.group(0) if found else ""


def _legacy_entry(home: Path, path: Path) -> dict[str, Any]:
    identifier = path.stem
    quote = (brain.read_field(path, "原话") or brain.read_field(path, "标题") or "").strip()
    date = _date_from(path)
    relative = path.relative_to(brain.folder(home)).as_posix()
    rule = brain.read_field(path, "规则") or ""
    category = brain.read_field(path, "类别") or ""
    source = brain.read_field(path, "来源") or brain.read_field(path, "对话") or "旧洞察"
    return {
        "legacy_id": identifier,
        "candidate_id": f"legacy:{identifier}",
        "quote": quote,
        "date": date,
        "observed_at": date,
        "source": source,
        "source_id": relative,
        "location": relative,
        "fingerprint": hashlib.sha256(" ".join(quote.split()).encode("utf-8")).hexdigest()[:16],
        "rule": rule,
        "category": category,
        "title": brain.read_field(path, "标题") or "",
    }


def legacy_insights(home: Path) -> dict[str, dict[str, Any]]:
    """读取尚未迁移的旧洞察页；新结构的整理洞察不在这里重复处理。"""
    folder = brain.folder(home) / insights.DOMAIN
    if not folder.is_dir():
        return {}
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(folder.glob("*.md")):
        if brain.read_field(path, "记录形式") == insights.FORM:
            continue
        found[path.stem] = _legacy_entry(home, path)
    return found


def _ids(value: Any, label: str) -> list[str]:
    if value is None:
        return []
    rows = value if isinstance(value, list) else [value]
    result: list[str] = []
    for item in rows:
        identifier = _legacy_id(str(item))
        if not identifier:
            raise MigrationError(f"{label}里有空编号。")
        if identifier in result:
            raise MigrationError(f"{label}里重复写了 {identifier}。")
        result.append(identifier)
    return result


def prepare_plan(home: Path, decisions: Mapping[str, Any]) -> dict[str, Any]:
    """只读校验 Agent 的整理决定；不改任何正式页面。"""
    legacy = legacy_insights(home)
    manifest = _manifest(home)
    mapped = manifest["legacy"] if isinstance(manifest.get("legacy"), dict) else {}
    raw_groups = decisions.get("groups") if isinstance(decisions, Mapping) else None
    raw_tasks = decisions.get("tasks") if isinstance(decisions, Mapping) else None
    raw_ignored = decisions.get("ignored") or decisions.get("ignore") if isinstance(decisions, Mapping) else None
    groups = raw_groups if isinstance(raw_groups, list) else []
    tasks = raw_tasks if isinstance(raw_tasks, list) else []
    ignored = raw_ignored if isinstance(raw_ignored, list) else []
    used: dict[str, str] = {}
    planned_groups: list[dict[str, Any]] = []
    planned_tasks: list[dict[str, Any]] = []
    planned_ignored: list[dict[str, Any]] = []
    keys: set[str] = set()

    def claim(identifier: str, owner: str) -> bool:
        if identifier in mapped:
            return False
        if identifier in used:
            raise MigrationError(f"旧洞察 {identifier} 同时出现在 {used[identifier]} 和 {owner}。")
        if identifier not in legacy:
            raise MigrationError(f"大脑里找不到旧洞察 {identifier}。")
        used[identifier] = owner
        return True

    for index, raw in enumerate(groups, start=1):
        if not isinstance(raw, Mapping):
            raise MigrationError(f"第 {index} 组不是一份整理决定。")
        key = str(raw.get("key") or f"g{index}").strip()
        statement = " ".join(str(raw.get("statement") or "").split())
        if not key or key in keys:
            raise MigrationError("每组都要有唯一 key。")
        if not statement:
            raise MigrationError(f"第 {index} 组缺少整理后的陈述。")
        keys.add(key)
        ids = _ids(raw.get("legacy_ids"), f"第 {index} 组")
        occurrences: list[dict[str, Any]] = []
        for identifier in ids:
            if identifier in mapped:
                mapped_group = str(mapped[identifier].get("group") or "") if isinstance(mapped[identifier], Mapping) else ""
                if mapped_group and mapped_group != key:
                    raise MigrationError(f"旧洞察 {identifier} 已经迁到另一组；请用拆分或改挂来调整。")
                previous = mapped[identifier].get("occurrence") if isinstance(mapped[identifier], Mapping) else None
                if isinstance(previous, dict):
                    occurrences.append(previous)
                continue
            if claim(identifier, f"第 {index} 组"):
                occurrences.append(legacy[identifier])
        confirmed = bool(raw.get("confirmed"))
        if occurrences and len(occurrences) < 2 and not confirmed:
            raise MigrationError(f"第 {index} 组只有一次普通出现；明确长期原则请标 confirmed，否则请移为任务或忽略。")
        planned_groups.append(
            {
                "key": key,
                "statement": statement,
                "confirmed": confirmed,
                "occurrences": occurrences,
                "already_applied": key in manifest.get("applied", {}),
            }
        )

    for index, raw in enumerate(tasks, start=1):
        if isinstance(raw, Mapping):
            identifier = _legacy_id(str(raw.get("legacy_id") or raw.get("id") or ""))
            reason = " ".join(str(raw.get("reason") or "").split())
        else:
            identifier = _legacy_id(str(raw))
            reason = ""
        if claim(identifier, f"任务 {identifier}"):
            planned_tasks.append({"legacy_id": identifier, "reason": reason or "一次性任务或作品修改", "occurrence": legacy[identifier]})

    for raw in ignored:
        identifier = _legacy_id(str(raw.get("legacy_id") or raw.get("id") or "") if isinstance(raw, Mapping) else str(raw))
        if claim(identifier, f"忽略 {identifier}"):
            planned_ignored.append({"legacy_id": identifier, "occurrence": legacy[identifier]})

    pending = sorted(identifier for identifier in legacy if identifier not in used and identifier not in mapped)
    return {
        "version": 1,
        "groups": planned_groups,
        "tasks": planned_tasks,
        "ignored": planned_ignored,
        "pending": pending,
        "already_migrated": sorted(identifier for identifier in legacy if identifier in mapped),
    }


def _occurrence(entry: Mapping[str, Any]) -> insights.Occurrence:
    return insights.Occurrence(
        candidate_id=str(entry.get("candidate_id") or ""),
        quote=str(entry.get("quote") or ""),
        date=str(entry.get("date") or ""),
        observed_at=str(entry.get("observed_at") or ""),
        source=str(entry.get("source") or ""),
        source_id=str(entry.get("source_id") or ""),
        location=str(entry.get("location") or ""),
        fingerprint=str(entry.get("fingerprint") or ""),
    )


def _archive_file(home: Path, archive_dir: Path, identifier: str) -> str:
    source = brain.folder(home) / insights.DOMAIN / f"{identifier}.md"
    if not source.is_file():
        return ""
    target = archive_dir / "legacy" / f"{identifier}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic.copy(source, target)
    return str(target)


def _capture_auxiliary(home: Path, run_dir: Path) -> None:
    candidates = home.expanduser() / ".mmb" / "candidates"
    for name in ("tasks.json", "insight_operations.json"):
        source = candidates / name
        if source.is_file():
            target = run_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic.copy(source, target)


def _restore_auxiliary(home: Path, run_dir: Path) -> None:
    candidates = home.expanduser() / ".mmb" / "candidates"
    for name in ("tasks.json", "insight_operations.json"):
        saved = run_dir / name
        target = candidates / name
        if saved.is_file():
            atomic.copy(saved, target)
        else:
            target.unlink(missing_ok=True)


def _save_manifest(home: Path, manifest: Mapping[str, Any]) -> None:
    _write_json(_manifest_path(home), manifest)


def apply_plan(home: Path, decisions: Mapping[str, Any]) -> dict[str, Any]:
    """应用方案。中途中断后可安全重跑；同一组来源键不会重复创建洞察。"""
    home = home.expanduser()
    plan = prepare_plan(home, decisions)
    actionable = any(group["occurrences"] and not group["already_applied"] for group in plan["groups"]) or bool(
        plan["tasks"] or plan["ignored"]
    )
    manifest = _manifest(home)
    # 先补齐上次已经写入对照表、但还未来得及删除的旧页。
    cleaned = 0
    for identifier, row in list((manifest.get("legacy") or {}).items()):
        old = brain.folder(home) / insights.DOMAIN / f"{identifier}.md"
        if old.is_file():
            archive_value = str(row.get("archive") or "")
            archive = _archive_file(home, Path(archive_value).parent.parent, identifier) if archive_value else ""
            if archive and not row.get("archive"):
                row["archive"] = archive
                _save_manifest(home, manifest)
            if archive_value or archive:
                old.unlink()
                cleaned += 1
    if not actionable:
        checked = brain_engine.maintain(home)
        return {"ok": checked["ok"], "changed": False, "cleaned": cleaned, "plan": plan, "issues": checked["issues"]}

    snapshot = brain_engine.snapshot(home, label="整理洞察前")
    run_id = time.strftime("%Y%m%d-%H%M%S")
    run_dir = _root(home) / run_id
    suffix = 2
    while run_dir.exists():
        run_dir = _root(home) / f"{run_id}-{suffix}"
        suffix += 1
    run_dir.mkdir(parents=True, exist_ok=True)
    _write_json(run_dir / "plan.json", plan)
    _capture_auxiliary(home, run_dir)
    run: dict[str, Any] = {
        "id": run_dir.name,
        "time": time.time(),
        "snapshot": str(snapshot),
        "dir": str(run_dir),
        "legacy": {},
        "groups": {},
    }
    manifest["runs"].append(run)
    _save_manifest(home, manifest)

    created: list[dict[str, Any]] = []
    for group in plan["groups"]:
        if group["already_applied"]:
            existing = manifest.get("applied", {}).get(group["key"])
            if existing:
                run["groups"][group["key"]] = existing
            continue
        result = insights.import_occurrences(
            home,
            group["statement"],
            [_occurrence(entry) for entry in group["occurrences"]],
            confirmed=group["confirmed"],
            origin_key=f"insight-migration:{group['key']}",
        )
        target = f"dongcha/{result.id}"
        for entry in group["occurrences"]:
            identifier = entry["legacy_id"]
            previous = manifest["legacy"].get(identifier, {})
            archive = _archive_file(home, run_dir, identifier) or str(previous.get("archive") or "")
            knowledge.redirect(home, f"dongcha/{identifier}", target, reason=f"旧洞察 {identifier} 已整理为 {result.id}。")
            manifest["legacy"][identifier] = {
                "status": "洞察",
                "target": target,
                "archive": archive,
                "group": group["key"],
                "occurrence": entry,
            }
            run["legacy"][identifier] = manifest["legacy"][identifier]
            _save_manifest(home, manifest)
            (brain.folder(home) / insights.DOMAIN / f"{identifier}.md").unlink(missing_ok=True)
        manifest["applied"][group["key"]] = result.id
        run["groups"][group["key"]] = result.id
        _save_manifest(home, manifest)
        created.append({"key": group["key"], "id": result.id, "occurrences": len(result.occurrences), "status": result.status})

    if plan["tasks"]:
        insights.mark_tasks(home, [f"legacy:{item['legacy_id']}" for item in plan["tasks"]], reason="洞察迁移：一次性任务或作品修改")
    for kind, rows in (("任务", plan["tasks"]), ("忽略", plan["ignored"])):
        for item in rows:
            identifier = item["legacy_id"]
            entry = item["occurrence"]
            archive = _archive_file(home, run_dir, identifier)
            manifest["legacy"][identifier] = {
                "status": kind,
                "target": "",
                "archive": archive,
                "reason": item.get("reason") or "",
                "occurrence": entry,
            }
            run["legacy"][identifier] = manifest["legacy"][identifier]
            _save_manifest(home, manifest)
            (brain.folder(home) / insights.DOMAIN / f"{identifier}.md").unlink(missing_ok=True)

    checked = brain_engine.maintain(home)
    return {
        "ok": checked["ok"],
        "changed": True,
        "run": run["id"],
        "snapshot": str(snapshot),
        "created": created,
        "tasks": len(plan["tasks"]),
        "ignored": len(plan["ignored"]),
        "pending": plan["pending"],
        "issues": checked["issues"],
    }


def undo_last_run(home: Path) -> dict[str, Any]:
    """整体撤销最近一次迁移：恢复大脑、任务库和操作历史到迁移前快照。"""
    home = home.expanduser()
    manifest = _manifest(home)
    runs = manifest.get("runs") if isinstance(manifest.get("runs"), list) else []
    if not runs or not isinstance(runs[-1], dict):
        raise MigrationError("没有可以撤销的洞察迁移。")
    run = runs[-1]
    snapshot = Path(str(run.get("snapshot") or ""))
    if not snapshot.is_file():
        raise MigrationError("这次迁移的快照不在了，不能自动撤销。")
    restored = brain_engine.restore_snapshot(home, snapshot)
    raw_run_dir = str(run.get("dir") or "")
    if raw_run_dir:
        _restore_auxiliary(home, Path(raw_run_dir))
    for identifier in (run.get("legacy") or {}):
        manifest["legacy"].pop(identifier, None)
    for key in (run.get("groups") or {}):
        manifest["applied"].pop(key, None)
    manifest["runs"].pop()
    _save_manifest(home, manifest)
    return {"ok": bool(restored.get("ok")), "restored": restored.get("restored", 0), "run": run.get("id", ""), "issues": restored.get("issues", [])}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mmb.insight_migration")
    parser.add_argument("--home", type=Path, default=Path.home())
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("plan")
    preview.add_argument("decisions", type=Path)
    preview.add_argument("--output", type=Path)
    apply = commands.add_parser("apply")
    apply.add_argument("decisions", type=Path)
    commands.add_parser("undo")
    commands.add_parser("list")
    args = parser.parse_args(list(argv) if argv is not None else None)
    home = args.home.expanduser()
    if args.command == "undo":
        answer: Any = undo_last_run(home)
    elif args.command == "list":
        answer = {"legacy": legacy_insights(home), "manifest": _manifest(home)}
    else:
        decisions = _read_json(args.decisions.expanduser(), None)
        if not isinstance(decisions, dict):
            raise MigrationError("迁移决定文件读不出来，或者不是 JSON 对象。")
        if args.command == "plan":
            answer = prepare_plan(home, decisions)
            if args.output:
                _write_json(args.output.expanduser(), answer)
        else:
            answer = apply_plan(home, decisions)
    print(json.dumps(answer, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
