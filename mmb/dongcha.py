"""旧版洞察脚本的兼容入口。

所有 skill 里的即时表达和历史扫描现在都只写入候选库，不直接生成正式洞察。
候选由 Agent 在 ``/mmb-zhangnaozi`` 里按含义归并、拆分、标任务或忽略。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import re
import hashlib
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import brain, diagnose, knowledge

# 大脑里的目录名与工作台显示名。
DOMAIN = "dongcha"
DOMAIN_NAME = "我的洞察"

# 会员说「记住……」必记；这些词让一条原话成为洞察候选（扫描历史时用）。
INSIGHT_SIGNAL = re.compile(
    r"记住|以后|永远|都这样|固定|长期|每次|总是|一直|不要|不能|不许|不准|必须|一定要|记得|"
    r"习惯|讨厌|我喜欢|我不喜欢|禁止|别再|别用|别写|别说|别拍|别发|别把|别让|别给|别加|别做|"
    r"我一般|我通常|我只会|我只用"
)

# 会员说这些词时，这条洞察是长期规则（与采访的识别口径一致，另加「长期」「总是」「每次」「一直」）。
LONG_TERM_PATTERN = re.compile(r"以后|永远|都这样|固定|一直这样|长期|今后|往后|每次|总是|一直")

# 一条原话最多记这么多个字；太长的对话消息截短，免得一页被撑爆。
QUOTE_LIMIT = 500

# 标题从原话里截这么多个字。
TITLE_LIMIT = 28

# 记进大脑时的类别；会员/agent 也可以写别的，不限制成这些。
CATEGORIES = ("要求", "判断", "偏好", "禁忌", "言传身教")

# 长期规则按内容落到本体页的默认栏目（没明确给 --写回 时用）。
STYLE_WORDS = ("语气", "口吻", "说话", "表达", "称呼", "用词", "短句", "长句", "口头禅", "风格", "文案", "开头", "结尾", "讲法")
FORBIDDEN_WORDS = ("禁止", "别用", "不要用", "不能说", "不能碰", "题材禁区", "不要拍", "不要发")
BUSINESS_WORDS = ("卖什么", "卖给谁", "客户", "收费", "报价", "交付", "产品", "服务", "生意", "接单", "订单", "价格", "定价")
ACCOUNT_WORDS = ("账号", "平台", "发布", "更新", "定位", "视频号", "抖音", "小红书", "粉丝", "主页", "晚上", "早上", "每周", "每天")


class DongchaError(Exception):
    """这一趟我的洞察做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Insight:
    """刚记下或已存在的一条洞察。"""

    serial: str
    title: str
    quote: str
    category: str
    date: str
    rule: str
    path: Path
    writeback: str = ""

    @property
    def label(self) -> str:
        prefix = f"{self.serial} " if self.serial else ""
        return f"{prefix}《{self.title}》（{self.category} · {self.rule} · {self.date}）"


@dataclass(frozen=True)
class ScanReport:
    """一次历史对话扫描的结果：找到的候选、写了几条、读不了的记录。"""

    candidates: list[Insight]
    saved: int
    duplicates: int
    files: dict[str, int]
    found_messages: dict[str, int]
    unreadable: list[str]


def clean_quote(value: str) -> str:
    """把一段原话压成一行并截短；空的就报错。"""
    text = " ".join(str(value).split())
    if not text:
        raise DongchaError("要记的原话是空的：写一句会员说过的要求、判断或习惯。")
    if len(text) > QUOTE_LIMIT:
        text = text[:QUOTE_LIMIT].rstrip() + "…"
    return text


_ATTACHMENT_WRAPPER = "# Files mentioned by the user:"
_MY_REQUEST = "## My request:"
_IMAGE_BLOCK = re.compile(r"<image\b[^>]*>.*?</image>", re.DOTALL | re.IGNORECASE)


def normalize_history_request(value: str) -> str | None:
    """取出历史消息里真正由用户写的要求，跳过 Codex 注入的技能和附件包装。"""
    text = str(value or "").strip()
    if text.startswith(
        (
            "# Browser comments:",
            "<external_browser_tabs>",
            "<environment_context>",
            "<codex_internal_context",
            "<external_goal_objective>",
            "<external_codex_apps_writing_block_edits>",
            "<turn_aborted>",
            "<skill>",
            "# AGENTS.md",
        )
    ):
        return None
    if not text or text.startswith("<skill>") or "<skill>" in text[:500]:
        return None
    if text.startswith(_ATTACHMENT_WRAPPER):
        if _MY_REQUEST not in text:
            return None
        text = text.split(_MY_REQUEST, 1)[1].strip()
    text = _IMAGE_BLOCK.sub(" ", text)
    # 历史 Markdown 转义不应当出现在“会员原话”里。
    text = re.sub(r"\\([\\`*{}\[\]()#+\-.!_>~:])", r"\1", text)
    text = " ".join(text.split()).strip()
    if not text or text.startswith(("<environment_context>", "<skill>", "# AGENTS.md")):
        return None
    return text


def title_of(quote: str) -> str:
    """条目标题：原话的前几个字；太短就照原样。"""
    text = " ".join(quote.split())
    if len(text) <= TITLE_LIMIT:
        return text
    return text[:TITLE_LIMIT].rstrip() + "…"


def is_long_term(quote: str, explicit: bool = False) -> bool:
    return explicit or LONG_TERM_PATTERN.search(quote) is not None


def page_title(domain: str) -> str:
    """纠偏写回的那一页的中文名（用于洞察页里「写回」的说明）。"""
    if domain not in brain.CORRECTABLE_DOMAINS:
        known = "、".join(brain.CORRECTABLE_DOMAINS)
        raise DongchaError(f"不认识写回的本体页：{domain}。可以写的是：{known}。")
    return brain.CORRECTABLE_DOMAINS[domain][1]


def parse_target(target: str) -> tuple[str, str]:
    """解析 --写回 的值：域.栏目，返回（域，栏目）。中英文句点都认。"""
    clean = target.strip()
    if "．" in clean and "." not in clean:
        domain, _, field = clean.partition("．")
    else:
        domain, _, field = clean.partition(".")
    domain = domain.strip().lower()
    field = field.strip()
    if not domain or not field:
        raise DongchaError("--写回 要写成「域.栏目」，例如 pinwei.语气、shengyi.卖什么、zhanghao.定位、user.偏好。")
    if domain not in brain.CORRECTABLE_DOMAINS:
        known = "、".join(brain.CORRECTABLE_DOMAINS)
        raise DongchaError(f"不认识写回的本体页：{domain}。可以写的是：{known}。")
    return domain, field


def infer_target(quote: str, category: str = "") -> tuple[str, str]:
    """长期规则没写 --写回 时，按原话内容和类别落到最贴近的本体页栏目。"""
    if category == "禁忌" or any(word in quote for word in FORBIDDEN_WORDS):
        return "pinwei", "题材禁区"
    if any(word in quote for word in STYLE_WORDS):
        return "pinwei", "语气"
    if any(word in quote for word in BUSINESS_WORDS):
        if "交付" in quote:
            return "shengyi", "怎么交付"
        if "卖给谁" in quote or "客户" in quote:
            return "shengyi", "卖给谁"
        return "shengyi", "卖什么"
    if any(word in quote for word in ACCOUNT_WORDS):
        return "zhanghao", "定位"
    return "user", "偏好"


def writeback_label(domain: str, field: str) -> str:
    return f"{page_title(domain)} · {field}"


def serial_of(path: Path) -> str | None:
    """洞察页的编号：文件名 001.md 就是 001。"""
    matched = re.match(r"^(\d+)\.md$", path.name)
    return f"{int(matched.group(1)):03d}" if matched else None


def next_serial(home: Path) -> str:
    """下一次要用的编号：已有最大的编号加一，从 001 起。"""
    folder = brain.folder(home) / DOMAIN
    numbers = [int(matched.group(1)) for path in (folder.glob("*.md") if folder.is_dir() else []) if (matched := re.match(r"^(\d+)\.md$", path.name))]
    return f"{max(numbers, default=0) + 1:03d}"


def existing_quotes(home: Path) -> set[str]:
    """大脑里已经记过的原话（归一化后），给扫描去重用。"""
    folder = brain.folder(home) / DOMAIN
    if not folder.is_dir():
        return set()
    found: set[str] = set()
    for path in folder.glob("*.md"):
        quote = brain.read_field(path, "原话")
        if quote:
            found.add(" ".join(quote.split()))
    return found


def next_serial_preview(home: Path) -> str:
    return next_serial(home)


def _render_page(insight: Insight, project: str, conversation: str, source: str, serial: str) -> str:
    fields: dict[str, str] = {
        "页面": "洞察",
        "编号": serial,
        "标题": insight.title,
        "类别": insight.category,
        "日期": insight.date,
        "规则": insight.rule,
        "来源": source,
        "原话": insight.quote,
    }
    if project:
        fields["项目"] = project
    if conversation:
        fields["对话"] = conversation
    if insight.writeback:
        fields["写回"] = insight.writeback
    details = [
        f"类别：{insight.category}",
        f"日期：{insight.date}",
        f"规则：{insight.rule}",
        f"来源：{source}",
    ]
    if project:
        details.append(f"项目：{project}")
    if conversation:
        details.append(f"对话：{conversation}")
    if insight.writeback:
        details.append(f"写回：{insight.writeback}")
    timeline = [f"{insight.date} 记下：{insight.category}，{insight.rule}" + (f"；写回{insight.writeback}" if insight.writeback else "")]
    return brain.page(
        fields,
        f"洞察：{insight.title}",
        "会员在对话里说过的要求、判断或习惯。",
        [("原话", [f"> {insight.quote}"]), ("说明", details)],
        timeline,
    )


def record(
    home: Path,
    quote: str,
    *,
    category: str = "要求",
    project: str = "",
    conversation: str = "",
    date: str = "",
    long_term: bool | None = None,
    write_target: str = "",
    write_value: str = "",
    source: str = "对话",
    already_written: str = "",
) -> Insight:
    """记下一条洞察，一条一页；长期规则同时经纠偏写回本体页。返回记下的那条洞察。"""
    text = clean_quote(quote)
    clean_category = " ".join(category.split()) or "要求"
    clean_project = project.strip()
    clean_conversation = conversation.strip()
    clean_source = source.strip() or "对话"
    day = date.strip() or brain.today()
    explicit_long = bool(long_term) if long_term is not None else False
    rule_long = is_long_term(text, explicit_long)
    rule = "长期规则" if rule_long else "单次"

    brain.make_skeleton(home)
    serial = next_serial(home)

    domain = field = ""
    label = ""
    if already_written:
        if "." in already_written:
            domain, _, field = already_written.partition(".")
            try:
                label = writeback_label(domain, field)
            except DongchaError:
                label = already_written
        else:
            label = already_written
    elif rule_long:
        if write_target.strip():
            domain, field = parse_target(write_target)
        else:
            domain, field = infer_target(text, clean_category)
        label = writeback_label(domain, field)

    insight = Insight(
        serial=serial,
        title=title_of(text),
        quote=text,
        category=clean_category,
        date=day,
        rule=rule,
        path=brain.folder(home) / DOMAIN / f"{serial}.md",
        writeback=label,
    )
    page = _render_page(insight, clean_project, clean_conversation, clean_source, serial)
    try:
        insight.path.parent.mkdir(parents=True, exist_ok=True)
        brain.write(insight.path, page)
    except OSError as error:
        raise DongchaError(f"洞察没写进大脑（{error.strerror or error}）。看看家目录是不是有写入权限。") from error

    # 每条洞察至少归到一个能反复引用的主题里；做不到不能反过来丢掉刚记下的原话。
    group = label
    if not group:
        try:
            target_domain, target_field = infer_target(text, clean_category)
            group = writeback_label(target_domain, target_field)
        except DongchaError:
            group = ""
    if group:
        try:
            node = knowledge.ensure_node(home, title=group, kind="主题")
            knowledge.connect(
                home,
                source=f"{DOMAIN}/{serial}",
                relation="属于",
                target=node.id,
                evidence=f"洞察 {serial} 原话：{text}",
                source_name=clean_source,
            )
        except (knowledge.KnowledgeError, OSError):
            pass

    if rule_long and domain and field and not already_written:
        value = write_value.strip() or text
        try:
            brain.correct(home, domain, field, value, long_term=True, note=f"我的洞察 {serial}")
        except brain.BrainError as error:
            raise DongchaError(
                f"洞察已记下（{insight.path.name}），但写回本体没成功：{error}。"
                "照实告诉会员；写回可以用采访的 --correct 补上。"
            ) from error
    return insight


# ---- 扫历史对话：本机 Claude Code / Codex，只看会员自己的话 ----


def _date_of(value: object) -> str:
    text = str(value or "").strip()
    matched = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if matched:
        return matched.group(1)
    return brain.today()


def _claude_said(path: Path) -> Iterator[tuple[str, str, str]]:
    """一份 Claude Code 会话里会员自己说的话：（原话，日期，对话标识）。"""
    for line in diagnose.lines_of(path):
        if b'"type":"user"' not in line and b'"type": "user"' not in line:
            continue
        if diagnose.has(line, *diagnose.NOT_MEMBER_WORDS) or not diagnose.has(line, *diagnose.MESSAGE_SHAPES):
            continue
        row = diagnose.parse(line)
        if not isinstance(row, dict) or row.get("type") != "user" or row.get("isSidechain") or row.get("isCompactSummary"):
            continue
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not diagnose.spoken_by_member(row, content):
            continue
        text = diagnose.member_text(content if isinstance(content, str) else diagnose.block_text(content))
        if not text:
            continue
        session = str(row.get("sessionId") or path.stem)
        yield text, _date_of(row.get("timestamp")), session[:8]


def _codex_said(path: Path) -> Iterator[tuple[str, str, str]]:
    """一份 Codex 会话里会员自己说的话：（原话，日期，对话标识）。"""
    session = path.stem[-8:] if len(path.stem) >= 8 else path.stem
    for line in diagnose.lines_of(path):
        if not any(needle in line for needle in (b'"role":"user"', b'"role": "user"', b"user_message")):
            continue
        row = diagnose.parse(line)
        if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
            continue
        kind = row.get("type")
        payload: dict[str, object] = row["payload"]
        text = ""
        if kind == "event_msg" and payload.get("type") == "user_message":
            text = str(payload.get("message", ""))
        elif kind == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
            text = diagnose.block_text(payload.get("content"))
        text = text.strip()
        if not text or text.startswith(diagnose.CODEX_INJECTED):
            continue
        yield text, _date_of(row.get("timestamp")), session


def _source_files(home: Path) -> list[tuple[str, list[Path], Callable[[Path], Iterator[tuple[str, str, str]]]]]:
    return [
        ("Claude Code", diagnose.claude_files(home), _claude_said),
        ("Codex", diagnose.codex_files(home), _codex_said),
    ]


def history_candidates(home: Path) -> tuple[list[dict[str, str]], dict[str, int], dict[str, int], list[str]]:
    """扫本机历史对话，只留像要求、判断的会员原话；返回（候选，读取份数，找到的话数，读不了的说明）。"""
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    files_count: dict[str, int] = {}
    messages_count: dict[str, int] = {}
    unreadable: list[str] = []
    for name, files, reader in _source_files(home):
        files_count[name] = 0
        messages_count[name] = 0
        for path in files:
            try:
                messages = list(reader(path))
            except (OSError, ValueError) as error:
                reason = getattr(error, "strerror", None) or str(error) or type(error).__name__
                unreadable.append(f"{name} 有 1 份记录读不了（{reason}），这一份跳过。")
                continue
            files_count[name] += 1
            messages_count[name] += len(messages)
            for raw, day, session in messages:
                normalized = normalize_history_request(raw)
                if normalized is None:
                    continue
                text = " ".join(normalized.split())
                if len(text) < 3 or text.startswith("/"):
                    continue
                if INSIGHT_SIGNAL.search(text) is None:
                    continue
                cleaned = clean_quote(text)
                key = " ".join(cleaned.split())
                if key in seen:
                    continue
                seen.add(key)
                found.append({"原话": cleaned, "日期": day, "来源": name, "会话": session})
    return found, files_count, messages_count, unreadable


def scan_history(home: Path, *, preview: bool = False) -> ScanReport:
    """兼容旧入口：扫描只生成候选，不再自动创建“一条消息一页”的正式洞察。"""
    from . import source_candidates

    extracted, unreadable = source_candidates.extract_history(home)
    if preview:
        return ScanReport(
            [
                Insight(
                    serial="",
                    title=title_of(item.text),
                    quote=item.text,
                    category="候选",
                    date=item.date,
                    rule="待整理",
                    path=Path(),
                )
                for item in extracted
            ],
            0,
            0,
            {},
            {},
            unreadable,
        )
    report = source_candidates.scan_and_store(home, home.expanduser() / ".mmb" / "candidates" / "history.json")
    return ScanReport([], 0, report.unchanged, {}, {}, list(report.unreadable))


def list_insights(home: Path) -> list[Insight]:
    """大脑里已有的洞察，新的在前。"""
    folder = brain.folder(home) / DOMAIN
    if not folder.is_dir():
        return []
    found: list[Insight] = []
    for path in folder.glob("*.md"):
        serial = serial_of(path)
        if serial is None:
            continue
        quote = brain.read_field(path, "原话") or brain.read_field(path, "标题") or path.stem
        found.append(
            Insight(
                serial=serial,
                title=brain.read_field(path, "标题") or title_of(quote),
                quote=quote,
                category=brain.read_field(path, "类别") or "要求",
                date=brain.read_field(path, "日期") or "",
                rule=brain.read_field(path, "规则") or "单次",
                path=path,
                writeback=brain.read_field(path, "写回") or "",
            )
        )
    found.sort(key=lambda one: (-int(one.serial), one.serial))
    return found


def count(home: Path) -> int:
    """我的洞察条数（本体页设定卡的数据来源）。"""
    folder = brain.folder(home) / DOMAIN
    if not folder.is_dir():
        return 0
    return sum(1 for path in folder.glob("*.md") if serial_of(path) is not None)


# ---- 命令行 ----


USAGE = (
    "用法：python3 dongcha.py add \"原话\" [--类别 要求] [--项目 p001] [--对话 场合] [--长期] [--写回 域.栏目]\n"
    "      python3 dongcha.py scan [--只看]     扫本机 Claude Code / Codex 的历史对话，提取会员自己的要求与判断\n"
    "      python3 dongcha.py list             列出大脑里已有的洞察\n"
    "\n"
    "当场听到会员的要求、判断或「记住……」：用 add 记一条；会员说「以后 / 永远 / 都这样」是长期规则，\n"
    "会自动经纠偏写回本体页；没写 --写回 时按内容落到对应的本体页栏目。\n"
    "\n"
    "选项：\n"
    "  --类别 类别           要求、判断、偏好、禁忌、言传身教（默认「要求」）\n"
    "  --项目 编号           这条洞察是在哪个项目里说的（可选）\n"
    "  --对话 场合           是在哪次对话或哪件事里说的（可选）\n"
    "  --来源 来源           来源，默认「对话」\n"
    "  --长期                明确按长期规则处理（脚本也会自动识别「以后 / 永远 / 都这样」等词）\n"
    "  --写回 域.栏目        长期规则写回本体页的哪一栏，例如 pinwei.语气、shengyi.卖什么、zhanghao.定位、user.偏好\n"
    "  --写回值 新值         写回本体页用的值（默认用原话）\n"
    "  --只看                跟 scan 一起用：只列出找到哪些，先不写进大脑\n"
    "  -h, --help            看这份用法说明\n"
)


def parse_args(argv: Sequence[str]) -> object:
    from .usage import Parser

    parser = Parser(prog="python3 dongcha.py", usage_text=USAGE, entry="python3 dongcha.py")
    parser.add_argument("command", choices=("add", "scan", "list"), metavar="动作", help="add / scan / list")
    parser.add_argument("text", nargs="*", metavar="原话", help="add 后面跟会员的原话")
    parser.add_argument("--类别", dest="category", default="要求", metavar="类别", help="要求 / 判断 / 偏好 / 禁忌 / 言传身教")
    parser.add_argument("--项目", dest="project", default="", metavar="编号", help="在哪个项目里说的")
    parser.add_argument("--对话", dest="conversation", default="", metavar="场合", help="在哪次对话或哪件事里说的")
    parser.add_argument("--来源", dest="source", default="对话", metavar="来源", help="来源")
    parser.add_argument("--长期", dest="long_term", action="store_true", help="按长期规则处理")
    parser.add_argument("--写回", dest="write_target", default="", metavar="域.栏目", help="长期规则写回本体页的哪一栏")
    parser.add_argument("--写回值", dest="write_value", default="", metavar="新值", help="写回本体页的值")
    parser.add_argument("--只看", dest="preview", action="store_true", help="scan 时只列表不写入")
    return parser.parse_intermixed_args(list(argv))


def _scan_summary(report: ScanReport, home: Path) -> str:
    lines = ["MMB 我的洞察：扫过本机 Claude Code 与 Codex 的历史对话，只看会员自己说的话；内容只留在这台电脑的大脑里。"]
    any_files = any(count_value for count_value in report.files.values())
    if not any_files:
        lines.append("没有找到 Claude Code 或 Codex 的历史对话。")
    for name in ("Claude Code", "Codex"):
        files = report.files.get(name, 0)
        messages = report.found_messages.get(name, 0)
        if files or messages:
            lines.append(f"  {name}：读过 {files} 份对话，会员说了 {messages} 句。")
    if report.candidates:
        if report.saved:
            lines += ["", f"找到 {len(report.candidates)} 条还没记过的要求或判断："]
            for item in report.candidates:
                lines.append(f"  - {item.label}")
            lines += ["", f"已记下 {report.saved} 条洞察到大脑的「我的洞察」。"]
            for item in report.candidates:
                if item.writeback:
                    lines.append(f"  - {item.serial} 写回 {item.writeback}")
        else:
            lines += ["", f"找到 {len(report.candidates)} 条还没记过的要求或判断（这次先只看，没有写入）："]
            for item in report.candidates:
                lines.append(f"  - {item.label}")
        if report.duplicates:
            lines.append(f"另有 {report.duplicates} 条之前已经记过，跳过。")
    else:
        lines.append("没有找到还没记过的要求或判断。")
        if report.duplicates:
            lines.append(f"之前已经记过 {report.duplicates} 条，这次跳过。")
    if report.unreadable:
        lines += ["", "读不了的记录：", *[f"  - {note}" for note in report.unreadable]]
    lines += ["", "接下来：把这些洞察用大白话告诉会员；会员要改哪条，可在采访里当场纠偏。"]
    return "\n".join(lines)


def run(home: Path, argv: Sequence[str]) -> int:
    """我的洞察的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        if not argv:
            insights = list_insights(home)
            if not insights:
                print("MMB 我的洞察：大脑里还没有记下洞察。当场听到会员的要求、判断时用 add 记一条；会员说「记住……」必记。")
                return 0
            print("MMB 我的洞察：大脑里已经记下的洞察（新的在前）：")
            for item in insights:
                print(f"  - {item.label}" + (f"；写回 {item.writeback}" if item.writeback else ""))
            return 0
        args = parse_args(argv)
        command = getattr(args, "command")
        if command == "add":
            quote = " ".join(getattr(args, "text")).strip()
            if not quote:
                raise DongchaError('add 后面要跟会员的原话，例如：python3 dongcha.py add "以后都用短句" --类别 要求。')
            from . import source_candidates

            conversation = str(getattr(args, "conversation"))
            project = str(getattr(args, "project"))
            category = str(getattr(args, "category"))
            anchor = hashlib.sha256(f"{conversation}\0{project}\0{quote}".encode("utf-8")).hexdigest()[:16]
            candidate = source_candidates.store_text_candidate(
                home,
                quote,
                source=str(getattr(args, "source") or "Skill"),
                source_id="技能对话",
                message_id=anchor,
                location=conversation or "技能对话",
                kind="技能对话素材",
            )
            if candidate is None:
                print("MMB 长脑子：这句话清理后为空，没有放进候选。")
                return 0
            print(f"MMB 长脑子：已把「{category}」放进候选库，编号 {candidate.id}。")
            print("  还没有写成正式洞察；请用 /mmb-zhangnaozi 按含义归并、确认、标任务或忽略。")
            print(f"  对话位置：{conversation or '未记录'}" + (f"；项目：{project}" if project else ""))
            return 0
        if command == "scan":
            from . import source_candidates

            preview = bool(getattr(args, "preview"))
            if preview:
                rows, unreadable = source_candidates.extract_history(home)
                print(f"MMB 长脑子：找到 {len(rows)} 条清洗后的历史候选（只查看，没有写入）。")
            else:
                report = source_candidates.scan_and_store(home, home / ".mmb" / "candidates" / "history.json")
                print(
                    f"MMB 长脑子：候选库新增 {report.new} 条、更新 {report.updated} 条、未变 {report.unchanged} 条；"
                    "没有写入正式事实或洞察。请到 Agent 里使用 /mmb-zhangnaozi 整理。"
                )
                unreadable = list(report.unreadable)
            if unreadable:
                print(f"另有 {len(unreadable)} 份记录没有读到；没有把不完整内容写进候选。")
            return 0
        if command == "list":
            insights = list_insights(home)
            if not insights:
                print("MMB 我的洞察：大脑里还没有记下洞察。")
                return 0
            print(f"MMB 我的洞察：大脑里已经记下 {len(insights)} 条洞察（新的在前）：")
            for item in insights:
                print(f"  - {item.label}" + (f"；写回 {item.writeback}" if item.writeback else ""))
            return 0
        raise DongchaError("动作只能是 add、scan 或 list。")
    except DongchaError as error:
        print(f"问题：{error}")
        return 1
    except brain.BrainError as error:
        print(f"问题：读写大脑时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：我的洞察出了没料到的错（{type(error).__name__}: {error}）。")
        return 1


def main(argv: Sequence[str] | None = None) -> int:
    return run(Path.home(), sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
