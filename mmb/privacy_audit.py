"""回查大脑：旧内容里若混入隐私、凭据或整段聊天原文，就按新规则收口。

只输出文件名、数量和处理动作，不回显命中的手机号、银行卡、密码或聊天内容。
不做“先备份到别的目录”这种假删除——备份里仍会有隐私，等于没做到。
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path

from . import atomic, brain, intake

RAW_CHAT_NAMES = ("聊天记录.md", "聊天导出.md", "聊天原文.md")
REMOVAL_MARK = "## 原始聊天已移除"
PRE_BLOCK = re.compile(r"(<pre\b[^>]*>)(.*?)(</pre>)", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class PrivacyReport:
    checked: int
    sanitized: int
    raw_chats_removed: int
    remaining: int
    files: tuple[str, ...]


def _raw_chat(path: Path, text: str) -> bool:
    if path.name in RAW_CHAT_NAMES:
        return True
    lines = text.splitlines()
    speaker_lines = sum(1 for line in lines if ("：" in line or ":" in line) and len(line) > 8)
    return "聊天" in path.stem and len(lines) >= 50 and speaker_lines >= 20


def _tombstone(title: str) -> str:
    fields = {
        "type": "concept",
        "title": title,
        "页面": "资料",
        "来源": "隐私清理",
        "取回日期": brain.today(),
    }
    return (
        brain.frontmatter(fields)
        + "\n\n# "
        + title
        + "\n\n"
        + REMOVAL_MARK
        + "\n\n原始的逐条聊天归档不符合现在的隐私规则，已经移除。只保留经过筛选、不含个人隐私的项目知识。\n\n"
        + "## 时间线\n\n- "
        + brain.today()
        + " 隐私清理：移除原始聊天归档。\n"
    )


def _sanitize(text: str) -> str:
    cleaned = intake.redact_for_storage(text)
    if cleaned == text:
        return text
    note = "> 已移除不符合隐私规则的个人信息句。\n"
    if note.strip() in cleaned:
        return cleaned
    lines = cleaned.splitlines()
    front = brain.frontmatter_span(lines)
    at = (front + 1) if front is not None else 0
    lines.insert(at, note)
    return "\n".join(lines).rstrip() + "\n"


def audit(home: Path, *, apply: bool = True) -> PrivacyReport:
    root = brain.folder(home)
    if not root.is_dir():
        return PrivacyReport(0, 0, 0, 0, ())
    checked = sanitized = removed = 0
    touched: list[str] = []
    remaining = 0
    for path in sorted(root.rglob("*.md")):
        checked += 1
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if not intake.sensitive(text):
            continue
        rel = path.relative_to(root).as_posix()
        if not apply:
            remaining += 1
            touched.append(rel)
            continue
        try:
            if _raw_chat(path, text):
                atomic.write(path, _tombstone(path.stem).encode("utf-8"))
                removed += 1
            else:
                clean = _sanitize(text)
                if not clean.strip() or intake.sensitive(clean):
                    # 极端情况下整页都碰隐私；宁可只留安全标题，不把只剩空壳或仍有敏感值的内容留在脑中。
                    clean = _tombstone(path.stem)
                atomic.write(path, clean.encode("utf-8"))
                sanitized += 1
            if intake.sensitive(path.read_text(encoding="utf-8", errors="replace")):
                remaining += 1
            touched.append(rel)
        except OSError:
            remaining += 1
            touched.append(rel)
    return PrivacyReport(checked, sanitized, removed, remaining, tuple(touched))


def audit_deliverables(home: Path, *, apply: bool = True) -> tuple[int, tuple[str, ...]]:
    """清理工作台预览页里已复制的原稿正文；只动 <pre> 全文区，不碰页面样式与脚本。"""
    root = home / ".mmb" / "deliverables"
    if not root.is_dir():
        return 0, ()
    changed: list[str] = []
    for path in sorted(root.glob("*/*/index.html")):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue

        def clean_block(match: re.Match[str]) -> str:
            original = html.unescape(match.group(2))
            if not intake.sensitive(original):
                return match.group(0)
            cleaned = intake.redact_for_storage(original)
            return match.group(1) + html.escape(cleaned) + match.group(3)

        updated = PRE_BLOCK.sub(clean_block, text)
        if updated != text and apply:
            try:
                atomic.write(path, updated.encode("utf-8"))
                changed.append(path.relative_to(root).as_posix())
            except OSError:
                continue
    return len(changed), tuple(changed)
