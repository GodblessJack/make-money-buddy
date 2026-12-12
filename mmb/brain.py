"""大脑：MMB 对这位会员的全部了解，放在会员家目录下的 `~/.mmb/brain/`（ADR-0004）。

本体是 Markdown 文件，skill 直接读写（首版纯文件，不依赖 gbrain；gbrain 集成见 ticket 16）。
每一页的结构：frontmatter 放结构化字段，正文是当前的结论（编译态真相），底部是只追加的时间线。
建目录时只建没有的，已经有的（尤其会员自己写的 SOUL.md）一个字不动。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

from . import atomic
from .links import show

# 大脑在会员家目录下的位置。不放公开仓库的克隆目录里：那是个 git 仓库，升级时不能跟会员自己的数据搅在一起。
BRAIN = Path(".mmb") / "brain"

# 常驻三页（小预算）与业务知识库的目录（大容量，按需读写）。SOUL.md 是会员写、agent 只读。
# 逐字稿的目录叫 zhuizigao（逐 = zhui，跟 skill 名 mmb-zhuizigao 一致）；ticket 02 的清单里笔误成了 zhuzigao，见下方 TYPO_DOMAIN。
DOMAINS = ("zhanghao", "duibiao", "xuanti", "zhuizigao", "shipin", "fankui", "log")

# 逐字稿目录曾经的笔误（zhuzigao）。按它建过的大脑，建目录时顺手改回正确的名字。
TYPO_DOMAIN = "zhuzigao"
SCRIPT_DOMAIN = "zhuizigao"

# 账号档案的那一页：v1 是单账号模型，一账号一文件的结构预留着。采访写、问问读，都认这一页。
ACCOUNT_PAGE = Path("zhanghao") / "main.md"

SOUL_TEMPLATE = """# SOUL

这一页由会员自己写：他是谁、什么人设、什么口吻、什么不能碰。MMB 只读这一页，不改。
采访问出来的口吻与禁忌记在对面的 `USER.md`（画像）里；要改人设本身，由会员自己改这一页。
"""

MEMORY_TEMPLATE = """# MEMORY

长期经验索引（agent 写）：只放精选的几条，有硬预算（约 2,200 字）；满了先合并腾位，再写新的。
"""

USER_TEMPLATE = """---
页面: 画像
占位: "是"
更新: "{date}"
---

# 画像

（还没有：采访第一次运行时，初始化的产出会写进这一页。）
"""

TIMELINE_HEADING = "## 时间线"


class BrainError(Exception):
    """大脑读写出了问题。消息是给会员和 agent 看的中文。"""


def folder(home: Path) -> Path:
    """大脑的目录。"""
    return home / BRAIN


def today() -> str:
    """今天，写成 2026-12-11 的样子。"""
    return datetime.now().strftime("%Y-%m-%d")


def quoted(value: str) -> str:
    """把一个值写成 YAML 双引号标量：任何值写出来都是合法的 YAML，也是合法的 JSON 字符串。"""
    text = json.dumps(" ".join(str(value).split()), ensure_ascii=False)
    # YAML 双引号里不允许原样出现的不可打印字符，转成 \\uXXXX 转义（json.dumps 只处理了 ASCII 控制字符）
    return re.sub(r"[\x7f-\x84\x86-\x9f\ufeff\ufffe\uffff]", lambda found: f"\\u{ord(found.group(0)):04x}", text)


def frontmatter(fields: Mapping[str, str]) -> str:
    """一页开头的结构化字段。值一律加引号，值里有什么字符都安全。"""
    lines = ["---"]
    lines += [f"{key}: {quoted(value)}" for key, value in fields.items()]
    lines.append("---")
    return "\n".join(lines)


def frontmatter_span(lines: Sequence[str]) -> int | None:
    """一页开头的字段区到哪一行为止：第一行是 ---，返回结束那一行的下标；没有字段区返回 None。"""
    if not lines or lines[0].strip() != "---":
        return None
    return next((index for index, line in enumerate(lines) if index > 0 and line.strip() in ("---", "...")), None)


def read_field(path: Path, key: str) -> str | None:
    """读一页 frontmatter 里的一个字段；读不到返回 None。只认我们自己写的那种「键: 值」，手改成别的样子就读不到。"""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    closing = frontmatter_span(lines)
    if closing is None:
        return None
    for line in lines[1:closing]:
        name, separator, value = line.partition(":")
        if separator and name.strip() == key:
            value = value.strip()
            if value.startswith('"'):
                try:
                    parsed = json.loads(value)
                except ValueError:
                    return None
                return parsed if isinstance(parsed, str) else None
            return value or None
    return None


def set_field(text: str, key: str, value: str) -> str:
    """改一页 frontmatter 里的一个字段：原先有就改它的值，没有就补在 frontmatter 的末尾。别的一个字不动。

    没有合法 frontmatter 的页面原样返回——不替会员把坏掉的页面修好。
    """
    lines = text.split("\n")
    closing = frontmatter_span(lines)
    if closing is None:
        return text
    for index in range(1, closing):
        name, separator, _ = lines[index].partition(":")
        if separator and name.strip() == key:
            lines[index] = f"{key}: {quoted(value)}"
            return "\n".join(lines)
    lines.insert(closing, f"{key}: {quoted(value)}")
    return "\n".join(lines)


def write(path: Path, text: str) -> None:
    """写一页：先写临时文件再换名，写一半断电也不会留下半个文件。"""
    try:
        atomic.write(path, text.encode("utf-8"))
    except OSError as error:
        raise BrainError(f"{path} 写不进去（{error.strerror or error}）") from error


def initialized(home: Path) -> bool:
    """这位会员是不是已经做过初始化：画像里写着「初始化: 已完成」。采访与问问认的是同一个标记。"""
    return read_field(folder(home) / "USER.md", "初始化") == "已完成"


def current_truth(path: Path, limit: int) -> str:
    """一页当前的结论：去掉 frontmatter 与时间线，截短到 limit 个字。读不了就如实说。

    摆给 agent 的是当前的结论；时间线是历史，不每次复述。
    """
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "（这一页读不出来）"
    closing = frontmatter_span(lines)
    if closing is not None:
        lines = lines[closing + 1 :]
    body = "\n".join(lines).split(TIMELINE_HEADING, 1)[0].strip()
    if len(body) > limit:
        body = body[:limit].rstrip() + "\n…（已截短，全文读这一页）"
    return body


def make_skeleton(home: Path) -> list[str]:
    """把大脑的目录与常驻三页建出来：没有就建，已经有的不动。返回这次新建了哪些（给会员看的位置）。"""
    root = folder(home)
    created: list[str] = []
    try:
        renamed = fix_typo(root)
        for domain in DOMAINS:
            spot = root / domain
            if not spot.is_dir():
                spot.mkdir(parents=True, exist_ok=True)
                created.append(spot.name + "/")
        if renamed:
            created.append(f"{SCRIPT_DOMAIN}/（把写错的目录名 {TYPO_DOMAIN}/ 改了过来，里面的东西没动）")
        starters = {
            "SOUL.md": SOUL_TEMPLATE,
            "MEMORY.md": MEMORY_TEMPLATE,
            "USER.md": USER_TEMPLATE.format(date=today()),
        }
        for name, template in starters.items():
            page = root / name
            if not page.exists():
                write(page, template)
                created.append(name)
    except OSError as error:
        raise BrainError(f"大脑的目录 {root} 建不出来（{error.strerror or error}）。看看家目录是不是没有写入权限。") from error
    return created


def fix_typo(root: Path) -> bool:
    """大脑里还留着逐字稿目录的笔误名（zhuzigao）时，改成正确的 zhuizigao：只是目录名写错了，里面的页面原样跟过去。

    正确的目录已经在了就不动（会员两边都写过东西时，宁可多留一个旧目录，也不替他合并）；改不动（没权限等）也不挡住建目录。
    """
    old = root / TYPO_DOMAIN
    new = root / SCRIPT_DOMAIN
    if not old.is_dir() or new.exists():
        return False
    try:
        old.rename(new)
    except OSError:
        return False
    return True


def page(fields: Mapping[str, str], title: str, intro: str, sections: Sequence[tuple[str, Sequence[str]]], timeline: Sequence[str]) -> str:
    """一页的完整内容：frontmatter + 标题与一句说明 + 各小节的当前结论 + 底部只追加的时间线。"""
    parts = [frontmatter(fields), "", f"# {title}", "", intro, ""]
    for heading, bullets in sections:
        parts.append(f"## {heading}")
        parts.append("")
        parts += [f"- {bullet}" for bullet in bullets] or ["（还没有）"]
        parts.append("")
    parts.append(TIMELINE_HEADING)
    parts.append("")
    parts += [f"- {entry}" for entry in timeline]
    parts.append("")
    return "\n".join(parts)


def section_span(lines: list[str], heading: str) -> tuple[int, int] | None:
    """某个小节在 lines 里的范围（标题行，到下一节或文件尾）；没有这个小节返回 None。"""
    for index, row in enumerate(lines):
        if row.strip() == heading:
            end = next((far for far in range(index + 1, len(lines)) if lines[far].strip().startswith("## ")), len(lines))
            return index, end
    return None


def add_to_section(text: str, heading: str, line: str, drop_placeholder: bool = False) -> str:
    """在某个小节末尾加一行；小节还没有就建一个（放在时间线之前，连时间线也没有就放在最后）。

    drop_placeholder 时把占位的「（还没有）」换成这一行。只追加，不动已有的行。
    """
    lines = text.splitlines()
    span = section_span(lines, heading)
    if span is None:
        block = [heading, "", line, ""]
        timeline = section_span(lines, TIMELINE_HEADING)
        at = timeline[0] if timeline is not None else len(lines)
        return "\n".join([*lines[:at], *block, *lines[at:]]).rstrip() + "\n"
    index, end = span
    body = [row for row in lines[index + 1 : end] if row.strip() and not (drop_placeholder and row.strip() == "（还没有）")]
    body.append(line)
    return "\n".join([*lines[: index + 1], "", *body, "", *lines[end:]]).rstrip() + "\n"


def add_bullet(text: str, section: str, bullet: str) -> str:
    """在 text 这页的某个小节里加一条结论；占位的一行（还没有）换成这条。"""
    return add_to_section(text, f"## {section}", f"- {bullet}", drop_placeholder=True)


def append_timeline(text: str, entry: str) -> str:
    """在时间线末尾加一条；只追加，不动已有的行。"""
    return add_to_section(text, TIMELINE_HEADING, f"- {entry}")


# ---- 工作日志（brain/log/）：skill 做了什么要留痕；问问读它知道会员最近做了什么 ----
#
# 约定：按月一页（log/2026-12.md），沿用「frontmatter + 当前结论 + 只追加时间线」的页面约定。
# 改了会员状态的 skill 做完一趟完整的工序（比如采访的初始化），就在时间线末尾追加一条
# 「日期 谁：做了什么」；零碎的单条记录不写（采访里记下一句偏好，画像自己的时间线已经有了）。
# 只读的 skill（问问、诊断）不写。留痕是顺手的一步，不另起流程，记不上也不挡住正事；
# 会员在同一页写过的东西一个字不动。


def log_page(home: Path) -> Path:
    """这个月的工作日志那一页：brain/log/ 下按月一页，例如 2026-12.md。"""
    return folder(home) / "log" / f"{today()[:7]}.md"


def log(home: Path, who: str, did: str) -> Path:
    """在工作日志里留一条「今天 谁：做了什么」，返回那一页的位置。

    那一页还没有就按页面约定建出来；已经有了（包括会员自己写过的）只在时间线末尾追加，一个字不动。
    """
    path = log_page(home)
    entry = f"{today()} {who}：{did}"
    if path.is_file():
        try:
            old = path.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise BrainError(f"工作日志 {show(path)} 读不出来（{error.strerror or error}）。") from error
        text = append_timeline(old, entry)
    else:
        text = page(
            {"页面": "工作日志", "月份": path.stem, "更新": today()},
            f"工作日志（{path.stem}）",
            "这个月 MMB 替会员做过什么。每个 skill 做完一趟完整的工序，就在下面的时间线追加一条；只追加，不改旧的。",
            [],
            [entry],
        )
    write(path, text)
    return path


def recent_log_entries(home: Path, limit: int = 10) -> list[str]:
    """最近的工作日志条目，新的在前。还没有工作日志时是空列表。读不了的那一页跳过，不报错。"""
    root = log_page(home).parent
    if not root.is_dir():
        return []
    entries: list[str] = []
    for path in sorted(root.glob("*.md"), reverse=True):  # 文件名是月份，字典序就是时间序
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        span = section_span(lines, TIMELINE_HEADING)
        if span is None:
            continue
        index, end = span
        bullets = [row[2:].strip() for row in lines[index + 1 : end] if row.strip().startswith("- ")]
        entries.extend(reversed(bullets))  # 一页里新的在末尾，倒过来收
        if len(entries) >= limit:
            break
    return entries[:limit]
