"""飞书资料的读取：凡涉及飞书的访问与操作，一律经飞书官方的命令行工具 lark CLI（ADR-0013）。

会员在采访里发来飞书文档链接（可以夹在一段话里），这里把它们认出来、经子进程运行 lark-cli 把文档
读进来，存进大脑的「资料」页（brain/ziliao/）。MMB 自己不直接发任何网络请求、不开网页、不做浏览器
自动化；账号、授权、权限由飞书官方与 lark CLI 自己引导会员完成——读不了时，把 lark CLI 自己给的
说明原样带给会员，不另编一套引导。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import brain, redact, tools
from .links import show
from .text import flatten

# 飞书官方的命令行工具：MMB 凡涉及飞书的访问与操作都经它（ADR-0013）。
CLI = "lark-cli"
# 它的主页与说明里写的安装命令——本机没装时直接列出来方便安装。
CLI_HOME = "https://github.com/larksuite/cli"
CLI_INSTALL = "npx @larksuite/cli@latest install"

# 等 lark CLI 回话最多多少秒（总超时）。环境变量 MMB_LARK_TIMEOUT 只给测试调短用，会员不用管。
WAIT_SECONDS = 60

# 大脑里的目录与页面的类型名。
DOMAIN = "ziliao"
SOURCE = "飞书"
PAGE_TYPE = "资料"

# 认出来的飞书东西各叫什么、读不读得了：路径的第一段（或直接给的 token）→（类型名、讲给会员听的说法、现在读得了吗）。
# 类型名进 frontmatter 的「类型」与页面文件名；说法进回报与时间线。表格 / 多维表格 / 妙记认得出来、现在读不了。
KINDS: dict[str, tuple[str, str, bool]] = {
    "docx": ("文档", "飞书文档", True),
    "docs": ("旧版文档", "飞书旧版文档", True),
    "wiki": ("知识库", "飞书知识库页面", True),
    "token": ("文档", "飞书文档", True),
    "sheets": ("表格", "飞书表格", False),
    "base": ("多维表格", "飞书多维表格", False),
    "minutes": ("妙记", "飞书妙记", False),
}

# 认不出的飞书链接（可能是短链，或者是现在还不认识的类型）。
UNKNOWN = ("认不出", "", False)

# 一段话里的飞书链接：域名认 *.feishu.cn、*.feishu.com、*.larksuite.com，带不带协议都认。
# 前面不能紧挨着字母数字、网址里的那些符号或 @——那样就成了别处地址（或邮箱）里的一段。
# 链接到空白、引号、括号、中英文标点或汉字为止（飞书的网址里不会有汉字）。
FEISHU_URL = re.compile(
    r"(?<![A-Za-z0-9.+_/@-])(https?://)?"
    r"((?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)*(?:feishu\.cn|feishu\.com|larksuite\.com))"
    r"(/[^\s<>\"'，。；、！？（）「」『』【】《》,㐀-䶿一-鿿豈-﫿]*)?",
    re.IGNORECASE,
)

# 链接路径上的类型与 token：/docx/xxx、/wiki/xxx、/sheets/xxx……
PATH_KIND = re.compile(r"^/(docx|docs|wiki|sheets|base|minutes)/([A-Za-z0-9]+)")

# 直接给一个文档 token 也认，但只在「整段话就是这一个 token」时（20–30 位字母数字）。
BARE_TOKEN = re.compile(r"[A-Za-z0-9]{20,30}")

# 标题在正文第一行的 <title>…</title> 里。
TITLE = re.compile(r"^\s*<title>(.*?)</title>\s*$", re.DOTALL)

# 数大约多少字时先去掉的东西：飞书自己的标签、markdown 链接与图片里的网址、排版的记号、空白。
TAG = re.compile(r"<[^<>\n]*>")  # 飞书自己的标签都在一行里；正文里代码块的小于号不跨行乱吃
LINKED = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")  # 链接与图片：只留方括号里的字，网址不算字
MARKDOWN = (
    re.compile(r"(?m)^\s{0,3}#{1,6}\s*"),  # 标题的井号
    re.compile(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+"),  # 列表的符号
    re.compile(r"(?m)^\s*>\s?"),  # 引用
    re.compile(r"[|`*_~]+"),  # 表格的竖线、强调、行内代码的记号
)
WHITESPACE = re.compile(r"\s+")

BODY_HEADING = "## 正文"
INTRO = (
    "从飞书取回的一份资料：正文是 lark CLI 给的 markdown，原样放在下面"
    "（飞书自己的标签、图片链接都没动）。同一份文档再读一次会更新这一页，不另起一页。"
)


class FeishuError(Exception):
    """这一次读不成。消息是给会员和 agent 看的中文。"""


@dataclass(frozen=True)
class Target:
    """一段话里认出来的一处飞书东西。"""

    kind: str  # docx / docs / wiki / token（读得了的），或 sheets / base / minutes / other（读不了的）
    label: str  # 给会员看的类型名：文档 / 旧版文档 / 知识库 / 表格 / 多维表格 / 妙记 / 认不出
    phrase: str  # 讲给会员听的「这一份是什么」：飞书文档 / 飞书知识库页面……（认不出的为空）
    readable: bool  # 现在读得了吗
    link: str  # 交给 lark CLI 的 --doc：去掉查询参数的链接，或会员直接给的 token
    token: str  # 文档 token（链接路径上的那一段，或会员直接给的 token）

    @classmethod
    def named(cls, kind: str, link: str, token: str) -> Target:
        """按种类起个名字：类型名、说法、读不读得了都从 KINDS 里来。"""
        label, phrase, readable = KINDS.get(kind, UNKNOWN)
        return cls(kind=kind, label=label, phrase=phrase, readable=readable, link=link, token=token)


@dataclass(frozen=True)
class Fetched:
    """lark CLI 读回来的一份文档。"""

    content: str
    title: str
    document_id: str
    revision: str


@dataclass(frozen=True)
class Snapshot:
    """要落到资料页上的一次读取：frontmatter 字段、飞书给的正文、时间线里要追加的那一行。"""

    fields: Mapping[str, str]
    content: str
    entry: str

    @property
    def title(self) -> str:
        return self.fields["标题"]


@dataclass
class Outcome:
    """一处飞书东西的处理结果。"""

    target: Target
    title: str = ""
    words: int = 0
    page: Path | None = None  # 读到了存到哪一页；同步里没读到时是原来那一页（给会员认出是哪份）
    fresh: bool = False  # 这一页是不是这次新建的
    reason: str = ""  # 没读到时给会员看的原因
    missing_tool: bool = False  # 没读成是因为这台电脑没装 lark CLI
    ok: bool = False


@dataclass(frozen=True)
class Report:
    """一次读飞书资料的结果：给 agent 看的几句话，加上要不要记进工作日志。"""

    head: str
    lines: tuple[str, ...]
    ok: bool
    log: str  # 工作日志里记的那一句；一份都没读到（或没有可重读的）时是空字符串


# ---- 认链接 ----


def find(text: str) -> list[Target]:
    """从一段话里认出全部飞书东西，按出现的先后排好；同一处只算一次。

    整段话就是一个文档 token 时才按 token 认——在一段话里不做裸 token 猜测，免得把普通英文词当成文档。
    """
    whole = text.strip()
    if BARE_TOKEN.fullmatch(whole):
        return [Target.named("token", whole, whole)]
    found: list[Target] = []
    seen: set[str] = set()
    for match in FEISHU_URL.finditer(text):
        scheme = (match.group(1) or "https://").lower().rstrip("/")
        host = match.group(2).lower()
        path = (match.group(3) or "").split("?", 1)[0].split("#", 1)[0].rstrip(".,;:!?)\"'")
        if not path.strip("/"):
            continue  # 只有域名、没有路径：不是一份能读的东西，不打扰会员
        kind = PATH_KIND.match(path)
        if kind is None:
            target = Target.named("other", f"{scheme}//{host}{path}", "")
        else:
            name = kind.group(1).lower()
            token = kind.group(2)
            target = Target.named(name, f"https://{host}/{name}/{token}", token)
        if target.link not in seen:
            seen.add(target.link)
            found.append(target)
    return found


# ---- 经 lark CLI 读一份文档 ----


def locate() -> Path | None:
    """这台电脑上的 lark CLI；找不到返回 None。

    走 tools.find_tool：先看 PATH，macOS 上再补查 Homebrew 的目录（从 Finder 启动的 AI 软件常拿不到登录 shell 的 PATH）。
    """
    found = tools.find_tool(CLI)
    return Path(found) if found else None


def wait_limit() -> int:
    """等 lark CLI 回话最多多少秒：默认 60；环境变量只给测试把等待调短，会员不用管。"""
    raw = os.environ.get("MMB_LARK_TIMEOUT", "").strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else WAIT_SECONDS


def fetch(cli: Path, target: Target) -> Fetched:
    """经 lark CLI 读一份文档：以 JSON 里的 ok 为准，别只看退出码。读不成时抛 FeishuError。"""
    limit = wait_limit()
    try:
        done = subprocess.run(
            [str(cli), "docs", "+fetch", "--doc", target.link, "--doc-format", "markdown", "--as", "user"],
            # 不给它标准输入：它想弹出交互式的确认也读不到东西，只能照常回一段说明（或者被超时收掉），不会把会员卡住
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=limit,
        )
    except subprocess.TimeoutExpired as error:
        raise FeishuError(f"等飞书返回等了 {limit} 秒没等到，这次没读成。网络卡住的话过一会儿再试。") from error
    except OSError as error:
        raise FeishuError(
            f"飞书的命令行工具启动不了（{error.strerror or error}）。先确认它能直接运行 {CLI} --version，装好了再试。"
        ) from error
    envelope = envelope_of(done.stdout) or envelope_of(done.stderr)
    if envelope is None:
        raise FeishuError(unreadable(done))
    ok = envelope.get("ok")
    if ok is False:
        raise FeishuError(refused(envelope.get("error")))
    if ok is not True:
        raise FeishuError(unreadable(done))
    return document_of(envelope, done)


def envelope_of(text: str) -> dict[str, Any] | None:
    """一段输出里的 JSON 对象：整段就是 JSON 最好；前后夹着别的提示行时只认第一个 { 到最后一个 }。

    认不出来返回 None（交给调用方如实说看不懂）。
    """
    stripped = text.strip()
    if not stripped:
        return None
    start, end = stripped.find("{"), stripped.rfind("}")
    candidates = [stripped] if start < 0 or end <= start else [stripped, stripped[start : end + 1]]
    for candidate in candidates:
        if not candidate.startswith("{"):
            continue
        try:
            loaded: Any = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(loaded, dict):
            found: dict[str, Any] = loaded
            return found
    return None


def document_of(envelope: Mapping[str, Any], done: subprocess.CompletedProcess[str]) -> Fetched:
    """从成功的信封里取正文、文档 ID 与版本号；取不出来就说看不懂。"""
    data = envelope.get("data")
    document = data.get("document") if isinstance(data, Mapping) else None
    content = document.get("content") if isinstance(document, Mapping) else None
    if not isinstance(content, str):
        raise FeishuError(unreadable(done, "飞书说读到了，但回的内容里没有正文"))
    document_id = document.get("document_id") if isinstance(document, Mapping) else None
    revision = document.get("revision_id") if isinstance(document, Mapping) else None
    return Fetched(
        content=content,
        title=title_of(content),
        document_id=document_id if isinstance(document_id, str) else "",
        revision=str(revision) if isinstance(revision, (int, str)) and not isinstance(revision, bool) else "",
    )


def refused(error: Any) -> str:
    """飞书明确说读不了：把它的说明原样带给会员（错误说明与排查建议链接）。

    这里不过 redact：那段话是飞书写给会员本人的；排查建议链接带着 `keyword=…` 这类参数，
    redact 会把它的值当成钥匙抹掉、链接就断了（ADR-0013「为什么读不了时那段说明不过 redact」）。
    """
    lines = ["飞书没让读这份文档，下面是飞书给的说明："]
    said: list[str] = []
    if isinstance(error, Mapping):
        message = error.get("message")
        troubleshooter = error.get("troubleshooter")
        if isinstance(message, str) and message.strip():
            said.append(message.strip())
        if isinstance(troubleshooter, str) and troubleshooter.strip():
            said.append(troubleshooter.strip())
        if not said:
            code = error.get("code")
            said.append(
                f"飞书没有说明原因（错误类型：{error.get('type') or '没写'}，代码：{code if code is not None else '没写'}）。"
            )
    if not said:
        said.append("飞书没有说明原因。")
    return "\n".join(lines + said)


def unreadable(done: subprocess.CompletedProcess[str], why: str = "") -> str:
    """lark CLI 回的不是能认出来的 JSON：如实说，并附上头几百个字（先抹掉钥匙之类再给）。

    标准输出只有空白时看错误输出：真正的话可能写在那边。
    """
    lines = ["飞书的工具回了一段看不懂的内容" + (f"（{why}）" if why else "") + "，这次没读成。"]
    head = ""
    for said in (done.stdout, done.stderr):
        head = redact.scrub(said or "", 300)
        if head:
            break
    if head:
        lines.append(f"它回的是：{head}")
    else:
        lines.append(f"它什么都没回（退出码 {done.returncode}）。")
    return "\n".join(lines)


def title_of(content: str) -> str:
    """标题取正文第一行 <title>…</title> 里的字；没有就写「未命名文档」。"""
    first = next((line for line in content.splitlines() if line.strip()), "")
    found = TITLE.match(first)
    title = found.group(1).strip() if found else ""
    return title or "未命名文档"


def word_count(content: str) -> int:
    """大约多少字：去掉 <title> 那一行、飞书的标签、链接网址、排版的记号与空白之后，数剩下的字符。"""
    lines = content.splitlines()
    at = next((index for index, line in enumerate(lines) if line.strip()), None)
    if at is not None and TITLE.match(lines[at]):
        lines = [*lines[:at], *lines[at + 1 :]]
    text = TAG.sub("", LINKED.sub(r"\1", "\n".join(lines)))
    for marks in MARKDOWN:
        text = marks.sub("", text)
    return len(WHITESPACE.sub("", text))


# ---- 存进大脑的资料页 ----


def folder(home: Path) -> Path:
    """大脑里放资料页的目录。"""
    return brain.folder(home) / DOMAIN


def page_path(home: Path, target: Target) -> Path:
    """一份飞书文档一页：飞书-<类型>-<token>.md。"""
    return folder(home) / f"飞书-{target.label}-{target.token}.md"


def source_pages(home: Path) -> list[Path]:
    """大脑里来源是飞书的资料页，按文件名排好。"""
    root = folder(home)
    if not root.is_dir():
        return []
    return [page for page in sorted(root.glob("*.md")) if brain.read_field(page, "来源") == SOURCE]


def store(home: Path, target: Target, doc: Fetched, page: Path | None = None) -> tuple[Path, bool]:
    """把读回来的一份文档存进大脑的资料页；同一份文档再读时更新同一页，不另起页。

    返回（页面位置，这一页是不是这次新建的）。
    """
    words = word_count(doc.content)
    snapshot = Snapshot(
        fields={
            "页面": PAGE_TYPE,
            "来源": SOURCE,
            "标题": doc.title,
            "链接": redact.redact(target.link),  # 链接落盘前过 redact；查询参数在认链接时已经去掉了
            "类型": target.label,
            "版本": doc.revision,
            "取回日期": brain.today(),
            "文档ID": doc.document_id,
        },
        content=doc.content,
        entry=f"{brain.today()} 采访：经 lark CLI 取回{target.phrase}，约 {words} 字。",
    )
    spot = page or page_path(home, target)
    if spot.is_file():
        if brain.read_field(spot, "来源") != SOURCE:
            raise FeishuError(f"大脑里已经有一页 {show(spot)}，不是从飞书读进来的资料，这次没有动它。")
        try:
            old = spot.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            raise FeishuError(f"资料页 {show(spot)} 读不出来（{error.strerror or error}）。") from error
        text = refresh(old, snapshot)
        fresh = False
    else:
        text = build(snapshot)
        fresh = True
    try:
        brain.write(spot, text)
    except brain.BrainError as error:
        raise FeishuError(str(error)) from error
    return spot, fresh


def build(snapshot: Snapshot) -> str:
    """一页新的资料页：frontmatter + 标题与一句说明 + 飞书给的正文原样 + 底部时间线。

    正文这里不用 `brain.page`：它把每个小节渲染成一条一条的 `- ` 列表，存不了原样的 markdown；
    逐字稿那一页（带正文的）也是这么自己拼的。页面的几样零件（frontmatter、时间线标题）仍用 brain 里的。
    """
    parts = [
        brain.frontmatter(snapshot.fields),
        "",
        f"# 资料：{snapshot.title}",
        "",
        INTRO,
        "",
        BODY_HEADING,
        "",
        snapshot.content.rstrip(),
        "",
        brain.TIMELINE_HEADING,
        "",
        f"- {snapshot.entry}",
        "",
    ]
    return "\n".join(parts)


def refresh(old: str, snapshot: Snapshot) -> str:
    """同一份文档再读：更新 frontmatter 与正文，时间线追加一行；会员写在正文之外的段落一个字不动。

    正文里可能自带「## 时间线」这种小节（飞书文档里什么都可能有），所以页面的时间线认最底下那一个
    「## 时间线」；正文认最上面那一个「## 正文」（页面自己的在飞书正文之前）。
    """
    if brain.frontmatter_span(old.split("\n")) is None:
        raise FeishuError("这一页开头没有 frontmatter，可能被改坏了：这次没有动它。修回原来的样子（或把这一页挪走）再重读。")
    text = old
    for key, value in snapshot.fields.items():
        text = brain.set_field(text, key, value)
    lines = text.split("\n")
    body_at = heading_at(lines, BODY_HEADING)
    timeline_at = heading_at(lines, brain.TIMELINE_HEADING, last=True)
    if body_at is None or timeline_at is None or body_at >= timeline_at:
        raise FeishuError(
            "这一页认不出「## 正文」和「## 时间线」在哪，可能被改过：这次没有动它。"
            "修回原来的样子（或把这一页挪走）再重读。"
        )
    closing = brain.frontmatter_span(lines)
    assert closing is not None
    title_at = next((index for index in range(closing + 1, len(lines)) if lines[index].startswith("# ")), None)
    if title_at is not None:
        lines[title_at] = f"# 资料：{snapshot.title}"
    timeline = brain.append_timeline("\n".join(lines[timeline_at:]), snapshot.entry)
    return "\n".join([*lines[:body_at], BODY_HEADING, "", snapshot.content.rstrip(), "", *timeline.split("\n")])


def heading_at(lines: Sequence[str], heading: str, last: bool = False) -> int | None:
    """页面里某个小节标题那一行；last 时找最后一个（正文里可能自带一个同名小节）。"""
    found = [index for index, line in enumerate(lines) if line.strip() == heading]
    return (found[-1] if last else found[0]) if found else None


# ---- 一次读 / 一次同步 ----


def read(home: Path, text: str) -> Report:
    """读一段话里的飞书文档：逐个读、存进大脑，回报每一处读到了没有。"""
    brain.make_skeleton(home)
    targets = find(text)
    if not targets:
        return nothing_found()
    cli = locate()
    return reading_report([read_one(home, target, None, cli) for target in targets])


def sync(home: Path) -> Report:
    """把大脑里来源是飞书的资料逐份重读：更新内容、时间线追加一行，不另起页。"""
    brain.make_skeleton(home)
    pages = source_pages(home)
    if not pages:
        return Report(
            head="把读过的飞书资料重读了一遍：大脑里还没有读过的飞书资料，没什么可重读的。",
            lines=(),
            ok=True,
            log="",
        )
    cli = locate()
    outcomes = [sync_one(home, page, cli) for page in pages]
    return syncing_report(outcomes)


def sync_one(home: Path, page: Path, cli: Path | None) -> Outcome:
    """重读大脑里的一页资料：页面记着的链接认得出、读得了，就照它重读并写回同一页。"""
    kept = brain.read_field(page, "标题") or page.stem
    link = (brain.read_field(page, "链接") or "").strip()
    target = next(iter(find(link)), None) if link else None
    if target is None or not target.readable:
        return Outcome(
            target=target or Target.named("other", link, ""),
            title=kept,
            page=page,
            reason=(
                f"这一页记着的链接（{link or '没写'}）MMB 认不出来，没法重读；"
                "在飞书里打开这份文档、复制完整链接，重新发给 MMB 就行。"
            ),
        )
    outcome = read_one(home, target, page, cli)
    if not outcome.ok:
        outcome.title = kept  # 没读到时用页面原来的标题和位置认出是哪一份
        outcome.page = page
    return outcome


def read_one(home: Path, target: Target, page: Path | None, cli: Path | None) -> Outcome:
    """一处飞书东西：读得了就读、存；读不了的把原因说清楚。"""
    if target.kind == "other":
        return Outcome(
            target=target,
            reason=(
                "MMB 认不出这个飞书链接是哪一类（可能是短链，或者是现在还不认识的类型）。MMB 不展开短链："
                "请会员把文档的完整链接发来——在飞书里打开文档，复制浏览器地址栏里的那串地址。"
            ),
        )
    if not target.readable:
        return Outcome(
            target=target,
            reason=(
                f"这是一份{target.phrase}的链接：这一类现在只会读文档（新版文档、旧版文档、知识库页面），"
                f"{target.label}还读不了，这次没读。"
            ),
        )
    if cli is None:
        return Outcome(target=target, reason="这台电脑还没装飞书的命令行工具（lark CLI），这次没读。", missing_tool=True)
    try:
        doc = fetch(cli, target)
        stored, fresh = store(home, target, doc, page)
    except FeishuError as error:
        return Outcome(target=target, reason=str(error))
    return Outcome(
        target=target,
        title=doc.title,
        words=word_count(doc.content),
        page=stored,
        fresh=fresh,
        ok=True,
    )


def nothing_found() -> Report:
    """一段话里没有飞书东西可说：如实说，并说清认得哪些样子。"""
    lines = (
        "认得的是这些：文档链接（…/docx/…）、旧版文档链接（…/docs/…）、知识库页面链接（…/wiki/…），"
        "或者直接一个文档 token（20–30 位字母数字）。",
        "表格、多维表格、妙记的链接认得出来，但现在只会读文档；短链不展开，要请会员发完整链接。",
    )
    return Report(head="读飞书资料。这段话里没找到飞书链接——什么都没读。", lines=lines, ok=True, log="")


def split(outcomes: Sequence[Outcome]) -> tuple[list[Outcome], list[Outcome]]:
    """一次读（或同步）的结果分成「做到了的」与「没做到的」。"""
    return [outcome for outcome in outcomes if outcome.ok], [outcome for outcome in outcomes if not outcome.ok]


def summarise(outcomes: Sequence[Outcome], done_word: str, missed_word: str, head: str, log: str) -> Report:
    """一次读（或同步）的结果：把做到了的、没做到的逐条摆出来，再加上「没装 lark CLI」的总说明。"""
    done, missed = split(outcomes)
    lines: list[str] = []
    if done:
        lines.append(f"{done_word}：")
        for outcome in done:
            lines += read_lines(outcome)
    if missed:
        if done:
            lines.append("")
        lines.append(f"{missed_word}：")
        for outcome in missed:
            lines += missed_lines(outcome)
    if any(outcome.missing_tool for outcome in missed):
        lines += ["", *install_lines()]
    return Report(head=head, lines=tuple(lines), ok=not missed, log=log if done else "")


def reading_report(outcomes: Sequence[Outcome]) -> Report:
    """一次读飞书资料：读到了几处、哪几处；没读到的逐条说原因。"""
    done, missed = split(outcomes)
    head = f"读飞书资料。这次认出 {len(outcomes)} 处：读到了 {len(done)} 处"
    if missed:
        head += f"，没读到 {len(missed)} 处"
    head += "。"
    log = f"读进来 {len(done)} 份飞书资料：{list_titles(done)}" if done else ""
    return summarise(outcomes, "读到了", "没读到", head, log)


def syncing_report(outcomes: Sequence[Outcome]) -> Report:
    """一次同步：更新了几份、哪几份没读到及原因。"""
    done, missed = split(outcomes)
    head = f"把读过的飞书资料重读了一遍。共 {len(outcomes)} 份：更新了 {len(done)} 份"
    if missed:
        head += f"，没读到 {len(missed)} 份"
    head += "。"
    log = f"重读了 {len(outcomes)} 份飞书资料，更新了 {len(done)} 份：{list_titles(done)}" if done else ""
    if log and missed:
        log += f"；{len(missed)} 份没读到"
    return summarise(outcomes, "更新了", "没读到", head, log)


def read_lines(outcome: Outcome) -> list[str]:
    """读到了的一份：哪份、大约多少字、存在哪、这次新建还是更新。"""
    assert outcome.page is not None
    note = "（新建）" if outcome.fresh else "（更新）"
    return [
        f"  《{outcome.title}》——{outcome.target.phrase}，约 {outcome.words} 字",
        f"    链接：{outcome.target.link}",
        f"    存在：{show(outcome.page)}{note}",
    ]


def missed_lines(outcome: Outcome) -> list[str]:
    """没读到的一份：它是哪份（链接或大脑里的页），原因逐行摆出来。"""
    if outcome.page is not None:
        where = f"《{outcome.title}》（{show(outcome.page)}）"
    elif outcome.target.kind == "other":
        where = outcome.target.link
    else:
        where = f"{outcome.target.link}（{outcome.target.phrase}）"
    return [f"  {where}"] + [f"    {row}" for row in outcome.reason.splitlines()]


def list_titles(outcomes: Sequence[Outcome]) -> str:
    """工作日志里列哪几份：「《甲》、《乙》」。"""
    return "、".join(f"《{flatten(outcome.title, 60)}》" for outcome in outcomes)


def install_lines() -> list[str]:
    """本机没有 lark CLI 时的说明：官方入口与安装命令。"""
    return [
        "这台电脑还没装飞书的命令行工具（lark CLI），所以上面这些都没读。装好以后再试：",
        f"  官方入口：{CLI_HOME}",
        f"  它的说明里写的安装命令：{CLI_INSTALL}（需要 Node.js）",
    ]
