"""大脑记录浏览：给工作台看的「大脑里有什么」——只读扫描 ``~/.mmb/brain/`` 下各域的页面，渲染列表与详情的自包含 HTML。

工作台左菜单的「大脑记录」分组靠它：每个有 Markdown 页面的域一行；点开是一个域的表格页
（页内即时搜索、阶段/状态筛选、列排序），再点开一行是这一页的详情页（字段卡片、排好版的正文、时间线）。

所有 CSS/JS 内联；正文里的每一个字都过 ``html.escape``——会员或 agent
写进大脑的任何东西都不会被当成网页代码执行。路径严格防穿越：只认大脑目录里的 ``.md`` 文件，
拒绝 ``..``、绝对路径、反斜杠与符号链接逃逸。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from . import brain, theme

# 重点打磨的两个域排在「大脑记录」最前面，其余域按中文名稳定排序。
PRIORITY_DOMAINS: dict[str, int] = {"shipin": 0, "duibiao": 1}

# URL 路径片段里不用编码的字符（RFC 3986 unreserved）；不引 urllib，免得跟「飞书」关键词撞上校验规则。
_UNRESERVED = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")


def _encode_path(relpath: str) -> str:
    """把相对路径按段做百分号编码，保留斜杠。"""
    encoded_parts: list[str] = []
    for part in relpath.split("/"):
        out: list[str] = []
        for ch in part:
            if ch in _UNRESERVED:
                out.append(ch)
            else:
                for byte in ch.encode("utf-8"):
                    out.append(f"%{byte:02X}")
        encoded_parts.append("".join(out))
    return "/".join(encoded_parts)


def encode_path(relpath: str) -> str:
    """把相对路径按段做百分号编码（公开给工作台的其他页面拼链接用）。"""
    return _encode_path(relpath)

# 各域的中文显示名：会员在菜单里看到的是它，不是拼音目录名。没列出的目录原样显示，不漏。
DOMAIN_NAMES: dict[str, str] = {
    "shipin": "我的视频",
    "duibiao": "对标库",
    "zhanghao": "账号档案",
    "shengyi": "我的生意",
    "pinwei": "我的品味",
    "huaxiang": "会员画像",
    "xuanti": "选题",
    "xiangmu": "项目",
    "zhuizigao": "逐字稿",
    "ziliao": "飞书资料",
    "sucai": "视频素材",
    "dongcha": "我的洞察",
    "gainian": "知识节点",
    "guanxi": "知识关系",
    "rizhi": "工作日志",
    "log": "工作日志",
    "fankui": "反馈记录",
}

# 域名最长这么多字符（目录名本来就有上限，这里再收一道，免得拿一长串来撞）。
DOMAIN_MAX_LENGTH = 100

# 路径里不该出现的东西：控制字符（含空字节，文件系统调用遇到它会直接抛错）、盘符与备用数据流的冒号。
UNSAFE_CHARS = re.compile(r"[\x00-\x1f\x7f:]")

# 页面文件的后缀：只认小写的 .md，与路由认的一致（Windows 上按名字找文件不分大小写，这里要分）。
PAGE_SUFFIX = ".md"

# 列表里摆出来的常见字段（有就显示，没有就空着）。
FIELD_KEYS = ("标题", "阶段", "状态", "平台", "日期", "更新", "标签", "稿号", "版本")

# 表格里「阶段/状态」筛选认的列。
STATUS_KEYS = ("阶段", "状态")

# 正文摘要最多这么长。
SUMMARY_LIMIT = 80

# 「第 2 版 · 草稿 · 2026-12-11 · ……」这样的元信息行：摘要不拿它凑数。
META_LINE = re.compile(r"^第\s*\d+\s*版\s*[·•]")

# 展示给会员时把内部叫法换成界面说法（只改显示，不改大脑里的原文）。
DISPLAY_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("SOUL.md", "人设"),
    ("USER.md", "画像"),
    ("MEMORY.md", "长期记忆"),
    ("这一页", "这里"),
    ("选题页", "选题表"),
    ("逐字稿页", "逐字稿"),
    ("封面页", "封面"),
    ("文案页", "文案"),
    ("审查页", "审阅记录"),
    ("海报页", "海报"),
    ("提词器页", "提词器"),
    ("配音页", "配音"),
    ("选单页", "动画选单"),
    ("贴片页", "贴片"),
    ("动画页", "动画"),
    ("报告页", "报告"),
    ("页面", "记录"),
    ("主页", "账号地址"),
    ("字段", "信息"),
    ("占位", "未填"),
    ("待补", "未完成"),
    ("Markdown", "正文"),
    ("本机", "这台电脑"),
    ("离线", "没联网"),
    ("文件路径", "保存位置"),
    ("127.0.0.1", "工作台"),
)

# 路径里的文件后缀与项目编号：会员界面上不露出技术写法。
FILE_EXTENSION = re.compile(r"\.(?:md|json)(?![A-Za-z0-9])", re.IGNORECASE)
PROJECT_CODE = re.compile(r"(?<![A-Za-z0-9])p\d{3,}(?![A-Za-z0-9])", re.IGNORECASE)
DOUBLE_SPACE = re.compile(r"[ \t]{2,}")

# 详情页不摆给会员看的内部栏目：技术路径、归属与模板标记。
HIDDEN_FIELD_KEYS: frozenset[str] = frozenset(("页面", "占位", "初始化", "项目", "关联", "参考对标", "关联报告", "关联选题", "选题"))


def display_text(value: object) -> str:
    """把一段要展示给会员的文字里的内部叫法、技术后缀与项目编号换成会员好懂的说法。"""
    text = str(value)
    for old, new in DISPLAY_REPLACEMENTS:
        text = text.replace(old, new)
    text = FILE_EXTENSION.sub("", text)
    text = PROJECT_CODE.sub("", text)
    return DOUBLE_SPACE.sub(" ", text).strip()


class BrainViewError(Exception):
    """这一页看不了。消息是给会员看的中文，写明是怎么回事。"""


class BadName(BrainViewError):
    """名字不合规矩（域或路径的某一段）：回 400。"""


class Forbidden(BrainViewError):
    """想看大脑目录外面的东西，或这一页读不了：回 403。"""


class NotFound(BrainViewError):
    """名字规矩，但大脑里没有这一页：回 404。"""


def brain_root(home: Path) -> Path:
    """大脑的目录。"""
    return brain.folder(home)


def domain_label(domain: str) -> str:
    """一个域显示给会员的名字：映射表里有就用中文名，没有就照目录名原样显示。"""
    return DOMAIN_NAMES.get(domain, domain)


def bad_segment(name: str) -> bool:
    """路径里的一段名字合不合规矩：空、点开头的隐藏件、带控制字符或冒号、太长，都不合。

    域名与页面路径的每一段都照它查——列得出来的页面一定点得开，点得开的一定在大脑目录里面。
    """
    return (
        not name
        or name.startswith(".")
        or len(name) > 255
        or "/" in name
        or "\\" in name
        or UNSAFE_CHARS.search(name) is not None
    )


def check_domain(domain: str) -> str:
    """域的名字合不合规矩；不合就抛 BadName——绝不拿它去拼路径。

    只管安全（一段规矩的名字），不管长相：约定之外的目录（带空格、括号的都有）也照原样列出、点得开，不漏。
    """
    if bad_segment(domain) or len(domain) > DOMAIN_MAX_LENGTH:
        raise BadName("记录分类的名字不对。")
    return domain


def check_relpath(relpath: str) -> str:
    """页面的相对路径合不合规矩（几段名字，以 .md 结尾）；不合就抛 Forbidden——它长得就像想往外跑。"""
    if not relpath or not relpath.endswith(PAGE_SUFFIX) or len(relpath) > 1024 or relpath.startswith("/"):
        raise Forbidden("只能查看大脑里的记录。")
    if any(bad_segment(part) for part in relpath.split("/")):
        raise Forbidden("只能查看大脑里的记录。")
    return relpath


def _parse_frontmatter(lines: list[str]) -> tuple[dict[str, str], int]:
    """读一页开头的字段区：返回（字段，正文的起始行下标）。没有字段区返回（{}，0）。

    只认「键: 值」一行一条的写法（brain.frontmatter 写出来的那种）；值带引号的照 JSON 解。
    """
    closing = brain.frontmatter_span(lines)
    if closing is None:
        return {}, 0
    fields: dict[str, str] = {}
    index = 1
    while index < closing:
        line = lines[index]
        name, separator, value = line.partition(":")
        if not separator:
            index += 1
            continue
        key = name.strip()
        value = value.strip()
        if value in (">", ">-", ">+", "|", "|-", "|+"):
            pieces: list[str] = []
            index += 1
            while index < closing and (not lines[index].strip() or lines[index][:1].isspace()):
                stripped = lines[index].strip()
                if stripped:
                    pieces.append(stripped)
                index += 1
            fields[key] = "\n".join(pieces) if value.startswith("|") else " ".join(pieces)
            continue
        if value.startswith('"'):
            try:
                parsed = json.loads(value)
            except ValueError:
                index += 1
                continue
            if isinstance(parsed, str):
                fields[key] = parsed
            elif isinstance(parsed, list):
                # 手写成 JSON 数组的字段（标签: ["AI", "开店"]）：拼成一行显示
                fields[key] = "、".join(str(item) for item in parsed)
            index += 1
            continue
        if value.startswith("[") and value.endswith("]"):
            try:
                parsed_list = json.loads(value)
            except ValueError:
                fields[key] = value
                index += 1
                continue
            if isinstance(parsed_list, list):
                fields[key] = "、".join(str(item) for item in parsed_list)
            index += 1
            continue
        if value:
            fields[key] = value
        index += 1
    return fields, closing + 1


def _body_and_timeline(lines: list[str], start: int) -> tuple[str, list[str]]:
    """一页的正文（去掉字段区与时间线）与时间线条目（每条一行，不带「- 」）。"""
    body_lines = lines[start:]
    timeline_at = next(
        (index for index, line in enumerate(body_lines) if line.strip() == brain.TIMELINE_HEADING), None
    )
    timeline: list[str] = []
    if timeline_at is not None:
        for line in body_lines[timeline_at + 1 :]:
            stripped = line.strip()
            if stripped.startswith("## "):
                break  # 时间线后面又来了别的小节：那不是时间线的条目
            if stripped.startswith("- "):
                timeline.append(stripped[2:].strip())
        body_lines = body_lines[:timeline_at]
    return "\n".join(body_lines).strip(), timeline


def _title_of(fields: dict[str, str], body: str, fallback: str) -> str:
    """一页的标题：字段里有「标题」用它；不然从正文的第一个一级标题取；再不行用文件名。"""
    if fields.get("标题"):
        return fields["标题"]
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return fallback


def _summary(body: str) -> str:
    """正文摘要：跳过标题与「第 2 版 · 草稿」这样的元信息行，取第一段真正的话，压成一行、截短。"""
    for block in re.split(r"\n\s*\n", body):
        text = " ".join(block.split())
        if not text or text.startswith("#") or META_LINE.match(text):
            continue
        return text[:SUMMARY_LIMIT] + ("…" if len(text) > SUMMARY_LIMIT else "")
    return ""


def _inside_root(path: Path, resolved_root: Path) -> bool:
    """一个候选文件在解析符号链接后，是不是仍落在大脑目录里面。"""
    try:
        resolved = path.resolve()
    except (OSError, ValueError):
        return False
    return _is_relative_to(resolved, resolved_root) and resolved.is_file()


def _listed_files(folder: Path, resolved_root: Path) -> list[Path]:
    """一个域里列得出来的页面：名字段段规矩、小写 .md、解析符号链接后仍在大脑目录里的那些。

    列表与路由认同一套规矩——列出来的每一页都一定点得开，点得开的也一定在大脑目录里面。
    """
    found: list[Path] = []
    try:
        candidates = sorted(folder.rglob("*.md"))
    except (OSError, ValueError):
        return found
    for item in candidates:
        try:
            rel = item.relative_to(folder)
        except ValueError:
            continue
        if item.suffix != PAGE_SUFFIX or any(bad_segment(part) for part in rel.parts):
            continue
        if _inside_root(item, resolved_root):
            found.append(item)
    return found


def _page_record(folder: Path, domain: str, path: Path) -> dict[str, Any]:
    """一页在列表里的样子：常见字段、摘要、修改时间与详情页地址。读不出来的一页照实标。"""
    rel = path.relative_to(folder).as_posix()
    record: dict[str, Any] = {"文件": rel, "地址": f"/brain/page/{_encode_path(domain)}/{_encode_path(rel)}"}
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        record.update({"标题": path.stem, "状态": "", "平台": "", "日期": "", "标签": "", "摘要": "（这份记录读不出来）", "修改时间": 0.0})
        return record
    fields, start = _parse_frontmatter(lines)
    body, _ = _body_and_timeline(lines, start)
    record["标题"] = _title_of(fields, body, path.stem)
    record["状态"] = next((fields[key] for key in STATUS_KEYS if fields.get(key)), "")
    record["平台"] = fields.get("平台", "")
    record["日期"] = fields.get("日期") or fields.get("更新", "")
    record["标签"] = fields.get("标签", "")
    record["摘要"] = _summary(body)
    try:
        record["修改时间"] = path.stat().st_mtime
    except OSError:
        record["修改时间"] = 0.0
    return record


def scan_domains(home: Path) -> list[dict[str, Any]]:
    """大脑里各个有 Markdown 页面的域：目录名、显示名与条数，优先排我的视频/对标库，其余按显示名排。"""
    root = brain_root(home)
    found: list[dict[str, Any]] = []
    if not root.is_dir():
        return found
    try:
        resolved_root = root.resolve()
        entries = sorted(root.iterdir())
    except (OSError, ValueError):
        return found
    for entry in entries:
        if not entry.is_dir() or bad_segment(entry.name):
            continue  # 隐藏的、名字带怪字符的目录不列：列出来也点不开
        try:
            count = len(_listed_files(entry, resolved_root))
        except (OSError, ValueError):
            continue
        if count:
            found.append({"目录": entry.name, "名称": domain_label(entry.name), "条数": count})
    found.sort(key=lambda one: (PRIORITY_DOMAINS.get(str(one["目录"]), 99), str(one["名称"]), str(one["目录"])))
    return found


def menu_data(home: Path) -> list[dict[str, Any]]:
    """/api/brain/menu 的「域」：各域名称与条数。"""
    return scan_domains(home)


def list_pages(home: Path, domain: str) -> list[dict[str, Any]]:
    """一个域的全部页面：新的（修改时间）在前。域的名字不合规矩就抛 BrainViewError。"""
    check_domain(domain)
    root = brain_root(home)
    folder = root / domain
    if not folder.is_dir():
        return []
    try:
        resolved_root = root.resolve()
    except (OSError, ValueError) as error:
        raise Forbidden("大脑暂时读不了。") from error
    pages = [_page_record(folder, domain, path) for path in _listed_files(folder, resolved_root)]
    pages.sort(key=lambda one: (-float(one.get("修改时间") or 0.0), str(one["文件"])))
    return pages


def _is_relative_to(path: Path, root: Path) -> bool:
    """path 是不是在 root 里面（Python 3.9 起 Path.is_relative_to 的等价写法，各平台一致）。"""
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _safe_page_path(home: Path, domain: str, relpath: str) -> Path:
    """把 <域>/<相对路径> 核成大脑目录里的一个 .md 文件；任何穿越（..、绝对路径、反斜杠、冒号、
    空字节、符号链接逃逸、不是 .md、不存在）都抛 BrainViewError。"""
    check_domain(domain)
    check_relpath(relpath)
    root = brain_root(home)
    candidate = root.joinpath(domain, *relpath.split("/"))
    try:
        resolved_root = root.resolve()
        resolved = candidate.resolve()
    except (OSError, ValueError) as error:
        raise Forbidden("这份记录暂时打不开。") from error
    # resolve 之后必须还落在大脑目录里面：这一条把符号链接逃逸（指到目录外的文件）也一并挡掉
    if not _is_relative_to(resolved, resolved_root):
        raise Forbidden("只能查看大脑里的记录。")
    if not resolved.is_file() or resolved.suffix != PAGE_SUFFIX:
        raise NotFound("大脑里找不到这份记录。")
    return resolved


def read_page(home: Path, domain: str, relpath: str) -> dict[str, Any]:
    """读一页的详情：字段、正文、时间线与标题。任何路径问题都抛 BrainViewError。"""
    path = _safe_page_path(home, domain, relpath)
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except (OSError, ValueError) as error:
        raise Forbidden("这份记录暂时读不出来。") from error
    fields, start = _parse_frontmatter(lines)
    body, timeline = _body_and_timeline(lines, start)
    return {
        "域": domain,
        "域名": domain_label(domain),
        "文件": relpath,
        "相对路径": relpath,
        "标题": _title_of(fields, body, Path(relpath).stem),
        "字段": fields,
        "正文": body,
        "时间线": timeline,
    }


def _safe_root_page_path(home: Path, relpath: str) -> Path:
    """把大脑根目录下的一页（如 USER.md）核成一个 .md 文件；只认根目录里的单个文件名。"""
    check_relpath(relpath)
    if "/" in relpath or "\\" in relpath:
        raise Forbidden("只能查看大脑里的记录。")
    root = brain_root(home)
    candidate = root / relpath
    try:
        resolved_root = root.resolve()
        resolved = candidate.resolve()
    except (OSError, ValueError) as error:
        raise Forbidden("这份记录暂时打不开。") from error
    if not _is_relative_to(resolved, resolved_root):
        raise Forbidden("只能查看大脑里的记录。")
    if not resolved.is_file() or resolved.suffix != PAGE_SUFFIX:
        raise NotFound("大脑里找不到这份记录。")
    return resolved


def read_root_page(home: Path, relpath: str) -> dict[str, Any]:
    """读大脑根目录下的一页（如 USER.md）的详情：字段、正文、时间线与标题。"""
    path = _safe_root_page_path(home, relpath)
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except (OSError, ValueError) as error:
        raise Forbidden("这份记录暂时读不出来。") from error
    fields, start = _parse_frontmatter(lines)
    body, timeline = _body_and_timeline(lines, start)
    return {
        "域": "",
        "域名": fields.get("页面") or "大脑",
        "文件": relpath,
        "相对路径": relpath,
        "标题": _title_of(fields, body, Path(relpath).stem),
        "字段": fields,
        "正文": body,
        "时间线": timeline,
    }


# ---- 渲染：本地 HTML（样式与脚本内联） ----

STYLE = """
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;color:var(--ink);background-color:var(--paper);background-image:radial-gradient(circle at 10% -5%,rgba(232,176,46,.14),transparent 34rem),radial-gradient(circle at 96% 2%,rgba(78,106,28,.10),transparent 30rem);font:15.5px/1.72 var(--body)}
.wrap{max-width:1160px;margin:0 auto;padding:30px 32px 64px}
.head{display:flex;flex-wrap:wrap;align-items:flex-end;gap:8px 16px;margin-bottom:18px}
.head h1{margin:0;font-size:clamp(32px,3.6vw,44px);line-height:1.06}
.head .crumb{color:var(--muted);font-size:13px}
button,.btn{font:inherit;font-size:13px;padding:6px 13px;border:1.5px solid var(--line-strong);border-radius:11px;background:var(--card);color:var(--ink);cursor:pointer;text-decoration:none;display:inline-flex;align-items:center;gap:6px;box-shadow:1.5px 1.5px 0 rgba(23,34,15,.10);transition:transform .14s ease,box-shadow .14s ease,background .14s ease}
button:hover,.btn:hover{border-color:var(--ink);background:var(--faint);transform:translate(-1px,-1px);box-shadow:3px 3px 0 rgba(23,34,15,.14)}
.tools{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:12px 14px;margin:0 0 16px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard)}
.tools input,.tools select{font:inherit;font-size:14px;padding:7px 11px;border:1.5px solid var(--line-strong);border-radius:10px;background:var(--paper);color:var(--ink)}
.tools input{flex:1;min-width:200px}
.tools label{font-size:13px;color:var(--muted);display:inline-flex;align-items:center;gap:5px}
.table-wrap{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard);overflow:auto}
table{width:100%;border-collapse:collapse;background:var(--card);font-size:14px}
th,td{padding:11px 14px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{font-family:var(--mono);font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);white-space:nowrap;cursor:pointer;user-select:none;border-bottom:1.5px solid var(--line-strong)}
th .arrow{font-size:10px}
tbody tr{transition:background .12s ease}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover{background:rgba(232,176,46,.08)}
td.title{font-weight:700}
td .sum{display:block;font-weight:400;font-size:13px;color:var(--muted);margin-top:2px}
.stats{margin:0 0 14px;color:var(--muted);font-size:13.5px}
.empty{padding:40px 24px;text-align:center;color:var(--muted);border:1.5px dashed var(--line-strong);border-radius:var(--radius);background:rgba(251,248,237,.55)}
.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:0 0 20px}
.fields div{background:var(--card);border:1.5px solid var(--line-strong);border-radius:14px;padding:10px 13px;box-shadow:var(--shadow-hard)}
.fields dt{font-family:var(--mono);font-size:10.5px;letter-spacing:.04em;color:var(--muted)}
.fields dd{margin:2px 0 0;font-size:14px;word-break:break-word}
article{position:relative;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);padding:30px 34px;margin:0 0 20px;box-shadow:var(--shadow-hard-lg)}
article::before{content:"";position:absolute;left:34px;right:34px;top:0;height:3px;border-radius:0 0 3px 3px;background:var(--seam)}
article h1{font-size:clamp(26px,3vw,34px);line-height:1.15;margin:.4em 0}
article h2{font-size:clamp(20px,2.2vw,26px);line-height:1.2;margin:1.1em 0 .5em;padding-top:.8em;border-top:1.5px dashed var(--line-strong)}
article h3{font-size:18px;margin:1em 0 .4em}
article p{margin:.55em 0}
article ul,article ol{margin:.4em 0;padding-left:1.6em}
article code{font:12.5px/1.6 var(--mono);background:var(--faint);padding:1px 6px;border-radius:6px}
article pre{background:var(--paper);border:1.5px solid var(--line-strong);border-radius:12px;padding:12px 14px;overflow-x:auto}
article pre code{background:none;padding:0}
article blockquote{margin:.6em 0;padding:.3em 1em;border-left:3px solid var(--gold);color:var(--muted);background:rgba(232,176,46,.08);border-radius:0 8px 8px 0}
.timeline{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:18px 22px;box-shadow:var(--shadow-hard)}
.timeline h2{font-size:19px;margin:0 0 10px}
.timeline ul{margin:0;padding-left:1.4em;color:var(--muted)}
.timeline li{margin:.3em 0}
@media (max-width:640px){.wrap{padding:20px 14px 44px}article,.timeline{padding:18px 16px}article::before{left:16px;right:16px}}
"""

LIST_SCRIPT = """(function () {
  var q = document.getElementById("q");
  var stage = document.getElementById("stage");
  var body = document.getElementById("rows");
  var rows = Array.prototype.slice.call(body.querySelectorAll("tr"));
  var empty = document.getElementById("empty");
  function apply() {
    var needle = (q.value || "").toLowerCase();
    var wanted = stage.value || "";
    var shown = 0, index, row, text, status;
    for (index = 0; index < rows.length; index++) {
      row = rows[index];
      text = row.getAttribute("data-text") || "";
      status = row.getAttribute("data-status") || "";
      var ok = (!needle || text.indexOf(needle) >= 0) && (!wanted || status === wanted);
      row.style.display = ok ? "" : "none";
      if (ok) { shown++; }
    }
    empty.style.display = shown ? "none" : "";
  }
  q.addEventListener("input", apply);
  stage.addEventListener("change", apply);
  var sortKey = "修改时间", asc = false;
  function compare(a, b) {
    var x = a.getAttribute("data-" + sortKey) || "";
    var y = b.getAttribute("data-" + sortKey) || "";
    if (sortKey === "修改时间") { x = parseFloat(x) || 0; y = parseFloat(y) || 0; }
    else { x = x.toLowerCase(); y = y.toLowerCase(); }
    if (x < y) { return asc ? -1 : 1; }
    if (x > y) { return asc ? 1 : -1; }
    return 0;
  }
  var heads = document.querySelectorAll("th[data-key]"), h;
  function resort() {
    rows.sort(compare);
    for (var index = 0; index < rows.length; index++) { body.appendChild(rows[index]); }
    for (var j = 0; j < heads.length; j++) {
      var arrow = heads[j].querySelector(".arrow");
      if (arrow) { arrow.textContent = heads[j].getAttribute("data-key") === sortKey ? (asc ? " ▲" : " ▼") : ""; }
    }
    apply();
  }
  for (var index = 0; index < heads.length; index++) {
    h = heads[index];
    h.addEventListener("click", function () {
      var key = this.getAttribute("data-key");
      if (sortKey === key) { asc = !asc; } else { sortKey = key; asc = key === "标题" || key === "日期"; }
      resort();
    });
  }
  body.addEventListener("click", function (event) {
    var row = event.target && event.target.closest ? event.target.closest("tr") : null;
    if (row && row.getAttribute("data-href")) { window.location.href = row.getAttribute("data-href"); }
  });
  resort();
})();
"""


def _shell(title: str, body_html: str, script: str = "") -> str:
    """把标题与内容装进一页自包含的 HTML。"""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{html.escape(title)}</title>",
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<style>{theme.css(False)}{STYLE}</style>",
        "</head>",
        "<body>",
        body_html,
    ]
    if script:
        parts.append(f"<script>{script}</script>")
    parts += ["</body>", "</html>"]
    return "\n".join(parts) + "\n"


def render_list(home: Path, domain: str) -> str:
    """一个域的表格页：顶部统计、即时搜索、阶段/状态筛选、列排序，点行进详情页。

    大脑里没有这个域（名字写错了、或还没有这一类记录）时抛 BrainViewError，而不是端出一页空表格——
    会员该知道是「没有这个域」，不是「这个域空着」。
    """
    check_domain(domain)
    if not (brain_root(home) / domain).is_dir():
        raise NotFound("大脑里还没有这类记录。")
    pages = list_pages(home, domain)
    label = display_text(domain_label(domain))

    def e(value: object) -> str:
        return html.escape(str(value), quote=True)

    statuses = sorted({display_text(one["状态"]) for one in pages if one.get("状态")})
    options = ['<option value="">全部阶段/状态</option>'] + [f'<option value="{e(one)}">{e(one)}</option>' for one in statuses]
    rows: list[str] = []
    for one in pages:
        shown_title = display_text(one.get("标题", ""))
        shown_summary = display_text(one.get("摘要", ""))
        shown_status = display_text(one.get("状态", ""))
        shown_platform = display_text(one.get("平台", ""))
        shown_date = display_text(one.get("日期", ""))
        text = " ".join(str(one.get(key, "")) for key in ("标题", "摘要", "平台", "标签", "文件")).lower()
        rows.append(
            f'<tr data-href="{e(one["地址"])}" data-status="{e(one.get("状态", ""))}" data-text="{e(text)}"'
            f' data-标题="{e(one.get("标题", ""))}" data-日期="{e(one.get("日期", ""))}"'
            f' data-状态="{e(one.get("状态", ""))}" data-平台="{e(one.get("平台", ""))}"'
            f' data-修改时间="{e(one.get("修改时间", 0))}">'
            f'<td class="title">{e(shown_title)}'
            + (f'<span class="sum">{e(shown_summary)}</span>' if shown_summary else "")
            + "</td>"
            f"<td>{e(shown_status)}</td>"
            f"<td>{e(shown_platform)}</td>"
            f"<td>{e(shown_date)}</td>"
            "</tr>"
        )
    if rows:
        table = (
            '<div class="table-wrap"><table><thead><tr><th data-key="标题">标题<span class="arrow"></span></th>'
            '<th data-key="状态">阶段/状态<span class="arrow"></span></th>'
            '<th data-key="平台">平台<span class="arrow"></span></th>'
            '<th data-key="日期">日期<span class="arrow"></span></th></tr></thead><tbody id="rows">'
            + "".join(rows)
            + "</tbody></table></div>"
        )
        empty_style = ' style="display:none"'
        empty_text = "没有符合条件的记录。"
    else:
        table = ""
        empty_style = ""
        empty_text = f"「{e(label)}」里还没有记录。"
    body = (
        f'<div class="wrap"><div class="head"><h1>{e(label)}</h1><span class="crumb">大脑记录</span></div>'
        f'<p class="stats">共 {len(pages)} 条记录。</p>'
        f'<div class="tools"><input id="q" type="search" placeholder="搜索标题、摘要、平台、标签……" aria-label="搜索">'
        f'<select id="stage" aria-label="按阶段或状态筛选">{"".join(options)}</select></div>'
        f"{table}"
        f'<p class="empty" id="empty"{empty_style}>{empty_text}</p></div>'
    )
    return _shell(f"{label} · 大脑记录", body, LIST_SCRIPT if rows else "")


def markdown(text: str) -> str:
    """把一页的正文排成 HTML：标题、段落、列表、代码块、引用。全部转义，不执行任何 HTML。"""
    out: list[str] = []
    in_code = False
    code_lines: list[str] = []
    list_open = ""

    def close_list() -> None:
        nonlocal list_open
        if list_open:
            out.append(f"</{list_open}>")
            list_open = ""

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
                code_lines = []
                in_code = False
            else:
                close_list()
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        stripped = line.strip()
        if not stripped:
            close_list()
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            close_list()
            level = len(heading.group(1))
            out.append(f"<h{level}>{html.escape(heading.group(2).strip())}</h{level}>")
            continue
        bullet = re.match(r"^[-*]\s+(.*)$", stripped)
        numbered = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if bullet or numbered:
            wanted = "ul" if bullet else "ol"
            if list_open != wanted:
                close_list()
                out.append(f"<{wanted}>")
                list_open = wanted
            content = (bullet or numbered).group(1)  # type: ignore[union-attr]
            out.append(f"<li>{html.escape(content.strip())}</li>")
            continue
        close_list()
        if stripped.startswith("> "):
            out.append(f"<blockquote>{html.escape(stripped[2:])}</blockquote>")
            continue
        out.append(f"<p>{html.escape(stripped)}</p>")
    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
    close_list()
    return "\n".join(out)


def _render_document(page: dict[str, Any], back_href: str, back_label: str) -> str:
    """按页面数据渲染详情：字段卡片、Markdown 正文、时间线与返回按钮。"""

    def e(value: object) -> str:
        return html.escape(str(value), quote=True)

    fields = page["字段"]
    shown: list[tuple[str, str]] = []
    for key in FIELD_KEYS:
        raw = fields.get(key)
        if not raw:
            continue
        shown_value = display_text(raw)
        if shown_value:
            shown.append((display_text(key), shown_value))
    for key, raw in fields.items():
        if key in FIELD_KEYS or key in HIDDEN_FIELD_KEYS:
            continue
        shown_key = display_text(key)
        shown_value = display_text(raw)
        if shown_key and shown_value:
            shown.append((shown_key, shown_value))
    cards = "".join(f"<div><dt>{e(key)}</dt><dd>{e(value)}</dd></div>" for key, value in shown)
    field_block = f'<dl class="fields">{cards}</dl>' if cards else ""
    body = display_text(page["正文"])
    article = f"<article>{markdown(body)}</article>" if body else '<article><p>（这份记录没有正文。）</p></article>'
    timeline = [display_text(entry) for entry in page["时间线"]]
    timeline_block = ""
    if timeline:
        items = "".join(f"<li>{e(entry)}</li>" for entry in timeline)
        timeline_block = f'<section class="timeline"><h2>时间线</h2><ul>{items}</ul></section>'
    title = display_text(page["标题"])
    domain = display_text(page["域名"])
    label = display_text(back_label)
    body_html = (
        f'<div class="wrap"><div class="head"><h1>{e(title)}</h1>'
        f'<span class="crumb"><a class="btn" href="{e(back_href)}">{e(label)}</a></span></div>'
        f"{field_block}{article}{timeline_block}</div>"
    )
    return _shell(f"{title} · {domain}", body_html)


def render_page(home: Path, domain: str, relpath: str) -> str:
    """一页的详情：顶部字段卡片、排好版的 Markdown 正文、时间线区块、返回列表按钮。"""
    page = read_page(home, domain, relpath)
    return _render_document(page, f"/brain/list/{encode_path(domain)}", f"返回 {page['域名']} 列表")


def render_root_page(home: Path, relpath: str) -> str:
    """大脑根目录下的一页（如 USER.md）的详情：与普通详情页一样，返回「本体」。"""
    page = read_root_page(home, relpath)
    return _render_document(page, "/about", "返回本体")
