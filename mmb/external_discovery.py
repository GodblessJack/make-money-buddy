"""只读发现电脑、飞书和微信里的 MMB 相关线索，先形成待你确认的候选。

这里不会直接把聊天原文写进大脑。流程是：

1. 用高精度项目词搜索，只在内存里看命中的片段；
2. 同一片段提到链接时，调用 link_reader 读链接正文；
3. intake 再过滤相关性与隐私，只保留安全句段；
4. 按「一个来源/会话」生成一条候选，等你决定哪些导入。

通讯录、账号 ID、openId、手机号、银行卡、密码、私聊原文都不会进入候选状态。
飞书和微信缺依赖时会先自动安装；需要本人登录或数据库授权时，只给出明确的一步。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import dependencies, intake, link_reader

PROJECT_QUERIES = (
    "Make Money Buddy",
    "MMB",
    "口播",
    "AI 自媒体",
    "知识付费",
)
TEXT_SUFFIXES = frozenset({".md", ".markdown", ".txt", ".srt", ".vtt", ".csv"})
SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "Library", "dist", "build"})
MAX_CANDIDATE_TEXT = 1800


@dataclass
class Discovery:
    source: str
    status: str
    detail: str
    candidates: list[dict[str, Any]] = field(default_factory=list)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


def _flatten(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                return _flatten(json.loads(stripped))
            except ValueError:
                return stripped
        return stripped
    if isinstance(value, dict):
        # 链接文字和描述保留；消息 ID、人员 ID、令牌等键不取。
        safe_keys = ("text", "content", "title", "summary", "description", "href", "url", "name")
        return "\n".join(_flatten(value[key]) for key in safe_keys if key in value)
    if isinstance(value, list):
        return "\n".join(_flatten(item) for item in value)
    return str(value)


def _candidate(
    *,
    source: str,
    scope: str,
    title: str,
    pieces: list[str],
    links: list[dict[str, str]],
    note: str = "",
) -> dict[str, Any] | None:
    safe_parts: list[str] = []
    for raw in pieces:
        safe = intake.safe_excerpt(raw, MAX_CANDIDATE_TEXT, require_project=True)
        if safe and safe not in safe_parts:
            safe_parts.append(safe)
    if not safe_parts and not any(item.get("excerpt") for item in links):
        return None
    clean_links: list[dict[str, str]] = []
    for item in links:
        url = intake.safe_url(item.get("url") or "")
        if not url or any(existing["url"] == url for existing in clean_links):
            continue
        clean_links.append(
            {
                "url": url,
                "标题": intake.safe_title(item.get("title") or "链接"),
                "状态": str(item.get("status") or ""),
                "摘要": intake.safe_excerpt(item.get("excerpt") or "", 500, require_project=True),
                "说明": intake.safe_title(item.get("detail") or "", 120),
            }
        )
    for item in clean_links:
        excerpt = item.get("摘要") or ""
        if excerpt and excerpt not in safe_parts:
            safe_parts.append(excerpt)
    content = "\n".join(safe_parts)[:MAX_CANDIDATE_TEXT]
    summary_source = next((item["摘要"] for item in clean_links if item["摘要"]), content)
    summary = intake.safe_excerpt(summary_source, 240, require_project=True)
    if not summary:
        summary = intake.safe_title(content, 180)
    ident = "c" + _digest(source, scope, content, *(item["url"] for item in clean_links))
    waiting = [item for item in clean_links if item.get("状态") in ("unreadable", "dependency")]
    status = "待读取" if waiting else "待确认"
    if waiting:
        note = (note + " " if note else "") + f"还有 {len(waiting)} 个链接没有读到正文，补齐前不会导入。"
    return {
        "编号": ident,
        "来源": source,
        "标题": intake.safe_title(title),
        "摘要": summary,
        "内容": content,
        "链接": clean_links,
        "说明": note,
        "状态": status,
        "创建": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "内容指纹": ident[1:],
    }


def _inspect_link(url: str, home: Path) -> dict[str, str]:
    result = link_reader.inspect(url, home)
    return {
        "url": result.url,
        "title": result.title,
        "excerpt": result.excerpt,
        "status": result.status,
        "detail": result.detail,
    }


def _links_in(raw: str, home: Path, limit: int = 4) -> list[dict[str, str]]:
    safe = intake.safe_excerpt(raw, 5000, require_project=True)
    urls = intake.links(safe)[:limit]
    return [_inspect_link(url, home) for url in urls]


def _display_name(value: object, *, group: bool) -> str:
    name = " ".join(str(value or "").split())
    if not name or re_looks_like_id(name):
        return "项目相关群聊" if group else "项目相关对话"
    return intake.safe_title(name, 50)


def re_looks_like_id(value: str) -> bool:
    return "@chatroom" in value or value.casefold().startswith("wxid_") or value.isdigit()


def scan_feishu(home: Path) -> Discovery:
    dep = dependencies.ensure_lark(home)
    if not dep.ok or dep.path is None:
        return Discovery("飞书", "dependency", dep.detail)
    authorized, why = dependencies.lark_authorized(dep.path)
    if not authorized:
        return Discovery("飞书", "authorization", why)
    grouped: dict[str, dict[str, Any]] = {}
    saw: set[str] = set()
    for query in PROJECT_QUERIES:
        try:
            done = subprocess.run(
                [
                    str(dep.path),
                    "im",
                    "+messages-search",
                    "--query",
                    query,
                    "--as",
                    "user",
                    "--page-size",
                    "20",
                    "--format",
                    "json",
                    "--no-reactions",
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode != 0:
            continue
        try:
            envelope = json.loads(done.stdout[done.stdout.find("{") :])
        except ValueError:
            continue
        data = envelope.get("data") if isinstance(envelope, dict) else None
        rows = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            message_id = str(row.get("message_id") or "")
            if message_id and message_id in saw:
                continue
            if message_id:
                saw.add(message_id)
            text = _flatten(row.get("content"))
            if not intake.project_related(text):
                continue
            group = str(row.get("chat_type") or "").casefold() == "group"
            if not group and not intake.DIRECT_PROJECT.search(text):
                continue
            safe = intake.safe_excerpt(text, 1200, require_project=True)
            if not safe:
                continue
            chat_id = str(row.get("chat_id") or "")
            key = chat_id or str(row.get("chat_name") or intake.safe_title(text))
            slot = grouped.setdefault(
                key,
                {"name": _display_name(row.get("chat_name"), group=group), "pieces": [], "links": []},
            )
            if safe not in slot["pieces"]:
                slot["pieces"].append(safe)
            for found in _links_in(text, home):
                if found["status"] == "read" and found["excerpt"]:
                    slot["pieces"].append(found["excerpt"])
                slot["links"].append(found)
    candidates: list[dict[str, Any]] = []
    for key, slot in grouped.items():
        candidate = _candidate(
            source="飞书",
            scope=key,
            title=f"飞书对话｜{slot['name']}",
            pieces=slot["pieces"],
            links=slot["links"],
            note="只分析了命中的项目片段和其中链接；聊天原文未保存。",
        )
        if candidate:
            candidates.append(candidate)
    return Discovery("飞书", "ok", f"用 {len(PROJECT_QUERIES)} 组项目词检查，找到 {len(candidates)} 个候选。", candidates)


def _wx_json(binary: Path, args: list[str], timeout: int = 35) -> dict[str, Any] | None:
    try:
        done = subprocess.run(
            [str(binary), *args, "--format", "json", "--no-server"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    try:
        payload = json.loads(done.stdout)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def scan_wechat(home: Path) -> Discovery:
    dep = dependencies.ensure_wx(home)
    if not dep.ok or dep.path is None:
        return Discovery("微信", "authorization" if dep.needs_authorization else "dependency", dep.detail)
    grouped: dict[str, dict[str, Any]] = {}
    saw: set[str] = set()
    for query in PROJECT_QUERIES:
        payload = _wx_json(dep.path, ["search", query, "--limit", "20"])
        rows = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            message_id = str(row.get("server_id") or row.get("sort_seq") or "")
            if message_id and message_id in saw:
                continue
            if message_id:
                saw.add(message_id)
            text = str(row.get("snippet") or "")
            if not intake.project_related(text):
                continue
            talker = str(row.get("talker") or "")
            group = talker.endswith("@chatroom")
            if not group and not intake.DIRECT_PROJECT.search(text):
                continue
            safe = intake.safe_excerpt(text, 1200, require_project=True)
            if not safe:
                continue
            if not talker:
                continue
            slot = grouped.setdefault(
                talker,
                {"name": _display_name(row.get("talker_display_name"), group=group), "pieces": [], "links": []},
            )
            if safe not in slot["pieces"]:
                slot["pieces"].append(safe)
            for found in _links_in(text, home):
                if found["status"] == "read" and found["excerpt"]:
                    slot["pieces"].append(found["excerpt"])
                slot["links"].append(found)
    candidates: list[dict[str, Any]] = []
    for key, slot in grouped.items():
        # key 只在内存里用来分组，不写进候选；候选编号只含标题和内容指纹。
        candidate = _candidate(
            source="微信",
            scope=intake.safe_title(slot["name"], 80),
            title=f"微信对话｜{slot['name']}",
            pieces=slot["pieces"],
            links=slot["links"],
            note="只分析了命中的项目片段和其中链接；联系人、账号 ID 与聊天原文未保存。",
        )
        if candidate:
            candidates.append(candidate)
    return Discovery("微信", "ok", f"用 {len(PROJECT_QUERIES)} 组项目词做只读搜索，找到 {len(candidates)} 个候选。", candidates)


def scan_computer(home: Path) -> Discovery:
    roots = [
        home / ".mmb" / "growth" / "inbox" / "资料",
        home / "Documents" / "ChatGPT",
        home / "Documents" / "Codex",
    ]
    candidates: list[dict[str, Any]] = []
    inspected = 0
    linked_files = 0
    for root in roots:
        if not root.is_dir():
            continue
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack and inspected < 240 and len(candidates) < 20:
            folder, depth = stack.pop()
            try:
                entries = sorted(os.scandir(folder), key=lambda item: item.name.casefold())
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
                if path.suffix.lower() not in TEXT_SUFFIXES or path.stat().st_size > 2_000_000:
                    continue
                inspected += 1
                try:
                    raw = path.read_text(encoding="utf-8-sig", errors="replace")
                except OSError:
                    continue
                if not intake.project_related(raw):
                    continue
                safe = intake.safe_excerpt(raw, 3000, require_project=True)
                if not safe or not intake.links(safe):
                    continue
                linked_files += 1
                checked = _links_in(raw, home, limit=8)
                candidate = _candidate(
                    source="电脑",
                    scope=str(path),
                    title=f"电脑资料｜{path.stem}",
                    pieces=[safe],
                    links=checked,
                    note="只读取与 MMB 相关的文本，并检查其中提到的链接；未读取图片或无关文件。",
                )
                if candidate:
                    candidates.append(candidate)
    return Discovery(
        "电脑",
        "ok",
        f"在项目目录检查了 {inspected} 份文本，{linked_files} 份带项目链接，形成 {len(candidates)} 个候选。",
        candidates,
    )


def scan_all(home: Path) -> list[Discovery]:
    return [scan_computer(home), scan_feishu(home), scan_wechat(home)]
