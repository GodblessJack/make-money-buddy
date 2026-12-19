"""持续成长：把散落在电脑里的已有内容，一轮一轮补进 MMB。

这个模块只做三件事：

1. 决定这一轮该跑哪些补齐动作，避免每次对话都把整个硬盘从头扫一遍；
2. 把已有能力接成一条可重复运行的流水线（Codex 作品、逐字稿、对标、对话线索、
   本体材料、洞察与知识关系）；
3. 把每轮结果、还没补上的东西和需要处理的工作单留在本机，供工作台和下一次
   Agent 会话接手。

安装、AI 会话和工作台只会唤起同一个入口；真正的扫描由这里统一加锁、记账、
去重。网络适配器、飞书和微信的读取权限仍由各自工具负责，这里不会绕过授权。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import atomic, benchmark_import, brain, caifang, codeximport, dongcha, external_discovery, intake, knowledge, privacy_audit, scriptimport, xiangmu
from .links import reason

STATE_VERSION = 1
STATE_FILE = Path(".mmb") / "growth" / "state.json"
CONNECTIONS_FILE = Path(".mmb") / "growth" / "connections.json"
CODEX_SOURCES_FILE = Path(".mmb") / "growth" / "codex_sources.json"
CONVERSATIONS_FILE = Path(".mmb") / "growth" / "codex_conversations.json"
LOCK_FILE = Path(".mmb") / "growth" / "run.lock"

MAX_HISTORY = 30
MAX_JOBS = 200
LOCK_STALE_SECONDS = 6 * 60 * 60
EXTERNAL_FILTER_VERSION = 4
MAX_NEW_CANDIDATES = 12

# 每一步的节奏。第一次安装不看这些间隔，八步全跑；以后只在到期时重跑。
STEP_INTERVALS: dict[str, int] = {
    "projects": 6 * 60 * 60,
    "conversations": 15 * 60,
    "scripts": 12 * 60 * 60,
    "benchmarks": 12 * 60 * 60,
    "profile": 60 * 60,
    "insights": 60 * 60,
    "connections": 15 * 60,
    "external": 6 * 60 * 60,
    "privacy": 6 * 60 * 60,
    "feishu": 12 * 60 * 60,
    "knowledge": 15 * 60,
}

STEP_LABELS: dict[str, str] = {
    "projects": "本地作品进入项目库",
    "conversations": "Agent 对话补到对应项目",
    "scripts": "已有逐字稿进入创作台",
    "benchmarks": "已有对标拆解进入对标库",
    "profile": "从相关材料补本体",
    "insights": "整理事实、洞察与来源",
    "connections": "检查已授权的新资料",
    "external": "只读检查电脑、飞书、微信和链接",
    "privacy": "回查并清除大脑里的敏感内容",
    "feishu": "重读已经取回的飞书资料",
    "knowledge": "补齐知识与关系",
}

STEP_ORDER: tuple[str, ...] = tuple(STEP_INTERVALS)

TEXT_SUFFIXES = frozenset({".md", ".markdown", ".txt", ".srt", ".vtt", ".csv", ".tsv"})
SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        "Library",
        "AppData",
        "dist",
        "build",
        "coverage",
        ".next",
        ".cache",
        "site-packages",
    }
)

CONTENT_WORDS = re.compile(
    r"口播|逐字稿|文案|脚本|选题|对标|拆解|剪辑|剪口误|配音|封面|海报|动画|动效|"
    r"成片|视频号|抖音|小红书|公众号|自媒体|获客|成交|私域|知识付费|课程|"
    r"定位报告|账号定位|发布文案|提词器|素材库|OpenFilm|HyperFrames|"
    r"口播剪辑",
    re.IGNORECASE,
)
MMB_WORK_WORDS = re.compile(r"工作台|大脑|本体|创作台|星图|知识图谱|成长", re.IGNORECASE)
MMB_NAME = re.compile(r"MMB|Make\s*Money\s*Buddy", re.IGNORECASE)

SYSTEM_TEXT_PREFIXES = (
    "<environment_context",
    "# AGENTS.md",
    "<INSTRUCTIONS",
    "<skills_instructions",
    "<permissions instructions",
    "<skill>",
    "<in-app-browser-context",
    "This block is automatically supplied",
)


class GrowthError(Exception):
    """持续成长的一次操作没有做成；消息可直接给维护者看。"""


@dataclass
class StepResult:
    status: str  # ok / skipped / failed
    summary: str
    changed: int = 0
    details: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PassReport:
    ran: bool
    trigger: str
    mode: str
    revision: int
    steps: dict[str, StepResult]
    total_changes: int
    skipped_reason: str = ""

    @property
    def ok(self) -> bool:
        return not any(step.status == "failed" for step in self.steps.values())

    def summary(self) -> str:
        if not self.ran:
            return self.skipped_reason or "这一轮还没到时间，先不重复扫描。"
        changed = [STEP_LABELS.get(name, name) for name, result in self.steps.items() if result.changed]
        failed = [name for name, result in self.steps.items() if result.status == "failed"]
        if not self.steps:
            return "这一轮没有到期需要补的项目。"
        head = f"本轮补齐 {self.total_changes} 处"
        if changed:
            head += "：" + "、".join(changed[:4])
            if len(changed) > 4:
                head += f" 等 {len(changed)} 项"
        if failed:
            head += f"；{len(failed)} 项没做成，已记下原因"
        return head + "。"


def _now_epoch() -> float:
    return time.time()


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _blank_state() -> dict[str, Any]:
    return {
        "版本": STATE_VERSION,
        "修订": 0,
        "运行状态": "idle",
        "当前步骤": "",
        "运行中开始": "",
        "本轮计划": [],
        "创建时间": _now_text(),
        "最近开始": "",
        "最近完成": "",
        "最近触发": "",
        "最近结果": "",
        "步骤": {},
        "历史": [],
        "工作单": [],
        "待确认": [],
        "统计": {},
        "会话签名": {},
        "连接签名": {},
        "会话策略版本": 0,
        "来源检查": {},
        "外部筛选版本": 0,
        "未连接": [
            {
                "名称": "飞书群与文档",
                "状态": "需要授权",
                "说明": "连接 lark CLI 并明确允许读取的范围后才会扫描；不会自动读取私聊。",
            },
            {
                "名称": "微信群聊",
                "状态": "需要连接",
                "说明": "只读取你授权的导出目录或连接器；闲聊和私聊不进入大脑。",
            },
        ],
    }


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic.write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def load_state(home: Path) -> dict[str, Any]:
    data = _read_json(home / STATE_FILE, {})
    if not data:
        return _blank_state()
    base = _blank_state()
    for key, value in data.items():
        if key in base and type(value) is type(base[key]):
            base[key] = value
    if not isinstance(base.get("步骤"), dict):
        base["步骤"] = {}
    if not isinstance(base.get("历史"), list):
        base["历史"] = []
    if not isinstance(base.get("工作单"), list):
        base["工作单"] = []
    if not isinstance(base.get("待确认"), list):
        base["待确认"] = []
    if not isinstance(base.get("来源检查"), dict):
        base["来源检查"] = {}
    return base


def save_state(home: Path, state: Mapping[str, Any]) -> None:
    _write_json(home / STATE_FILE, dict(state))


def record_agent_round(home: Path, summary: str, *, changed: int = 0) -> dict[str, Any]:
    """由 /mmb-zhangnaozi 在 Agent 对话整理完成后写入一次可查看的结果。

    这里只记录结果，不触发扫描，也不改变正式记忆。
    """
    clean_summary = " ".join(str(summary or "").split()) or "已在 Agent 对话中完成一轮整理。"
    state = load_state(home)
    now = _now_text()
    steps_value = state.get("步骤")
    steps: dict[str, Any] = steps_value if isinstance(steps_value, dict) else {}
    state["步骤"] = steps
    previous_value = steps.get("insights")
    previous: dict[str, Any] = previous_value if isinstance(previous_value, dict) else {}
    history_value = previous.get("历史")
    history: list[Any] = list(history_value) if isinstance(history_value, list) else []
    history.insert(0, {"开始": now, "完成": now, "结果": clean_summary, "状态": "ok", "变化": max(0, int(changed))})
    steps["insights"] = {
        "状态": "ok",
        "说明": clean_summary,
        "变化": max(0, int(changed)),
        "完成时间戳": _now_epoch(),
        "最近完成": now,
        "历史": history[:8],
    }
    state["修订"] = int(state.get("修订") or 0) + 1
    state["最近完成"] = now
    state["最近结果"] = clean_summary
    state["统计"] = snapshot(home)
    state["运行状态"] = "idle"
    state["当前步骤"] = ""
    state["运行中开始"] = ""
    state["本轮计划"] = []
    entries = state.setdefault("历史", [])
    entries.insert(0, {"时间": now, "触发": "Agent 对话", "方式": "mmb-zhangnaozi", "变化": max(0, int(changed)), "摘要": clean_summary, "用时秒": 0})
    del entries[MAX_HISTORY:]
    save_state(home, state)
    return {"ok": True, "time": now, "summary": clean_summary, "changed": max(0, int(changed))}


def _lock_alive(home: Path) -> bool:
    path = home / LOCK_FILE
    try:
        age = time.time() - path.stat().st_mtime
        info = json.loads(path.read_text(encoding="utf-8"))
        pid = int(info.get("pid", -1))
    except (OSError, ValueError, TypeError):
        return False
    return age < LOCK_STALE_SECONDS and _pid_alive(pid)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _acquire_lock(home: Path) -> bool:
    path = home / LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
                info = json.loads(path.read_text(encoding="utf-8"))
                pid = int(info.get("pid", -1))
            except (OSError, ValueError):
                age, pid = LOCK_STALE_SECONDS + 1, -1
            if age < LOCK_STALE_SECONDS and _pid_alive(pid):
                return False
            try:
                path.unlink()
            except OSError:
                return False
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"pid": os.getpid(), "开始": _now_text()}, stream, ensure_ascii=False)
        return True
    return False


def _release_lock(home: Path) -> None:
    try:
        (home / LOCK_FILE).unlink()
    except OSError:
        pass


def _due(state: Mapping[str, Any], step: str, full: bool, now: float) -> bool:
    if full or int(state.get("修订") or 0) == 0:
        return True
    row = state.get("步骤", {}).get(step, {})
    try:
        finished = float(row.get("完成时间戳") or 0)
    except (TypeError, ValueError):
        finished = 0
    # 外部工具忙、网络暂时不可用时不要等一整个周期；十五分钟后再试。
    interval = (
        15 * 60
        if row.get("状态") == "failed"
        else STEP_INTERVALS.get(step, 6 * 60 * 60)
    )
    return now - finished >= interval


def _page_count(path: Path, pattern: str = "*.md") -> int:
    try:
        return sum(1 for item in path.glob(pattern) if item.is_file())
    except OSError:
        return 0


def snapshot(home: Path) -> dict[str, int]:
    """工作台展示的真实现状；读不到的部分按 0，不让总览整页失败。"""
    root = brain.folder(home)
    try:
        projects = len(xiangmu.find(home))
    except Exception:  # noqa: BLE001
        projects = 0
    try:
        graph = knowledge.load_graph(home)
        nodes, relations = len(graph.nodes), sum(1 for item in graph.relations if item.active)
    except Exception:  # noqa: BLE001
        nodes = relations = 0
    try:
        gaps = len(caifang.missing_gaps(home))
    except Exception:  # noqa: BLE001
        gaps = 0
    return {
        "项目": projects,
        "逐字稿": _page_count(root / "zhuizigao"),
        "对标记录": _page_count(root / "duibiao"),
        "洞察": _page_count(root / "dongcha"),
        "资料": _page_count(root / "ziliao"),
        "知识节点": nodes,
        "知识关系": relations,
        "本体缺口": gaps,
    }


def _step_projects(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    del repo, state
    roots = [item for item in (home / "Documents" / "ChatGPT", home / "Documents" / "Codex") if item.is_dir()]
    if not roots:
        return StepResult("skipped", "这台电脑上没有找到 ChatGPT 或 Codex 的本地项目目录。", 0)
    report = codeximport.import_codex(home, roots)
    changed = sum(1 for row in report.records if row.action in ("created", "updated"))
    return StepResult("ok", report.summary(), changed, [row.title for row in report.records[:8]])


def _title_from_index(path: Path) -> dict[str, str]:
    names: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return names
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("id"), str) and isinstance(row.get("thread_name"), str):
            names[row["id"]] = row["thread_name"].strip()
    return names


def _message_text(payload: Mapping[str, Any]) -> str:
    content = payload.get("content")
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            parts.append(item["text"])
    return "\n".join(parts).strip()


def _clean_user_message(text: str) -> str:
    text = text.strip()
    if len(text) < 4 or any(text.startswith(prefix) for prefix in SYSTEM_TEXT_PREFIXES):
        return ""
    # 技能展开、记忆提示和大段模板不是会员自己说的，不往项目页里搬。
    if text.startswith("---\nname:") or "Base directory for this skill" in text:
        return ""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"<[^>]{1,80}>", " ", text)
    text = " ".join(text.split())
    # 真实对话可能夹着账号、手机号或私人生活；落进项目资料前整句剔除。
    return intake.redact_for_storage(text)[:360].rstrip()


def _parse_session(path: Path, names: Mapping[str, str]) -> dict[str, Any] | None:
    cwd, session_id, stamp = "", "", ""
    title = ""
    candidates: list[str] = []
    try:
        stream = path.open("r", encoding="utf-8", errors="replace")
    except OSError:
        return None
    with stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            payload_value = row.get("payload")
            payload: dict[str, Any] = payload_value if isinstance(payload_value, dict) else {}
            kind = row.get("type")
            ptype = payload.get("type")
            if kind == "session_meta":
                cwd = str(payload.get("cwd") or cwd)
                session_id = str(payload.get("id") or payload.get("session_id") or session_id)
                stamp = str(payload.get("timestamp") or row.get("timestamp") or stamp)
            elif kind == "response_item" and ptype == "message" and payload.get("role") == "user":
                text = _clean_user_message(_message_text(payload))
                if text:
                    candidates.append(text)
            elif kind == "event_msg" and ptype == "user_message" and isinstance(payload.get("message"), str):
                text = _clean_user_message(payload["message"])
                if text:
                    candidates.append(text)
    workbench = "makemoneybuddy" in cwd.casefold() or "make-money-buddy" in cwd.casefold()
    messages = [
        text
        for text in candidates
        if CONTENT_WORDS.search(text) or (workbench and (MMB_WORK_WORDS.search(text) or MMB_NAME.search(text)))
    ]
    if not messages:
        return None
    session_id = session_id or path.stem[-36:]
    stamp = stamp or datetime.fromtimestamp(path.stat().st_mtime).isoformat()
    title = names.get(session_id, "") or next((item[:36] for item in messages if item), session_id)
    # 重复粘贴和展开的同一句话只记一次。
    unique = list(dict.fromkeys(messages))
    return {
        "会话": session_id,
        "标题": title,
        "目录": cwd,
        "日期": stamp[:10],
        "消息": unique[:12],
        "签名": f"{path.stat().st_size}:{path.stat().st_mtime_ns}",
    }


def _project_source_map(home: Path) -> list[dict[str, Any]]:
    data = _read_json(home / CODEX_SOURCES_FILE, {})
    rows: list[dict[str, Any]] = []
    projects = data.get("项目") if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        return rows
    for serial, item in projects.items():
        if not isinstance(item, dict) or not isinstance(item.get("目录"), list):
            continue
        sources = [Path(str(path)).expanduser() for path in item["目录"] if str(path).strip()]
        rows.append({"编号": str(serial), "标题": str(item.get("标题") or serial), "目录": sources})
    return rows


def _overlap_score(left: str, right: str) -> int:
    """按相邻两字的重合数判断标题像不像；比整词一致更适合中文长短标题。"""
    def pairs(value: str) -> set[str]:
        clean = re.sub(r"[^\w\u4e00-\u9fff]+", "", value.casefold())
        return {clean[index : index + 2] for index in range(max(0, len(clean) - 1))}

    return len(pairs(left) & pairs(right))


def _project_for_cwd(map_rows: Sequence[dict[str, Any]], cwd: Path, title: str) -> dict[str, Any] | None:
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    try:
        resolved = cwd.resolve()
    except OSError:
        resolved = cwd
    for row in map_rows:
        best = -1
        for source in row["目录"]:
            try:
                source_resolved = source.resolve()
                try:
                    resolved.relative_to(source_resolved)
                    best = max(best, len(source_resolved.parts))
                except ValueError:
                    # 对话可能在父目录里开（例如口播大目录），而作品在它的子目录里。
                    # 只有标题也对得上时才选这个作品，避免把所有大目录的对话随便挂到第一个项目。
                    source_resolved.relative_to(resolved)
                    overlap = _overlap_score(title, row["标题"])
                    if overlap >= 2:
                        candidates.append((0, overlap, row))
            except (OSError, ValueError):
                continue
        if best >= 0:
            overlap = _overlap_score(title, row["标题"])
            candidates.append((best, overlap, row))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2] if candidates else None


def _conversation_project(home: Path, cwd: Path, title: str) -> dict[str, Any] | None:
    """父目录对话没有对上具体作品时，按工作目录建一个稳定的主题项目。"""
    try:
        resolved = cwd.resolve()
        allowed = [home.resolve() / "Documents" / "ChatGPT", home.resolve() / "Documents" / "Codex"]
        if not any(resolved == root or resolved.is_relative_to(root) for root in allowed):
            return None
    except (OSError, ValueError):
        return None
    for project in xiangmu.find(home):
        if brain.read_field(project.path, "对话工作区") == str(resolved):
            generated_title = f"{resolved.name} 项目"
            if project.title == generated_title and title and title not in ("Acknowledge greeting", "New chat"):
                wanted = intake.safe_title(title, 34)
                try:
                    text = brain.set_field(project.path.read_text(encoding="utf-8"), "标题", wanted)
                    text = re.sub(r"^# .+$", f"# {wanted}", text, count=1, flags=re.M)
                    brain.write(project.path, text)
                    project = xiangmu.page(home, project.serial)
                except (OSError, brain.BrainError):
                    pass
            return {"编号": project.serial, "标题": project.title, "目录": [resolved]}
    known_titles = {
        "MakeMoneyBuddy": "Make Money Buddy 工作台",
        "Koubo": "口播与自媒体创作",
    }
    label = known_titles.get(resolved.name, intake.safe_title(title, 34) or f"{resolved.name} 项目")
    project = xiangmu.new(home, label, stage="制作", tags=["对话归档"])
    try:
        text = project.path.read_text(encoding="utf-8")
        text = brain.set_field(text, "对话工作区", str(resolved))
        brain.write(project.path, text)
    except (OSError, brain.BrainError):
        pass
    return {"编号": project.serial, "标题": project.title, "目录": [resolved]}


def _conversation_page(home: Path, serial: str, title: str, sessions: Sequence[dict[str, Any]]) -> tuple[Path, bool]:
    title = intake.safe_title(title)
    root = brain.folder(home) / "ziliao"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"Codex对话-{serial}.md"
    digest_src = json.dumps(sessions, ensure_ascii=False, sort_keys=True).encode("utf-8")
    digest = hashlib.sha256(digest_src).hexdigest()[:16]
    if path.is_file() and brain.read_field(path, "成长生成") != "Codex 对话索引":
        path = root / f"Codex对话-{serial}-{digest[:6]}.md"
    old = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    if brain.read_field(path, "内容指纹") == digest:
        return path, False
    body_lines = [
        f"# Codex 对话：{title}",
        "",
        "这是「长脑子」从本机 Agent 对话里整理出的项目线索。只留下和内容创作、账号经营或 MMB 有关的会员要求；工具输出、系统上下文和闲聊没有搬进来。",
        "",
        "## 这个项目聊过什么",
        "",
    ]
    for session in sorted(sessions, key=lambda row: str(row.get("日期") or ""), reverse=True)[:30]:
        body_lines.append(f"### {session.get('日期') or '日期未记'} · {session.get('标题') or '未命名对话'}")
        for message in session.get("消息", [])[:8]:
            body_lines.append(f"- {message}")
        body_lines.append("")
    new_truth = "\n".join(body_lines).rstrip() + "\n"
    fields: dict[str, str | Sequence[str]] = {
        "type": "concept",
        "title": f"Codex 对话：{title}",
        "页面": "资料",
        "来源": "Codex 对话",
        "标题": f"Codex 对话：{title}",
        "取回日期": brain.today(),
        "项目": serial,
        "成长生成": "Codex 对话索引",
        "内容指纹": digest,
    }
    timeline = "## 时间线\n\n- 长脑子：从 Agent 对话里整理出这个项目的需求线索。\n"
    if old:
        marker = old.rfind("## 时间线")
        if marker >= 0:
            timeline = old[marker:].rstrip() + "\n- 长脑子：补入了新的 Agent 对话线索。\n"
    text = brain.frontmatter(fields) + "\n\n" + new_truth + "\n" + timeline
    brain.write(path, text)
    return path, True


def _step_conversations(home: Path, repo: Path, state: dict[str, Any]) -> StepResult:
    del repo
    map_rows = _project_source_map(home)
    if not map_rows:
        return StepResult("skipped", "项目库还没有可对应的本地作品目录，这次先不整理对话。", 0)
    sessions_root = home / ".codex" / "sessions"
    if not sessions_root.is_dir():
        return StepResult("skipped", "这台电脑上没有找到 Codex 历史对话。", 0)
    names = _title_from_index(home / ".codex" / "session_index.jsonl")
    cache = _read_json(home / CONVERSATIONS_FILE, {})
    cache_rows = cache.get("会话") if isinstance(cache, dict) else None
    records: dict[str, Any] = cache_rows if isinstance(cache_rows, dict) else {}
    signatures_value = state.get("会话签名")
    signatures: dict[str, Any] = signatures_value if isinstance(signatures_value, dict) else {}
    if state.get("会话策略版本") != 5:
        # 规则升级后重新判断旧对话；记录和页面仍按会话编号去重，不会复制。
        signatures = {}
        records = {}
        state["会话策略版本"] = 5
    parsed_new = 0
    changed_sessions = 0
    for path in sessions_root.rglob("*.jsonl"):
        try:
            stat = path.stat()
        except OSError:
            continue
        signature = f"{stat.st_size}:{stat.st_mtime_ns}"
        key = path.as_posix()
        if signatures.get(key) == signature:
            continue
        parsed_new += 1
        parsed = _parse_session(path, names)
        if parsed is None:
            signatures[key] = signature
            continue
        project = _project_for_cwd(map_rows, Path(parsed["目录"]), parsed["标题"]) if parsed["目录"] else None
        if project is None and parsed["目录"]:
            project = _conversation_project(home, Path(parsed["目录"]), parsed["标题"])
        if project is not None:
            parsed["项目"] = project["编号"]
            parsed["项目标题"] = project["标题"]
            records[parsed["会话"]] = parsed
            signatures[key] = signature
            changed_sessions += 1
        else:
            signatures[key] = signature
    # state 是调用者传进来的字典，能直接带出本轮新签名。
    state["会话签名"] = signatures
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in records.values():
        if isinstance(row, dict) and row.get("项目"):
            grouped[str(row["项目"])].append(row)
    written = 0
    titles: list[str] = []
    for serial, grouped_rows in grouped.items():
        title = str(grouped_rows[0].get("项目标题") or serial)
        path, did_write = _conversation_page(home, serial, title, grouped_rows)
        if did_write:
            written += 1
            titles.append(title)
            found_project = next((row for row in xiangmu.find(home) if row.serial == serial), None)
            if found_project is not None:
                try:
                    xiangmu.attach(home, found_project, brain_page=path)
                except Exception:  # noqa: BLE001 —— 页面已经写成，项目时间线下次再补
                    pass
    # 规则变严后，清掉以前由对话自动建、现在已没有相关对话的项目。只碰带「对话归档」
    # 且由本引擎生成的项目和资料页，不碰会员自己建的项目或改过的其它大脑页。
    active = set(grouped)
    for project_item in xiangmu.find(home):
        if project_item.serial in active or not brain.read_field(project_item.path, "对话工作区"):
            continue
        if "对话归档" not in project_item.tags:
            continue
        for page in (brain.folder(home) / "ziliao").glob(f"Codex对话-{project_item.serial}*.md"):
            if brain.read_field(page, "成长生成") == "Codex 对话索引" and brain.read_field(page, "项目") == project_item.serial:
                try:
                    page.unlink()
                except OSError:
                    pass
        try:
            project_item.path.unlink()
        except OSError:
            pass
    if changed_sessions or not (home / CONVERSATIONS_FILE).is_file():
        _write_json(home / CONVERSATIONS_FILE, {"版本": 1, "更新": _now_text(), "会话": records})
    if written:
        return StepResult("ok", f"从 {changed_sessions} 段新对话里补了 {written} 个项目档案。", written, titles)
    if parsed_new:
        return StepResult("ok", f"看了 {parsed_new} 段新对话，没有发现需要补进项目的线索。", 0)
    return StepResult("ok", "Codex 对话没有新变化。", 0)


def _step_scripts(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    del state
    report = scriptimport.import_existing(home, home, repo)
    return StepResult("ok", report.summary(), len(report.imported), [row.title for row in report.imported[:8]])


def _step_benchmarks(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    del state
    report = benchmark_import.import_existing(home, home, repo)
    return StepResult("ok", report.summary(), len(report.imported), [row.title for row in report.imported[:8]])


def _connected_sources(home: Path) -> list[dict[str, str]]:
    data = _read_json(home / CONNECTIONS_FILE, {})
    rows = data.get("来源") if isinstance(data, dict) else None
    return [dict(row) for row in rows if isinstance(row, dict) and row.get("路径")] if isinstance(rows, list) else []


def _text_of(path: Path, limit: int = 12000) -> str:
    try:
        if path.stat().st_size > 4_000_000:
            return ""
    except OSError:
        return ""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        try:
            return scriptimport._docx_text(path)[:limit]  # noqa: SLF001 —— 复用同一个标准库解析，避免两套口径
        except Exception:  # noqa: BLE001
            return ""
    if suffix not in TEXT_SUFFIXES:
        return ""
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")[:limit]
    except OSError:
        return ""


def _profile_roots(home: Path) -> list[Path]:
    roots = [
        home / ".mmb" / "growth" / "inbox" / "资料",
        home / "Documents" / "ChatGPT",
        home / "Documents" / "Codex",
    ]
    for item in _connected_sources(home):
        if str(item.get("类型") or "") in ("资料", "文档", "文件"):
            roots.append(Path(str(item["路径"])).expanduser())
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        try:
            key = str(root.resolve())
        except OSError:
            key = str(root)
        if key not in seen and root.is_dir():
            seen.add(key)
            unique.append(root)
    return unique


def _step_profile(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    del repo, state
    missing = {name for name, _, _ in caifang.missing_gaps(home)}
    if not missing:
        return StepResult("ok", "本体当前没有核心缺口。", 0)
    written: list[str] = []
    inspected = 0
    for root in _profile_roots(home):
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack and inspected < 160 and len(written) < 12:
            folder, depth = stack.pop()
            try:
                entries = sorted(os.scandir(folder), key=lambda entry: entry.name.lower())
            except OSError:
                continue
            for entry in entries:
                if entry.name.startswith(".") or entry.name in SKIP_DIRS:
                    continue
                path = Path(entry.path)
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < 6:
                            stack.append((path, depth + 1))
                        continue
                except OSError:
                    continue
                if path.suffix.lower() not in TEXT_SUFFIXES | {".docx"}:
                    continue
                inspected += 1
                text = _text_of(path)
                if not text or not any(word in text for word in ("卖什么", "卖给谁", "语气", "口头禅", "平台上的红线")):
                    continue
                for domain, name, value in caifang.extract_from_text(text):
                    if name not in missing:
                        continue
                    clean_value = intake.redact_for_storage(value)
                    if not clean_value:
                        continue
                    tagged = clean_value if "待确认" in clean_value else f"{clean_value}（待确认，来自材料）"
                    try:
                        brain.correct(home, domain, name, tagged, note="长脑子：先读材料")
                    except brain.BrainError:
                        continue
                    missing.discard(name)
                    written.append(name)
                if inspected >= 160 or len(written) >= 12:
                    break
    if written:
        return StepResult("ok", f"从相关材料里先补了 {len(written)} 个本体项，均标为待确认。", len(written), written)
    return StepResult("ok", f"看了 {inspected} 份相关材料，没有发现可以直接补进本体的内容。", 0)


def _step_insights(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    del repo, state
    from . import source_candidates

    report = source_candidates.scan_and_store(home, home / ".mmb" / "candidates" / "history.json")
    changed = report.new + report.updated
    return StepResult("ok", f"只更新了候选库：新增 {report.new} 条、更新 {report.updated} 条；正式事实和洞察留给 Agent 在对话里整理。", changed)


def _job_id(kind: str, source: str) -> str:
    return "g" + hashlib.sha1(f"{kind}:{source}".encode("utf-8")).hexdigest()[:10]


def _add_job(state: dict[str, Any], *, kind: str, title: str, source: str, instruction: str, label: str) -> bool:
    jobs = state.setdefault("工作单", [])
    assert isinstance(jobs, list)
    ident = _job_id(kind, source)
    if any(isinstance(item, dict) and item.get("编号") == ident and item.get("状态") == "待处理" for item in jobs):
        return False
    jobs.insert(
        0,
        {
            "编号": ident,
            "类型": kind,
            "标题": title,
            "来源": label,
            "路径": source,
            "说明": instruction,
            "状态": "待处理",
            "创建": _now_text(),
        },
    )
    del jobs[MAX_JOBS:]
    return True


def _step_connections(home: Path, repo: Path, state: dict[str, Any]) -> StepResult:
    del repo
    created = 0
    signatures_value = state.get("连接签名")
    signatures: dict[str, Any] = signatures_value if isinstance(signatures_value, dict) else {}
    for source in _connected_sources(home):
        root = Path(str(source["路径"])).expanduser()
        if not root.is_dir():
            continue
        kind = str(source.get("类型") or "文件")
        label = str(source.get("名称") or root.name)
        for path in sorted(root.rglob("*")):
            # 排除项只比对连接文件夹内部的相对路径：Windows 临时目录在 AppData 下，
            # 照绝对路径比对会把整个授权文件夹漏掉。
            relative = path.relative_to(root).parts
            if any(part.startswith(".") or part in SKIP_DIRS for part in relative):
                continue
            if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES | {".docx", ".pdf"}:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            signature = f"{stat.st_size}:{stat.st_mtime_ns}"
            key = path.as_posix()
            if signatures.get(key) == signature:
                continue
            signatures[key] = signature
            if kind in ("资料", "文档", "文件"):
                instruction = "只提取与会员本人、生意、账号定位和表达有关且有原文依据的内容，写进对应本体或资料页。"
            else:
                instruction = "按已授权的范围读取这份资料；只留下与 AI、自媒体、获客、成交、交付和 MMB 有关的方法、判断与案例。闲聊、私聊和个人隐私一律不导入。"
            if _add_job(state, kind=kind, title=f"整理 {label} 里的新内容", source=str(path), instruction=instruction, label=label):
                created += 1
    state["连接签名"] = signatures
    if created:
        return StepResult("ok", f"发现 {created} 份已授权的新资料，已交给下一次会话整理。", created)
    return StepResult("ok", "已授权来源没有新变化。", 0)


def _step_external(home: Path, repo: Path, state: dict[str, Any]) -> StepResult:
    """只读检查电脑、飞书、微信与其中链接；新增结果只进入「待你确认」。"""
    del repo
    checks: dict[str, Any] = {}
    incoming: list[dict[str, Any]] = []
    for label, scan in (
        ("电脑", external_discovery.scan_computer),
        ("飞书", external_discovery.scan_feishu),
        ("微信", external_discovery.scan_wechat),
    ):
        try:
            found = scan(home)
        except Exception as error:  # noqa: BLE001 —— 一个来源没授权/出问题，另外两个照常分析
            found = external_discovery.Discovery(label, "error", f"这次没有完成：{error}")
        checks[label] = {
            "状态": found.status,
            "说明": found.detail,
            "候选": len(found.candidates),
            "检查时间": _now_text(),
        }
        incoming.extend(found.candidates)
    state["来源检查"] = checks
    existing_value = state.get("待确认")
    existing: list[Any] = existing_value if isinstance(existing_value, list) else []
    if state.get("外部筛选版本") != EXTERNAL_FILTER_VERSION:
        # 旧规则的候选可能只按单个泛词命中；升级后先清掉摘要，再用严格口径重做。
        for item in existing:
            if isinstance(item, dict) and item.get("状态") in ("待确认", "待读取"):
                item["状态"] = "已按新隐私规则清除"
                item["摘要"] = ""
                item["内容"] = ""
                item["链接"] = []
        state["外部筛选版本"] = EXTERNAL_FILTER_VERSION
    # 已按旧规则清除的空壳不必永久占位，更不能挡住新规则下同一来源重新成为候选。
    existing = [
        item
        for item in existing
        if not (isinstance(item, dict) and item.get("状态") in ("已按新隐私规则清除", "已替换"))
    ]
    by_id = {str(item.get("编号")): item for item in existing if isinstance(item, dict)}
    seen_content = {
        _candidate_key(item)
        for item in existing
        if isinstance(item, dict) and item.get("状态") not in ("已按新隐私规则清除", "已忽略")
    }
    incoming.sort(
        key=lambda item: (
            0 if intake.DIRECT_PROJECT.search(f"{item.get('标题')} {item.get('摘要')} {item.get('内容')}") else 1,
            len(str(item.get("摘要") or "")),
        )
    )
    added: list[dict[str, Any]] = []
    for item in incoming:
        if len(added) >= MAX_NEW_CANDIDATES:
            break
        ident = str(item.get("编号") or "")
        key = _candidate_key(item)
        if not ident or ident in by_id or key in seen_content:
            continue
        existing.insert(0, item)
        by_id[ident] = item
        seen_content.add(key)
        added.append(item)
    del existing[100:]
    state["待确认"] = existing
    notes = "；".join(f"{name}{value.get('说明')}" for name, value in checks.items())
    details = [str(item.get("标题") or "") for item in added[:8]]
    return StepResult("ok", f"新增 {len(added)} 个待确认候选。{notes}", len(added), details)


def _candidate_key(item: Mapping[str, Any]) -> str:
    text = f"{item.get('摘要') or ''}\n{item.get('内容') or ''}".strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16] if text else ""


def _step_knowledge(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    del repo, state
    pruned = knowledge.prune_missing(home)
    report = knowledge.backfill(home, notify=False)
    changed = pruned + report.created_nodes + report.created_relations
    tail = f"，清掉 {pruned} 条指向已移走页面的旧关系" if pruned else ""
    return StepResult(
        "ok",
        f"补了 {report.created_nodes} 个知识节点和 {report.created_relations} 条有关系{tail}。",
        changed,
    )


def _step_privacy(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    del repo, state
    report = privacy_audit.audit(home, apply=True)
    previews, preview_files = privacy_audit.audit_deliverables(home, apply=True)
    changed = report.sanitized + report.raw_chats_removed + previews
    if report.remaining:
        return StepResult(
            "failed",
            f"回查 {report.checked} 页，处理 {changed} 处后仍有 {report.remaining} 页需要重试。",
            changed,
            [*report.files[:12], *preview_files[:6]],
        )
    return StepResult(
        "ok",
        f"回查 {report.checked} 页；清理 {report.sanitized + previews} 页个人信息，移除 {report.raw_chats_removed} 页原始聊天归档。",
        changed,
        [*report.files[:12], *preview_files[:6]],
    )


def _step_feishu(home: Path, repo: Path, state: Mapping[str, Any]) -> StepResult:
    """已经获准取回的飞书文档按原链接刷新；不自行搜索新群，也不碰私聊。"""
    del repo, state
    from . import feishu

    report = feishu.sync(home)
    if "还没有读过的飞书资料" in report.head:
        return StepResult("skipped", "大脑里还没有从飞书取回的资料。", 0)
    matched = re.search(r"更新了\s*(\d+)\s*份", report.head)
    changed = int(matched.group(1)) if matched else 0
    return StepResult("ok" if report.ok else "failed", report.head, changed)


STEP_RUNNERS: dict[str, Callable[[Path, Path, dict[str, Any]], StepResult]] = {
    "projects": _step_projects,
    "conversations": _step_conversations,
    "scripts": _step_scripts,
    "benchmarks": _step_benchmarks,
    "profile": _step_profile,
    "insights": _step_insights,
    "connections": _step_connections,
    "external": _step_external,
    "privacy": _step_privacy,
    "feishu": _step_feishu,
    "knowledge": _step_knowledge,
}


def tick(
    home: Path,
    repo: Path,
    *,
    trigger: str = "manual",
    mode: str = "auto",
    only: Sequence[str] | None = None,
) -> PassReport:
    """由 Agent 明确调用的一轮扫描整理；本项目没有后台唤醒入口。"""
    return _tick(home, repo, trigger=trigger, mode=mode, only=only)


def _tick(
    home: Path,
    repo: Path,
    *,
    trigger: str = "manual",
    mode: str = "auto",
    only: Sequence[str] | None = None,
) -> PassReport:
    """跑一轮持续成长。每步独立记账，一个来源失败不会拦住其他来源。"""
    home = home.expanduser()
    repo = repo.expanduser()
    state = load_state(home)
    revision = int(state.get("修订") or 0)
    full = mode == "full"
    now = _now_epoch()
    wanted = tuple(only) if only is not None else tuple(step for step in STEP_ORDER if _due(state, step, full, now))
    if not wanted:
        if state.get("运行状态") != "idle":
            state["运行状态"] = "idle"
            state["当前步骤"] = ""
            state["运行中开始"] = ""
            state["本轮计划"] = []
            save_state(home, state)
        return PassReport(False, trigger, mode, revision, {}, 0, "各项刚扫过，下一轮会按节奏继续。")
    if not _acquire_lock(home):
        return PassReport(False, trigger, mode, revision, {}, 0, "另一轮长脑子正在运行，这次不重复启动。")
    try:
        started_epoch = _now_epoch()
        state = load_state(home)
        state["运行状态"] = "running"
        state["运行中开始"] = _now_text()
        state["当前步骤"] = ""
        state["本轮计划"] = [STEP_LABELS.get(name, name) for name in wanted]
        state["最近开始"] = _now_text()
        state["最近触发"] = trigger
        save_state(home, state)
        results: dict[str, StepResult] = {}
        for name in wanted:
            runner = STEP_RUNNERS.get(name)
            if runner is None:
                continue
            started = _now_text()
            state["当前步骤"] = STEP_LABELS.get(name, name)
            save_state(home, state)
            try:
                result = runner(home, repo, state)
            except Exception as error:  # noqa: BLE001 —— 一个来源坏了，也要让其它来源继续补齐
                result = StepResult("failed", f"这次没做成：{reason(error) if isinstance(error, OSError) else error}", 0)
            results[name] = result
            old = state.get("步骤", {}).get(name, {}) if isinstance(state.get("步骤"), dict) else {}
            history = old.get("历史", []) if isinstance(old, dict) and isinstance(old.get("历史"), list) else []
            history.insert(0, {"开始": started, "完成": _now_text(), "结果": result.summary, "状态": result.status, "变化": result.changed})
            state.setdefault("步骤", {})[name] = {
                "状态": result.status,
                "说明": result.summary,
                "变化": result.changed,
                "完成时间戳": _now_epoch(),
                "最近完成": _now_text(),
                "历史": history[:8],
            }
            save_state(home, state)
        state["修订"] = revision + 1
        state["最近完成"] = _now_text()
        total = sum(item.changed for item in results.values())
        report = PassReport(True, trigger, mode, revision + 1, results, total)
        state["最近结果"] = report.summary()
        state["统计"] = snapshot(home)
        state["运行状态"] = "idle"
        state["当前步骤"] = ""
        state["运行中开始"] = ""
        state["本轮计划"] = []
        entry = {
            "时间": state["最近完成"],
            "触发": trigger,
            "方式": mode,
            "变化": total,
            "摘要": state["最近结果"],
            "用时秒": round(_now_epoch() - started_epoch, 2),
        }
        state.setdefault("历史", []).insert(0, entry)
        del state["历史"][MAX_HISTORY:]
        save_state(home, state)
        return report
    finally:
        try:
            unfinished = load_state(home)
            if unfinished.get("运行状态") != "idle":
                unfinished["运行状态"] = "idle"
                unfinished["当前步骤"] = ""
                unfinished["运行中开始"] = ""
                unfinished["本轮计划"] = []
                save_state(home, unfinished)
        except Exception:
            pass
        _release_lock(home)


def pending_jobs(home: Path) -> list[dict[str, Any]]:
    state = load_state(home)
    jobs = state.get("工作单")
    if not isinstance(jobs, list):
        return []
    return [dict(item) for item in jobs if isinstance(item, dict) and item.get("状态") == "待处理"]


def review_candidates(home: Path) -> list[dict[str, Any]]:
    """等会员选择的候选；只含已经清洗过的摘要，不含聊天原文。"""
    state = load_state(home)
    rows = state.get("待确认")
    if not isinstance(rows, list):
        return []
    return [
        dict(item)
        for item in rows
        if isinstance(item, dict) and item.get("状态") in ("待确认", "待读取")
    ]


def confirm_candidates(home: Path, identifiers: Sequence[str]) -> list[str]:
    """把用户选中的安全候选写进大脑资料页；不写原始聊天，只写清洗后的项目句段。"""
    wanted = {str(item).strip() for item in identifiers if str(item).strip()}
    state = load_state(home)
    rows = state.get("待确认")
    if not isinstance(rows, list) or not wanted:
        return []
    saved: list[str] = []
    root = brain.folder(home) / "ziliao"
    root.mkdir(parents=True, exist_ok=True)
    for item in rows:
        if not isinstance(item, dict) or item.get("编号") not in wanted or item.get("状态") != "待确认":
            continue
        safe = intake.redact_for_storage(str(item.get("内容") or ""))
        if not safe:
            item["状态"] = "已剔除"
            item["说明"] = "确认时复验发现没有可安全保存的项目内容。"
            continue
        ident = str(item["编号"])
        title = intake.safe_title(str(item.get("标题") or "项目资料"))
        links = [
            link
            for link in item.get("链接", [])
            if isinstance(link, dict) and intake.safe_url(str(link.get("url") or ""))
        ]
        fields: dict[str, str | Sequence[str]] = {
            "type": "concept",
            "title": title,
            "页面": "资料",
            "来源": str(item.get("来源") or "持续成长"),
            "标题": title,
            "取回日期": brain.today(),
            "成长候选": ident,
        }
        if links:
            fields["相关链接"] = [intake.safe_url(str(link["url"])) for link in links[:8]]
        body = [
            f"# {title}",
            "",
            "这是你在工作台确认后导入的项目资料。系统只保存了与 Make Money Buddy、内容生产或账号经营有关的安全句段；原始聊天、联系人和媒体文件没有写入。",
            "",
            "## 摘要",
            "",
            intake.safe_excerpt(str(item.get("摘要") or safe), 360) or safe[:360],
            "",
            "## 可保留的项目内容",
            "",
            safe,
        ]
        if links:
            body += ["", "## 查过的链接", ""]
            for link in links:
                url = intake.safe_url(str(link.get("url") or ""))
                note = str(link.get("状态") or "")
                if note == "read":
                    note = "正文已读"
                elif note == "sensitive_or_irrelevant":
                    note = "已读，但没有安全的相关内容"
                body.append(f"- [{intake.safe_title(str(link.get('标题') or link.get('title') or url))}]({url}) — {note}")
        path = root / f"持续成长-{ident}.md"
        old_timeline = ""
        if path.is_file() and brain.read_field(path, "成长生成") == "用户确认":
            old = path.read_text(encoding="utf-8", errors="replace")
            marker = old.rfind("## 时间线")
            if marker >= 0:
                old_timeline = old[marker:]
        fields["成长生成"] = "用户确认"
        text = brain.frontmatter(fields) + "\n\n" + "\n".join(body).rstrip() + "\n\n"
        text += old_timeline.rstrip() + ("\n- 持续成长：按用户选择导入。" if old_timeline else "## 时间线\n\n- 持续成长：按用户选择导入。\n")
        try:
            brain.write(path, text)
        except brain.BrainError:
            continue
        item["状态"] = "已导入"
        item["导入时间"] = _now_text()
        item["页面"] = f"brain/ziliao/{path.name}"
        saved.append(title)
    if saved:
        save_state(home, state)
    return saved


def reject_candidates(home: Path, identifiers: Sequence[str]) -> int:
    """不导入；同时丢掉本地候选中的摘要与片段，只留一个编号状态防重复打扰。"""
    wanted = {str(item).strip() for item in identifiers if str(item).strip()}
    state = load_state(home)
    rows = state.get("待确认")
    if not isinstance(rows, list):
        return 0
    changed = 0
    for item in rows:
        if not isinstance(item, dict) or item.get("编号") not in wanted or item.get("状态") not in ("待确认", "待读取"):
            continue
        item["状态"] = "已忽略"
        item["摘要"] = ""
        item["内容"] = ""
        item["链接"] = []
        item["说明"] = "用户选择不导入；候选内容已从本地账本清除。"
        changed += 1
    if changed:
        save_state(home, state)
    return changed


def agent_note(home: Path) -> str:
    """下一次会话需要接手的工作；没有待办就保持安静。"""
    jobs = pending_jobs(home)
    if not jobs:
        return ""
    lines = [
        "【MMB 长脑子】后台又补进来一批已授权的新资料，需要你在这一轮顺手处理，不用再问会员是否要做：",
    ]
    for job in jobs[:3]:
        lines.append(
            f"- [{job.get('编号')}] {job.get('标题')}（{job.get('来源')}）：{job.get('说明')} 本地文件：{job.get('路径')}"
        )
    if len(jobs) > 3:
        lines.append(f"- 另外还有 {len(jobs) - 3} 项，可在工作台「长脑子」里看到。")
    lines.append(
        "只为有原文依据、且与会员本人、生意、账号或内容有关的材料写大脑；闲聊、私聊和个人隐私不导入。"
        "处理完运行 python3 -m mmb.growth done <编号>，不要重复导入已经存在的内容。"
    )
    return "\n".join(lines)


def status_line(home: Path) -> str:
    state = load_state(home)
    revision = int(state.get("修订") or 0)
    if revision == 0:
        return "长脑子：还没运行过"
    jobs = len(pending_jobs(home))
    candidates = len(review_candidates(home))
    parts: list[str] = []
    if jobs:
        parts.append(f"{jobs} 项待接手")
    if candidates:
        parts.append(f"{candidates} 项待你确认")
    tail = "，" + "、".join(parts) if parts else ""
    return f"长脑子：上次 {state.get('最近完成') or '时间未记'}{tail}"


def latest_update_label(home: Path) -> str:
    """左菜单只显示一个短日期，例如 12-16 00:11。"""
    value = str(load_state(home).get("最近完成") or "").strip()
    if not value:
        return "未更新"
    match = re.match(r"^\d{4}-(\d{2}-\d{2})\s+(\d{2}:\d{2})", value)
    return f"{match.group(1)} {match.group(2)}" if match else value[:11]


def describe(home: Path) -> dict[str, Any]:
    """工作台读的一页状态：已有账本与本机现状合并，不启动任何扫描。"""
    state = load_state(home)
    running = _lock_alive(home)
    state["正在运行"] = running
    state["运行状态"] = "running" if running else "idle"
    if not running:
        state["当前步骤"] = ""
    numbers = snapshot(home)
    state["统计"] = numbers
    state["待处理"] = len([item for item in state.get("工作单", []) if isinstance(item, dict) and item.get("状态") == "待处理"])
    state["待选择"] = len(
        [
            item
            for item in state.get("待确认", [])
            if isinstance(item, dict) and item.get("状态") in ("待确认", "待读取")
        ]
    )
    state["已连接"] = _connected_sources(home)
    state["会扫描"] = [
        "电脑的 Documents/ChatGPT 和 Documents/Codex：只读项目相关文本，检查其中链接，不读图片",
        "飞书：用项目词只读搜索你已授权的消息与文档，读链接正文；没有登录时停在授权这一步",
        "微信：用 wx-cli 只读搜索，不碰图片和账号密钥；缺依赖会自动安装", 
        "本机 Codex 对话中与内容、账号和生意有关的会员要求",
        "常见目录里的逐字稿与完整对标拆解",
        "相关材料里明确写出的生意、定位与表达字段",
        "大脑中已经写明的项目、来源和知识关系",
    ]
    return state


def connect(home: Path, path: str, kind: str = "资料", name: str = "") -> dict[str, str]:
    target = Path(path).expanduser()
    if not target.is_dir():
        raise GrowthError(f"找不到要连接的文件夹：{path}")
    data = _read_json(home / CONNECTIONS_FILE, {})
    rows_value = data.get("来源") if isinstance(data, dict) else None
    rows: list[Any] = rows_value if isinstance(rows_value, list) else []
    resolved = str(target.resolve())
    row = {"键": hashlib.sha1(resolved.encode("utf-8")).hexdigest()[:8], "名称": name.strip() or target.name, "类型": kind, "路径": resolved}
    rows = [item for item in rows if isinstance(item, dict) and item.get("路径") != resolved]
    rows.insert(0, row)
    _write_json(home / CONNECTIONS_FILE, {"版本": 1, "更新时间": _now_text(), "来源": rows})
    return row


def disconnect(home: Path, key: str) -> bool:
    data = _read_json(home / CONNECTIONS_FILE, {})
    rows_value = data.get("来源") if isinstance(data, dict) else None
    rows: list[Any] = rows_value if isinstance(rows_value, list) else []
    removed = [item for item in rows if isinstance(item, dict) and item.get("键") == key]
    kept = [item for item in rows if not (isinstance(item, dict) and item.get("键") == key)]
    if len(kept) == len(rows):
        return False
    _write_json(home / CONNECTIONS_FILE, {"版本": 1, "更新时间": _now_text(), "来源": kept})
    # 断开后，之前生成但还没被会话处理的文件不得再交给 Agent。
    state = load_state(home)
    changed = False
    for item in state.get("工作单", []):
        if not isinstance(item, dict) or item.get("状态") != "待处理":
            continue
        try:
            queued = Path(str(item.get("路径") or "")).resolve()
        except OSError:
            continue
        if any(
            queued.is_relative_to(Path(str(source.get("路径") or "")).expanduser().resolve())
            for source in removed
            if source.get("路径")
        ):
            item["状态"] = "已取消"
            item["备注"] = "来源已断开，不再处理。"
            changed = True
    if changed:
        save_state(home, state)
    return True


def complete_job(home: Path, ident: str, note: str = "") -> bool:
    state = load_state(home)
    jobs = state.get("工作单", [])
    if not isinstance(jobs, list):
        return False
    for item in jobs:
        if isinstance(item, dict) and item.get("编号") == ident:
            item["状态"] = "已完成"
            item["完成"] = _now_text()
            if note:
                item["备注"] = " ".join(note.split())[:500]
            save_state(home, state)
            return True
    return False


def _print_status(home: Path) -> None:
    state = describe(home)
    print(status_line(home))
    numbers_value = state.get("统计")
    numbers: dict[str, int] = numbers_value if isinstance(numbers_value, dict) else {}
    print(f"现在有：{numbers.get('项目', 0)} 个项目、{numbers.get('逐字稿', 0)} 份逐字稿、{numbers.get('对标记录', 0)} 条对标、{numbers.get('知识关系', 0)} 条有关系。")
    pending = [item for item in state.get("工作单", []) if isinstance(item, dict) and item.get("状态") == "待处理"]
    for item in pending[:8]:
        print(f"  待处理 {item.get('编号')} · {item.get('标题')}（{item.get('来源')}）")
    checks_value = state.get("来源检查")
    checks: dict[str, Any] = checks_value if isinstance(checks_value, dict) else {}
    for name, row in checks.items():
        if isinstance(row, dict):
            print(f"  {name}：{row.get('说明') or row.get('状态') or ''}")
    candidates = review_candidates(home)
    for item in candidates[:10]:
        print(f"  候选 {item.get('编号')} · {item.get('状态')} · {item.get('标题')}（{item.get('来源')}）")


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="python3 -m mmb.growth", description="让 Make Money Buddy 持续补齐大脑与工作台")
    sub = parser.add_subparsers(dest="command")
    tick_parser = sub.add_parser("tick", help="立即跑一轮")
    tick_parser.add_argument("--mode", choices=("auto", "full"), default="auto")
    tick_parser.add_argument("--trigger", default="manual")
    tick_parser.add_argument("--only", action="append", choices=STEP_ORDER, default=None)
    sub.add_parser("status", help="看已经补了什么、还缺什么")
    connect_parser = sub.add_parser("connect", help="授权一个本地资料或聊天导出目录")
    connect_parser.add_argument("path")
    connect_parser.add_argument("--kind", choices=("资料", "飞书", "微信", "聊天", "文件"), default="资料")
    connect_parser.add_argument("--name", default="")
    disconnect_parser = sub.add_parser("disconnect", help="断开一个已授权目录")
    disconnect_parser.add_argument("key")
    done_parser = sub.add_parser("done", help="把一张资料工作单标为处理完")
    done_parser.add_argument("id")
    done_parser.add_argument("--note", default="")
    sub.add_parser("external", help="只读检查电脑、飞书、微信和其中链接，结果只进候选")
    sub.add_parser("review", help="看等待你确认的候选")
    confirm_parser = sub.add_parser("confirm", help="把选中的候选导入大脑")
    confirm_parser.add_argument("id", nargs="+")
    reject_parser = sub.add_parser("reject", help="不导入这些候选，并删除其本地摘要")
    reject_parser.add_argument("id", nargs="+")
    args = parser.parse_args(argv)
    home = Path.home()
    repo = Path(__file__).resolve().parent.parent
    if args.command == "tick":
        report = tick(home, repo, trigger=args.trigger, mode=args.mode, only=args.only)
        print(report.summary())
        for name, result in report.steps.items():
            print(f"  {STEP_LABELS.get(name, name)}：{result.summary}")
        return 0 if report.ok else 1
    if args.command == "connect":
        try:
            row = connect(home, args.path, args.kind, args.name)
        except GrowthError as error:
            print(error)
            return 1
        print(f"已连接「{row['名称']}」。以后只在这份授权范围里读取新内容；编号 {row['键']}。")
        report = tick(home, repo, trigger="connect", mode="auto", only=("connections",))
        print(report.summary())
        return 0 if report.ok else 1
    if args.command == "disconnect":
        print("已断开。" if disconnect(home, args.key) else "没有找到这个编号。")
        return 0
    if args.command == "done":
        print("已记下处理结果。" if complete_job(home, args.id, args.note) else "没有找到这张工作单。")
        return 0
    if args.command == "external":
        report = tick(home, repo, trigger="manual", mode="full", only=("external",))
        print(report.summary())
        for name, result in report.steps.items():
            print(f"  {STEP_LABELS.get(name, name)}：{result.summary}")
        return 0
    if args.command == "review":
        rows = review_candidates(home)
        if not rows:
            print("现在没有等待你确认的候选。")
        for item in rows:
            print(f"{item.get('编号')} · {item.get('状态')} · {item.get('来源')} · {item.get('标题')}")
            print(f"  {item.get('摘要') or item.get('说明') or ''}")
            for link in item.get("链接", []):
                if isinstance(link, dict):
                    print(f"  链接：{link.get('标题')}（{link.get('状态')}）{link.get('url')}")
        return 0
    if args.command == "confirm":
        saved = confirm_candidates(home, args.id)
        print(("已导入：" + "、".join(saved)) if saved else "没有选中可导入的待确认候选。")
        return 0 if saved else 1
    if args.command == "reject":
        removed = reject_candidates(home, args.id)
        print(f"已忽略 {removed} 个候选，并清掉本地摘要。")
        return 0
    _print_status(home)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
