#!/usr/bin/env python3
"""长脑子的 Agent 入口：查看候选、扫描来源并调用统一的记忆接口。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any


def find_repo(script: Path) -> Path | None:
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def _ensure_runtime(repo: Path) -> None:
    """旧 Python 自动切到 MMB 已准备的运行环境，不把版本问题交给用户。"""
    if sys.version_info >= (3, 10) or os.environ.get("MMB_RUNTIME_READY") == "1":
        return
    names = [
        str(Path.home() / ".mmb" / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")),
        str(Path.home() / ".local" / "bin" / ("python3.12.exe" if os.name == "nt" else "python3.12")),
        shutil.which("python3.13") or "",
        shutil.which("python3.12") or "",
        shutil.which("python3") or "",
    ]
    for name in names:
        if not name or not Path(name).exists():
            continue
        try:
            checked = subprocess.run(
                [name, "-c", "import sys; raise SystemExit(sys.version_info < (3, 10))"],
                capture_output=True,
                timeout=8,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if checked.returncode == 0:
            os.environ["MMB_RUNTIME_READY"] = "1"
            os.execv(name, [name, str(Path(__file__).resolve()), *sys.argv[1:]])
    raise RuntimeError("没有找到可用的 MMB 运行环境。")


def _read_json(path: Path, key: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = value.get(key) if isinstance(value, dict) else None
    return rows if isinstance(rows, dict) else {}


def _status(home: Path) -> dict[str, Any]:
    from mmb import brain_engine, facts, insights, source_candidates, source_migration

    candidates = source_candidates.load_candidates(home)
    assigned = {
        occurrence.candidate_id: item.id
        for item in insights.list_insights(home)
        for occurrence in item.occurrences
    }
    tasks = _read_json(home / ".mmb" / "candidates" / "tasks.json", "tasks")
    ignored = _read_json(home / ".mmb" / "candidates" / "ignored.json", "ignored")
    candidate_assigned = [identifier for identifier in candidates if identifier in assigned]
    candidate_tasks = [identifier for identifier in candidates if identifier in tasks]
    candidate_ignored = [identifier for identifier in candidates if identifier in ignored]
    knowledge_rows = facts.list_facts(home)
    insight_rows = insights.list_insights(home)
    checked = brain_engine.validate(home)
    source_state = source_migration.status(home)
    return {
        "候选": {
            "总数": len(candidates),
            "待整理": len(candidates) - len(candidate_assigned) - len(candidate_tasks) - len(candidate_ignored),
            "已归入洞察": len(candidate_assigned),
            "已标任务": len(candidate_tasks),
            "已忽略": len(candidate_ignored),
        },
        "知道的事": {"事实": len(knowledge_rows), "来源资料": source_state["sources"]},
        "我的洞察": {
            "条数": len(insight_rows),
            "出现记录": sum(len(item.occurrences) for item in insight_rows),
        },
        "来源登记": source_state,
        "大脑检查": checked,
    }


def _candidates(home: Path, *, limit: int, offset: int, include_all: bool, kind: str) -> list[dict[str, Any]]:
    from mmb import insights, source_candidates

    rows = source_candidates.load_candidates(home)
    assigned = {
        occurrence.candidate_id: item.id
        for item in insights.list_insights(home)
        for occurrence in item.occurrences
    }
    tasks = _read_json(home / ".mmb" / "candidates" / "tasks.json", "tasks")
    ignored = _read_json(home / ".mmb" / "candidates" / "ignored.json", "ignored")
    ordered = sorted(
        rows.values(),
        key=lambda item: (str(item.get("updated_at") or item.get("observed_at") or ""), str(item.get("id") or "")),
        reverse=True,
    )
    answer: list[dict[str, Any]] = []
    for item in ordered:
        if kind and str(item.get("kind") or "") != kind:
            continue
        identifier = str(item.get("id") or "")
        state = (
            "已归入洞察：" + assigned[identifier]
            if identifier in assigned
            else "已标任务"
            if identifier in tasks
            else "已忽略"
            if identifier in ignored
            else "待整理"
        )
        if state != "待整理" and not include_all:
            continue
        answer.append(
            {
                "id": identifier,
                "state": state,
                "text": str(item.get("text") or ""),
                "date": str(item.get("date") or ""),
                "source": str(item.get("source") or ""),
                "kind": str(item.get("kind") or ""),
                "location": str(item.get("location") or ""),
            }
        )
    return answer[max(0, offset) : max(0, offset) + max(1, min(limit, 200))]


def _scan(home: Path, *, documents: list[Path]) -> dict[str, Any]:
    from mmb import source_candidates

    if documents:
        store = home / ".mmb" / "candidates" / "documents.json"
        report = source_candidates.scan_documents_and_store(home, store, documents)
        destination = "文档候选"
    else:
        store = home / ".mmb" / "candidates" / "history.json"
        report = source_candidates.scan_and_store(home, store)
        destination = "历史候选"
    return {
        "written": "只写入候选库，没有创建正式事实或洞察。",
        "store": destination,
        "new": report.new,
        "updated": report.updated,
        "unchanged": report.unchanged,
        "unreadable": list(report.unreadable),
    }


def _print(value: Any) -> int:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    repo = find_repo(Path(__file__).resolve())
    if repo is None:
        print("MMB 长脑子：找不到 Make Money Buddy 仓库。")
        return 1
    _ensure_runtime(repo)
    sys.path.insert(0, str(repo))

    parser = argparse.ArgumentParser(prog="zhangnaozi.py")
    parser.add_argument("--home", type=Path, default=Path.home())
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="查看候选、事实、洞察、来源和大脑检查")
    prepare = commands.add_parser("prepare", help="读取当前本体，并搜索与本次任务相关的大脑材料")
    prepare.add_argument("--task", required=True, help="本次任务的用户原话和目标")
    prepare.add_argument("--query", action="append", default=[], help="补充搜索词，可重复")
    prepare.add_argument("--limit", type=int, default=8, help="最多返回多少条相关材料")
    show = commands.add_parser("candidates", help="读取待整理候选")
    show.add_argument("--limit", type=int, default=30)
    show.add_argument("--offset", type=int, default=0)
    show.add_argument("--all", action="store_true", dest="include_all")
    show.add_argument("--kind", default="")
    scan = commands.add_parser("scan", help="只扫描并更新候选，不写正式记录")
    scan.add_argument("--document", action="append", default=[], type=Path)
    finish = commands.add_parser("finish", help="把本轮整理结果记到工作台状态")
    finish.add_argument("--summary", required=True)
    finish.add_argument("--changed", type=int, default=0)
    link = commands.add_parser("link", help="按原文依据连接两条真实大脑记录")
    link.add_argument("source")
    link.add_argument("target")
    link.add_argument("--evidence", required=True)
    link.add_argument("--relation", default="关联")
    for name in ("brain", "insights", "facts", "sources"):
        child = commands.add_parser(name, help=f"交给 MMB 的 {name} 接口执行")
        child.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    home = args.home.expanduser()
    if args.command == "status":
        return _print(_status(home))
    if args.command == "prepare":
        from mmb import skill_context

        try:
            return _print(
                skill_context.prepare(
                    home,
                    task=args.task,
                    queries=args.query,
                    limit=args.limit,
                )
            )
        except ValueError as error:
            print(f"MMB 记忆准备：{error}")
            return 2
    if args.command == "candidates":
        return _print(_candidates(home, limit=args.limit, offset=args.offset, include_all=args.include_all, kind=args.kind))
    if args.command == "scan":
        return _print(_scan(home, documents=[path.expanduser() for path in args.document]))
    if args.command == "finish":
        from mmb import growth

        return _print(growth.record_agent_round(home, args.summary, changed=args.changed))
    if args.command == "link":
        from mmb import associations

        return _print(
            associations.link(
                home,
                args.source,
                args.target,
                evidence=args.evidence,
                relation=args.relation,
                source_name="长脑子整理",
            )
        )
    if args.command == "brain":
        from mmb.brain_engine import main as target_main

        return target_main(args.arguments)
    if args.command == "insights":
        from mmb.insights import main as target_main

        return target_main(["--home", str(home), *args.arguments])
    if args.command == "facts":
        from mmb.facts import main as target_main

        return target_main(["--home", str(home), *args.arguments])
    from mmb.source_migration import main as target_main

    return target_main(["--home", str(home), *args.arguments])


if __name__ == "__main__":
    raise SystemExit(main())
