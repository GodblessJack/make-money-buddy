"""初始化三道闸：装齐依赖 → 五路扫描 → 采访，只认机器盖在 ~/.mmb/setup.json 的戳，不认口头汇报。

- 闸一「依赖装齐」：lark-cli、wx-cli（找不到就装）、ffmpeg，逐个真跑探针，逐项记结论（就绪/缺失+原因）。
- 闸二「五路扫描」：电脑文档、飞书、微信、素材文件夹、对话历史，每路必有结论——拿到 N 条，
  或「不通 + 原因」；不设数量下限。扫描本身由 growth 的全量 tick 完成，这里负责把五路结论整理出来盖戳。
- 闸三「采访完成」：不写死在状态文件里，每次由 brain.initialized 现算（采访认的就是它），不做第二份事实源。

「完成」= 每道闸的每一项都有结论，不是每一项都成功——会员机器上可能真没装微信、真没素材，
如实记下就算有结论；装不上、扫不通的下次 `install.py setup` 会重试。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import atomic, brain, dependencies, growth

STATE_FILE = Path(".mmb") / "setup.json"

# 闸一管的三样依赖、闸二管的五路扫描：顺序就是展示顺序。
DEPENDENCIES = ("lark-cli", "wx-cli", "ffmpeg")
ROUTES = ("电脑文档", "飞书", "微信", "素材文件夹", "对话历史")

# growth 的「来源检查」里三路外部来源的键名，对应到五路里的哪一路。
EXTERNAL_ROUTES = {"电脑": "电脑文档", "飞书": "飞书", "微信": "微信"}
# 五路里由 growth 的哪个步骤出结论。
STEP_ROUTES = {"素材文件夹": "scripts", "对话历史": "conversations"}


@dataclass(frozen=True)
class RunReport:
    """装完自动跑（或 install.py setup 重跑）一轮的结果。"""

    ok: bool
    lines: list[str] = field(default_factory=list)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def load(home: Path) -> dict[str, Any]:
    """读状态文件；没有、坏了、形状不对都当作「没走过流程」。"""
    path = home / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(home: Path, state: dict[str, Any]) -> None:
    path = home / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    state["版本"] = 1
    atomic.write(path, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _gate(state: dict[str, Any], name: str) -> dict[str, Any]:
    gates = state.get("闸")
    gate = gates.get(name) if isinstance(gates, dict) else None
    return gate if isinstance(gate, dict) else {}


def _stamped(state: dict[str, Any], name: str) -> bool:
    """这道闸盖没盖戳：状态是「完成」（每一项都有结论，含缺失/不通）。"""
    return _gate(state, name).get("状态") == "完成"


def record_dependencies(home: Path, items: dict[str, dict[str, str]]) -> None:
    """闸一盖戳：每个依赖一条结论（就绪，或缺失+原因）。"""
    state = load(home)
    gates = state.setdefault("闸", {})
    gates["依赖"] = {"状态": "完成", "时间": _now(), "明细": items}
    save(home, state)


def record_scans(home: Path, items: dict[str, dict[str, Any]]) -> None:
    """闸二盖戳：五路每路一条结论（完成+数量，或不通+原因）。"""
    state = load(home)
    gates = state.setdefault("闸", {})
    gates["扫描"] = {"状态": "完成", "时间": _now(), "明细": items}
    save(home, state)


def pending(home: Path) -> list[str]:
    """还没走完的事项，人话；空了就是三道闸都走完了。"""
    state = load(home)
    missing: list[str] = []
    if not _stamped(state, "依赖"):
        missing.append("依赖还没装齐（下一步：运行 install.py setup，它会把缺的依赖装上并真跑探针）")
    if not _stamped(state, "扫描"):
        missing.append("还没做全量扫描（下一步：运行 install.py setup，五路来源每路都会给出结论）")
    if not brain.initialized(home):
        missing.append("采访还没做（下一步：运行 /mmb-caifang，四问问完才算初始化完成）")
    return missing


def complete(home: Path) -> bool:
    return not pending(home)


def postpone(home: Path, quote: str) -> None:
    """会员亲口说「先不弄了」：记下暂缓（带原话），监工拦人前消费掉，放一轮。"""
    state = load(home)
    state["暂缓"] = {"时间": _now(), "原话": " ".join(quote.split())[:200]}
    save(home, state)


def consume_postpone(home: Path) -> bool:
    """有暂缓就消费掉（这轮放行）并返回 True；没有返回 False。只放一轮。

    消费掉的暂缓挪进「上次暂缓」留底——什么时候放的、会员原话是什么，有据可查。
    """
    state = load(home)
    postponement = state.get("暂缓")
    if not postponement:
        return False
    state["暂缓"] = None
    state["上次暂缓"] = postponement
    save(home, state)
    return True


def run_dependency_gate(home: Path) -> dict[str, dict[str, str]]:
    """闸一：三样依赖逐个确认，找不到就装、装完真跑探针；逐项记结论。"""
    results = {
        "lark-cli": dependencies.ensure_lark(home),
        "wx-cli": dependencies.ensure_wx(home),
        "ffmpeg": dependencies.probe_ffmpeg(),
    }
    items = {
        name: {"状态": "就绪" if result.ok else "缺失", "说明": result.detail}
        for name, result in results.items()
    }
    record_dependencies(home, items)
    return items


def _route_from_check(row: Any) -> dict[str, Any]:
    """growth「来源检查」里的一行 → 五路结论的一条。状态 ok 算完成，其余算不通（说明里带原因）。"""
    if not isinstance(row, dict):
        return {"状态": "不通", "说明": "这一轮没有跑这一路，重跑一次 install.py setup 再取结论。", "数量": 0}
    status = str(row.get("状态") or "")
    detail = str(row.get("说明") or "")
    count = row.get("候选")
    if status == "ok":
        return {"状态": "完成", "说明": detail, "数量": count if isinstance(count, int) else 0}
    return {"状态": "不通", "说明": detail or "这一路这次没跑成。", "数量": 0}


def _route_from_step(steps: dict[str, growth.StepResult], name: str) -> dict[str, Any]:
    """growth 报告里的一步 → 五路结论的一条。"""
    result = steps.get(name)
    if result is None:
        return {"状态": "不通", "说明": "这一轮没有跑这一路，重跑一次 install.py setup 再取结论。", "数量": 0}
    if result.status == "failed":
        return {"状态": "不通", "说明": result.summary or "这一路这次没跑成。", "数量": 0}
    return {"状态": "完成", "说明": result.summary, "数量": result.changed}


def run_scan_gate(home: Path, repo: Path) -> dict[str, dict[str, Any]]:
    """闸二：跑 growth 全量 tick 把五路都扫一遍，再把每路结论整理出来盖戳。

    任何一步出错都只记「不通 + 原因」，绝不抛出去——安装不能被扫描拖垮。
    """
    try:
        report = growth.tick(home, repo, trigger="install", mode="full")
        steps = report.steps
    except Exception as error:  # noqa: BLE001 —— 扫描坏了不能拖垮安装：五路全记不通+原因
        detail = f"这次扫描没跑成：{error}"
        items = {name: {"状态": "不通", "说明": detail, "数量": 0} for name in ROUTES}
        record_scans(home, items)
        return items
    checks: dict[str, Any] = {}
    try:
        state = growth.load_state(home)
        raw = state.get("来源检查")
        if isinstance(raw, dict):
            checks = raw
    except Exception:  # noqa: BLE001 —— 状态读不出来就按没跑记，不抛错
        checks = {}
    conclusions: dict[str, dict[str, Any]] = {}
    for source, route in EXTERNAL_ROUTES.items():
        conclusions[route] = _route_from_check(checks.get(source))
    for route, step in STEP_ROUTES.items():
        conclusions[route] = _route_from_step(steps, step)
    record_scans(home, conclusions)
    return conclusions


def _detail(row: dict[str, Any], fallback: str) -> str:
    """明细里的说明：去掉结尾的句号，免得拼成分号列表时「。；」叠在一起。"""
    return str(row.get("说明") or fallback).rstrip("。")


def _dependency_line(gate: dict[str, Any]) -> str:
    details = gate.get("明细")
    if not isinstance(details, dict) or not details:
        return "还没走过"
    parts: list[str] = []
    for name in DEPENDENCIES:
        item = details.get(name)
        if not isinstance(item, dict):
            parts.append(f"{name} 没查到")
            continue
        if item.get("状态") == "就绪":
            parts.append(f"{name} 就绪")
        else:
            parts.append(f"{name} 缺失——{_detail(item, '没装上')}")
    return "；".join(parts)


def _scan_line(gate: dict[str, Any]) -> str:
    details = gate.get("明细")
    if not isinstance(details, dict) or not details:
        return "还没走过"
    parts: list[str] = []
    for name in ROUTES:
        item = details.get(name)
        if not isinstance(item, dict):
            parts.append(f"{name} 没跑到")
            continue
        if item.get("状态") == "完成":
            count = item.get("数量")
            amount = f"（{count} 条）" if isinstance(count, int) else ""
            parts.append(f"{name} 完成{amount}")
        else:
            parts.append(f"{name} 不通——{_detail(item, '没跑成')}")
    return "；".join(parts)


def check_lines(home: Path) -> tuple[list[str], bool]:
    """自检要打印的三道闸真实状态，以及「闸一/闸二连戳都没盖」这个真问题。

    单项缺失/不通照实列出（依赖可能合法装不上、来源可能真没授权），但只影响展示；
    没盖戳才是安装没走完，由调用方决定退出码。闸三没做只是提示，不算安装问题。
    """
    state = load(home)
    dep_gate, scan_gate = _gate(state, "依赖"), _gate(state, "扫描")
    missing = not _stamped(state, "依赖") or not _stamped(state, "扫描")
    interviewed = brain.initialized(home)
    lines = [
        "初始化三道闸：",
        f"  ① 依赖装齐：{_dependency_line(dep_gate)}",
        f"  ② 五路扫描：{_scan_line(scan_gate)}",
    ]
    if interviewed:
        lines.append("  ③ 采访：已完成")
    else:
        lines.append("  ③ 采访：还没做——在你的 AI 软件里运行 /mmb-caifang，四问问完才算初始化完成")
    return lines, missing


def status_line(home: Path) -> str:
    """诊断摘要里的一行：三道闸走到哪了。"""
    left = pending(home)
    if not left:
        return "初始化三道闸：都走完了（依赖装齐、五路扫描有结论、采访已完成）"
    short = [item.split("（")[0] for item in left]
    return "初始化三道闸：还差 " + "；".join(short)


def run(home: Path, repo: Path, *, force: bool = False) -> RunReport:
    """装完当场跑（force 时被 install.py setup 强制重跑）：闸一闸二盖戳，返回给会员看的逐行结论。

    三道闸都已有结论且不是强制时：闸二不重扫（git pull 自动同步不反复扫），闸一照常用探针快速复核。
    """
    lines: list[str] = []
    state = load(home)
    try:
        deps = run_dependency_gate(home)
        for name in DEPENDENCIES:
            item = deps.get(name, {"状态": "缺失", "说明": "这次没查到。"})
            mark = "就绪" if item["状态"] == "就绪" else f"缺失——{item['说明']}"
            lines.append(f"依赖 {name}：{mark}")
    except Exception as error:  # noqa: BLE001 —— 依赖闸坏了也要继续扫描闸，不拖垮安装
        lines.append(f"依赖检查这次没跑成：{error}")
    if force or not _stamped(state, "扫描"):
        scans = run_scan_gate(home, repo)
        for name in ROUTES:
            item = scans.get(name, {"状态": "不通", "说明": "这次没跑到。", "数量": 0})
            if item["状态"] == "完成":
                lines.append(f"扫描 {name}：{item['说明']}")
            else:
                lines.append(f"扫描 {name}：不通——{item['说明']}")
    else:
        lines.append("扫描：上次已有五路结论，这次不重复扫（想重扫可运行 install.py setup）。")
    left = pending(home)
    if left:
        lines.append("初始化还没走完：" + "；".join(left))
    return RunReport(ok=True, lines=lines)
