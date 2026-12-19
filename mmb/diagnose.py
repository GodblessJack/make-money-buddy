"""诊断的第一步：在会员本机把跟 MMB 有关的记录和环境收集整理好，给诊断的 agent 看。

只读，不写任何东西。只看跟 MMB 有关的对话——在 MMB 目录里进行的，或提到了 MMB 的；
会员用同一个 AI 软件做的别的事不输出。输出里会抹掉会员电脑上的文件内容与敏感字段。
"""

from __future__ import annotations

import functools
import json
import os
import platform
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import harnesses as harness_table
from .links import show
from .redact import scrub

# 只往前看这么多天、每个宿主最多看这么多份会话记录、加起来最多列这么多份（按最后修改时间，新的在前）。
DAYS = 30
MAX_FILES = 20
MAX_CONVERSATIONS = 25

# 一份对话只带最近这几句、这几条报错。
SAID_KEEP = 8
ERRORS_KEEP = 5

# 会员的一句话、一条报错最多带这么多个字——够看出问题在哪，不至于把整段对话搬过来。
SAID_LIMIT = 300
ERROR_LIMIT = 200

# Windows 上路径不分大小写。
CASE_BLIND = os.path.normcase("A") == os.path.normcase("a")


@dataclass(frozen=True)
class Conversation:
    """一次跟 MMB 有关的对话（一个宿主里的一份会话记录）。"""

    harness: str  # 宿主的名字
    where: str  # 「在 MMB 目录里」或「在别的目录里，但提到了 MMB」
    said: tuple[str, ...]  # 会员说的话，按先后
    failures: tuple[str, ...]  # 这段对话里出错的步骤摘要


@dataclass(frozen=True)
class Digest:
    """收集到的全部东西。"""

    environment: tuple[str, ...]  # 这台机器的环境，一行一条
    conversations: tuple[Conversation, ...]  # 跟 MMB 有关的对话，新的在前
    notes: tuple[str, ...]  # 要告诉 agent 的事：没看的记录、还不会读的宿主


def head_rows(path: Path, limit: int) -> Iterator[Any]:
    """只读文件开头 limit 行并逐行解析；读不了就到此为止。"""
    try:
        with path.open("rb") as handle:
            for _ in range(limit):
                line = handle.readline()
                if not line:
                    return
                row = parse(line)
                if row is not None:
                    yield row
    except OSError:
        return


def claude_version(path: Path) -> str:
    """Claude Code 的版本号：记在对话记录的每一行上。读不到返回空字符串。"""
    return next((str(row["version"]) for row in head_rows(path, 20) if isinstance(row, dict) and row.get("version")), "")


def codex_version(path: Path) -> str:
    """Codex 的版本号：记在对话记录第一行（session_meta）的 cli_version 上。读不到返回空字符串。"""
    for row in head_rows(path, 5):
        if isinstance(row, dict) and row.get("type") == "session_meta" and isinstance(row.get("payload"), dict):
            return str(row["payload"].get("cli_version") or "")
    return ""


def newest(files: list[Path]) -> Path | None:
    """这些记录里最后修改的那一份；没有、或读不了修改时间，返回 None。"""
    try:
        return max(files, key=lambda path: path.stat().st_mtime, default=None)
    except OSError:
        return None


def version_of(harness: harness_table.Harness, home: Path) -> str:
    """宿主的版本号：直接从它最近的对话记录里读，不额外运行外部命令。"""
    for source in RECORD_SOURCES:
        if source.key == harness.key:
            latest = newest(source.files(home))
            return source.version_of(latest) if latest is not None else ""
    return ""


def environment_lines(home: Path) -> list[str]:
    """这台机器的环境：操作系统、Python、装了哪些宿主，以及宿主的版本。

    版本从宿主最近的对话记录里读，没有记录就如实说不知道。宿主把数据放在哪还没核实的，不凭一个目录下结论。
    skills 目录就在用户目录下面的宿主（Claude Code、WorkBuddy），MMB 的安装命令也会把那个用户目录建出来：
    看到目录不能断定装了这个宿主，没有版本记录时如实说不能确定。
    """
    lines = [f"操作系统：{platform.system()} {platform.release()}（{platform.machine()}）", f"Python：{platform.python_version()}"]
    for harness in harness_table.HARNESSES:
        spot = home / harness.home_subdir
        if not harness.home_verified:
            state = "找到一个目录" if spot.is_dir() else "没看到目录"
            lines.append(f"{harness.name}：在 {show(spot)} {state}；这个位置我们还没核实，不能据此下结论")
            continue
        if not spot.is_dir():
            lines.append(f"{harness.name}：没找到")
            continue
        version = version_of(harness, home)
        if version:
            lines.append(f"{harness.name}：装了（{show(spot)}），版本 {version}")
        elif any(source.key == harness.key for source in RECORD_SOURCES):
            lines.append(f"{harness.name}：装了（{show(spot)}），版本不知道（本机没有能读的它的对话记录）")
        elif Path(harness.skills_subdir).is_relative_to(harness.home_subdir):
            # 这个用户目录是 MMB 装 skill 时顺带建出来的（skills 目录在它下面）：看到它不能说明装了这个宿主
            lines.append(
                f"{harness.name}：看到了 {show(spot)}，但 MMB 的安装命令也会建这个目录，不能确定装没装它；"
                f"{harness.records_note or '这一版还读不了它的会话记录'}"
            )
        else:
            lines.append(f"{harness.name}：装了（{show(spot)}），版本不知道（本机没有能读的它的对话记录）")
    return lines


@functools.lru_cache(maxsize=8)
def inside_base(repo: Path) -> str:
    """repo 的真实路径规范化之后的样子：记录里的 cwd 跟它比。"""
    return os.path.normcase(os.path.realpath(repo))


def under(folder: str, base: str) -> bool:
    """folder 是不是 base 里面（Windows 不分大小写）。"""
    if not folder:
        return False
    spot = os.path.normcase(os.path.abspath(os.path.expanduser(folder)))
    return spot == base or spot.startswith(base + os.sep)


def inside(folder: str, repo: Path) -> bool:
    """folder 是不是 repo 里面。"""
    return under(folder, inside_base(repo))


# 「提到了 MMB」：会员的话里出现了 MMB 这个名字的任何一种写法——mmb、MMB、mmb-xxx、Make Money Buddy。
# skill 的中文名（逐字稿、选题、下载……）不算：那些词太常见，拿它们当线索会读到会员的别的事。
MENTIONS_MMB = re.compile(r"(?<![a-z])mmb(?![a-z])|make[\s_-]?money[\s_-]?buddy", re.IGNORECASE)
MENTIONS_BYTES = re.compile(MENTIONS_MMB.pattern.encode("ascii"), re.IGNORECASE)


def mentions_mmb(text: str) -> bool:
    """这句话里有没有提到 MMB。"""
    return MENTIONS_MMB.search(text) is not None


def recorded_path(folder: Path) -> tuple[bytes, ...]:
    """folder 的真实路径写进 JSON 记录时可能的样子（汉字原样写、或转成 \\u 转义）。"""
    real = os.path.realpath(folder)
    plain = json.dumps(real, ensure_ascii=False)[1:-1]
    escaped = json.dumps(real)[1:-1]
    return (plain.encode("utf-8"),) if plain == escaped else (plain.encode("utf-8"), escaped.encode("ascii"))


@dataclass(frozen=True)
class Sieve:
    """解析一行之前先过的便宜筛子，全是纯子串查找：一行里连这些字节都没有，就不用解析它。

    一份记录可能上百 MB，绝大多数行是 AI 的回复和工具返回，一行就有几百 KB——对它们跑正则、做 JSON 解析
    都会慢到好几秒。先用子串筛，只解析会员说的话和出错的工具返回。
    """

    home: tuple[bytes, ...]  # 这台机器上 MMB 目录的路径在记录里的写法

    def here(self, line: bytes) -> bool:
        """这一行是不是在 MMB 目录里记下的（Claude Code 的每一行都带 cwd）。"""
        if any(form in line for form in self.home):
            return True
        return CASE_BLIND and any(form in line.lower() for form in self.home)  # Windows 上路径不分大小写


def claude_sieve(repo: Path) -> Sieve:
    """Claude Code 的每一行都带 cwd：在 MMB 目录里的行才可能是出错的工具返回。"""
    return Sieve(home=tuple(form.lower() for form in recorded_path(repo)) if CASE_BLIND else recorded_path(repo))


def has(line: bytes, *needles: bytes) -> bool:
    """这一行里有没有这些字节中的任何一个。"""
    return any(needle in line for needle in needles)


def said_line(text: str) -> str:
    """会员的一句话：抹掉钥匙密码，压成一行，截短。"""
    return scrub(text, SAID_LIMIT)


def error_line(text: str) -> str:
    """一条报错：抹掉钥匙密码，压成一行，截短。"""
    return scrub(text, ERROR_LIMIT)


def error_text(content: Any) -> str:
    """工具返回的错误原文：可能是一段文字，也可能是几段文字块。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(str(block.get("text", "")) for block in content if isinstance(block, dict))
    return ""


def is_failed_tool(block: Any) -> bool:
    """这个内容块是不是一个出错了的工具返回。"""
    return isinstance(block, dict) and block.get("type") == "tool_result" and bool(block.get("is_error"))


# Claude Code 塞进对话的东西：系统提醒、任务通知、斜杠命令的回显、会员用 ! 跑的命令和它的输出。
# 它们是 user 行、内容是字符串，但不是会员敲的；有时附在会员一句话的后面（真实记录里逐种见到过）。
CLAUDE_HOST_TAGS = (
    "system-reminder",
    "task-notification",
    "command-name",
    "command-message",
    "command-args",
    "local-command-stdout",
    "local-command-stderr",
    "local-command-caveat",
    "bash-input",
    "bash-stdout",
    "bash-stderr",
)
HOST_BLOCK = re.compile(r"<(" + "|".join(CLAUDE_HOST_TAGS) + r")\b[^>]*>.*?</\1>\s*", re.DOTALL)
HOST_OPEN = re.compile(r"<(?:" + "|".join(CLAUDE_HOST_TAGS) + r")\b[^>]*>", re.DOTALL)

# 一行里出现这些，就不是会员亲手说的话：工具返回、工具塞回来的文字、元数据、子代理、压缩后的摘要。
NOT_MEMBER_WORDS = (
    b'"tool_result"',
    b'"sourceToolUseID"',
    b'"isMeta":true',
    b'"isMeta": true',
    b'"isSidechain":true',
    b'"isSidechain": true',
    b'"isCompactSummary":true',
    b'"isCompactSummary": true',
)
# 会员的一句话在记录里的样子：内容是一整个字符串，或者文字块。
MESSAGE_SHAPES = (b'"content":"', b'"content": "', b'"type":"text"', b'"type": "text"')


def member_text(text: str) -> str:
    """把宿主附在会员这句话前后的东西（系统提醒、任务通知、命令的回显与输出）去掉，剩下的才是会员的话。"""
    text = HOST_BLOCK.sub("", text)
    first = HOST_OPEN.search(text)  # 没有收尾标签的：从它起往后都算宿主的
    return text[: first.start()].strip() if first else text.strip()


def block_text(content: Any) -> str:
    """一条消息的文字内容：由几个文字块拼成。"""
    if not isinstance(content, list):
        return ""
    return " ".join(str(block.get("text", "")) for block in content if isinstance(block, dict) and block.get("text"))


def spoken_by_member(row: dict[str, Any], content: Any) -> bool:
    """这一行的内容是不是会员亲手说的：一整个字符串，或带着图片一起发的文字块。

    不是的情况：工具跑完塞回来的文字（带来源标记）、元数据、对话压缩后 AI 写的摘要、
    任务通知与另一个会话发来的消息（origin 不是 human）。
    """
    if row.get("isMeta") or row.get("isCompactSummary") or "sourceToolUseID" in row:
        return False
    origin = row.get("origin")
    if isinstance(origin, dict) and origin.get("kind") != "human":
        return False
    return isinstance(content, (str, list))


def zstd_module() -> Any | None:
    """Python 3.14 起标准库自带 zstd；更早的版本没有，就读不了 Codex 压缩过的记录。"""
    try:
        from compression import zstd  # type: ignore[import-not-found]
    except ImportError:
        return None
    return zstd


def lines_of(path: Path) -> Iterator[bytes]:
    """逐行读一份记录。读不了时抛 OSError，由调用方跳过这一份。

    Codex 会把 7 天以上的记录压成 .jsonl.zst（0.174.0 源码里的 MIN_ROLLOUT_AGE）：
    只有 Python 3.14 起读得了，更早的版本如实说读不了。
    """
    if path.suffix != ".zst":
        with path.open("rb") as handle:
            yield from handle
        return
    zstd = zstd_module()
    if zstd is None:
        raise OSError("这台机器的 Python 读不了压缩过的对话记录")
    try:
        with zstd.open(path, "rb") as handle:
            yield from handle
    except Exception as error:  # noqa: BLE001 —— 压缩文件坏了、格式不对，都算这一份读不了
        raise OSError(f"压缩过的记录解不开（{type(error).__name__}）") from error


def parse(line: bytes) -> Any:
    """把一行解析成 JSON；读不懂就返回 None。"""
    try:
        return json.loads(line)
    except ValueError:
        return None


def finish(name: str, said: list[str], failures: list[str], anywhere_inside: bool) -> Conversation | None:
    """把一份记录里留下来的东西收成一次对话；什么都没留下就返回 None。"""
    kept = tuple(text for text in failures if text)
    if not said and not kept:
        return None
    where = "在 MMB 目录里" if anywhere_inside else "在别的目录里，但提到了 MMB"
    return Conversation(name, where, tuple(said[-SAID_KEEP:]), kept[-ERRORS_KEEP:])


def read_claude(path: Path, repo: Path, name: str) -> Conversation | None:
    """读一份 Claude Code 的会话记录，只留跟 MMB 有关的行。

    在 MMB 目录里说的话都算有关；在别的目录里说的话，只有提到了 MMB 才算。
    """
    said: list[str] = []
    failures: list[str] = []
    anywhere_inside = False
    base = inside_base(repo)
    sieve = claude_sieve(repo)
    for line in lines_of(path):
        # 绝大多数行是 AI 的回复和各种元数据：先用子串筛掉，只解析会员说的话和出错的工具返回
        if b'"type":"user"' not in line and b'"type": "user"' not in line:
            continue
        here = sieve.here(line)
        failed = here and (b'"is_error":true' in line or b'"is_error": true' in line)
        if not failed:
            # 工具返回、工具跑完塞回来的文字、元数据、子代理的行：不是会员说的话，不用再往下看
            # （它们一行就有几百 KB，正则要跑好几秒）
            if has(line, *NOT_MEMBER_WORDS) or not has(line, *MESSAGE_SHAPES):
                continue
            if not here and MENTIONS_BYTES.search(line) is None:
                continue
        row = parse(line)
        if not isinstance(row, dict) or row.get("type") != "user" or row.get("isSidechain") or row.get("isCompactSummary"):
            continue
        here = under(str(row.get("cwd", "")), base)
        anywhere_inside = anywhere_inside or here
        message = row.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if here and isinstance(content, list):
            # 别的目录里的报错跟 MMB 无关，不读
            failures += [error_line(error_text(block.get("content"))) for block in content if is_failed_tool(block)]
        if not spoken_by_member(row, content):
            continue
        text = member_text(content if isinstance(content, str) else block_text(content))
        if text and (here or mentions_mmb(text)):
            said.append(said_line(text))
    return finish(name, said, failures, anywhere_inside)


def claude_files(home: Path) -> list[Path]:
    """Claude Code 的会话记录文件：~/.claude/projects/<项目>/<会话>.jsonl。"""
    folder = home / ".claude" / "projects"
    return list(folder.glob("*/*.jsonl")) if folder.is_dir() else []


# Codex 自己塞进对话的上下文：role 也是 user，但不是会员说的。
CODEX_INJECTED = ("<environment_context>", "<user_instructions>", "<permissions", "<turn_aborted", "<INSTRUCTIONS>", "# AGENTS.md")

# Codex 记工具返回时没有「出错了」的标记，只能看返回的文字像不像失败。
# 落盘的写法是「Exit code: N」（0.174.0 源码 core/src/tools/mod.rs）；MMB 自己的命令失败时只靠它认。
FAILED_SOURCE = r"exit code:?\s*[1-9]\d*|traceback \(most recent call last\)"
CODEX_FAILED_TOOL = re.compile(FAILED_SOURCE, re.IGNORECASE)
CODEX_FAILED_BYTES = re.compile(FAILED_SOURCE.encode("ascii"), re.IGNORECASE)

# Codex 记录里值得解析的行：目录信息、会员的话、出错、工具返回。纯子串查找，不跑正则。
CODEX_INTERESTING = (b"session_meta", b"turn_context", b"user_message", b"error", b"_output", b'"role":"user"', b'"role": "user"')

# Codex 记录里装着工具返回的那几种行。
CODEX_TOOL_OUTPUTS = ("function_call_output", "custom_tool_call_output", "local_shell_call_output", "mcp_tool_call_output")


def read_codex(path: Path, repo: Path, name: str) -> Conversation | None:
    """读一份 Codex 的会话记录，只留跟 MMB 有关的行。

    每行是「时间、类型、载荷」。这次对话在哪个目录记在第一行（session_meta）——所以要从头读。
    会员的同一句话会被记成两行（一条消息、一个事件），只留一遍。
    """
    said: list[str] = []
    failures: list[str] = []
    seen: set[str] = set()
    cwd = ""
    anywhere_inside = False
    base = inside_base(repo)
    for line in lines_of(path):
        if not has(line, *CODEX_INTERESTING):
            continue
        row = parse(line)
        if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
            continue
        kind = row["type"]
        payload: dict[str, Any] = row["payload"]
        if kind in ("session_meta", "turn_context"):
            cwd = str(payload.get("cwd") or cwd)
            continue
        here = under(cwd, base)
        anywhere_inside = anywhere_inside or here
        text = ""
        if kind == "event_msg":
            what = payload.get("type")
            if what == "user_message":
                text = str(payload.get("message", ""))
            elif here and what in ("error", "stream_error"):
                failures.append(error_line(str(payload.get("message", ""))))
        elif kind == "response_item":
            what = payload.get("type")
            if what == "message" and payload.get("role") == "user":
                text = block_text(payload.get("content"))
            elif here and what in CODEX_TOOL_OUTPUTS:
                # 工具返回可能是很大的一段：先在原始行上看像不像失败，像才解析
                if CODEX_FAILED_BYTES.search(line) is None:
                    continue
                output = str(payload.get("output", ""))
                if CODEX_FAILED_TOOL.search(output):
                    failures.append(error_line(output))
        text = text.strip()
        if text and not text.startswith(CODEX_INJECTED) and (here or mentions_mmb(text)) and text not in seen:
            seen.add(text)
            said.append(said_line(text))
    return finish(name, said, failures, anywhere_inside)


def codex_files(home: Path) -> list[Path]:
    """Codex 的会话记录文件：~/.codex/sessions 与 ~/.codex/archived_sessions 下面的 rollout-*.jsonl（压过的带 .zst）。"""
    files: list[Path] = []
    for subdir in ("sessions", "archived_sessions"):
        folder = home / ".codex" / subdir
        if folder.is_dir():
            files += list(folder.rglob("rollout-*.jsonl*"))
    return files


@dataclass(frozen=True)
class RecordSource:
    """一个会读记录的宿主：叫什么、到哪里找它的记录、怎么读出它的版本、怎么读一份记录。"""

    key: str
    name: str
    files: Callable[[Path], list[Path]]
    version_of: Callable[[Path], str]
    read: Callable[[Path, Path, str], Conversation | None]


# 会读记录的宿主。不在这里的（见 mmb/harnesses.py），诊断读不了它的记录，原因写在宿主的 records_note 里。
RECORD_SOURCES: tuple[RecordSource, ...] = (
    RecordSource("claude-code", "Claude Code", claude_files, claude_version, read_claude),
    RecordSource("codex", "Codex", codex_files, codex_version, read_codex),
)


def collect(home: Path, repo: Path) -> Digest:
    """把环境与最近跟 MMB 有关的对话收集起来。repo 是会员这份 MMB 的目录。

    每个宿主只看最近修改的 MAX_FILES 份；看不完的、读不了的、被压缩了读不了的，都在 notes 里说一声。
    """
    since = time.time() - DAYS * 24 * 3600
    found: list[tuple[float, Conversation]] = []
    notes: list[str] = []
    for source in RECORD_SOURCES:
        stamped: list[tuple[float, Path]] = []
        for path in source.files(home):
            try:
                stamped.append((path.stat().st_mtime, path))
            except OSError:
                continue  # 刚好被删了
        stamped.sort(reverse=True)
        recent = [(moment, path) for moment, path in stamped if moment >= since]
        compressed = [path for _, path in recent if path.suffix == ".zst"]
        if compressed and zstd_module() is None:
            notes.append(
                f"{source.name}：有 {len(compressed)} 份记录过了 7 天、被它自己压缩存放（.jsonl.zst），"
                f"这台机器的 Python（{platform.python_version()}）读不了，没看"
            )
            recent = [(moment, path) for moment, path in recent if path.suffix != ".zst"]
        looked, unseen = recent[:MAX_FILES], recent[MAX_FILES:]
        if unseen:
            notes.append(
                f"{source.name}：最近 {DAYS} 天里有 {len(recent)} 份记录，这次只看了最近修改的 {len(looked)} 份，"
                f"还有 {len(unseen)} 份没看"
            )
        unreadable = 0
        for moment, path in looked:
            try:
                conversation = source.read(path, repo, source.name)
            except OSError:
                unreadable += 1  # 这一份读不了（没权限、正被占用、坏了）
                continue
            if conversation is not None:
                found.append((moment, conversation))
        if unreadable:
            notes.append(f"{source.name}：有 {unreadable} 份记录读不了（没权限、正被占用或者坏了），没看")
    found.sort(key=lambda item: item[0], reverse=True)
    kept = tuple(item[1] for item in found[:MAX_CONVERSATIONS])
    if len(found) > MAX_CONVERSATIONS:
        notes.append(f"跟 MMB 有关的对话有 {len(found)} 份，这次只列了最近的 {MAX_CONVERSATIONS} 份")
    reading = {source.key for source in RECORD_SOURCES}
    for harness in harness_table.HARNESSES:
        if harness.key not in reading:
            notes.append(f"{harness.name}：{harness.records_note or '这一版还不读它的会话记录'}")
    return Digest(environment=tuple(environment_lines(home)), conversations=kept, notes=tuple(notes))


def render(digest: Digest, version: str, selfcheck: list[str]) -> str:
    """给诊断的 agent 看的文本：环境、安装自检、最近跟 MMB 有关的对话。"""
    lines = ["MMB 诊断用的本机记录（只读；只包含跟 MMB 有关的对话，不含文件内容）", "", "环境"]
    lines += [f"  {line}" for line in digest.environment]
    lines.append(f"  MMB 版本：{version}")
    lines += ["", "安装自检"]
    lines += [f"  {line}" for line in selfcheck]
    lines += ["", "最近跟 MMB 有关的对话（新的在前）"]
    if digest.conversations:
        for conversation in digest.conversations:
            lines.append(f"  [{conversation.harness}] {conversation.where}")
            lines += [f"    会员：{text}" for text in conversation.said]
            lines += [f"    出错：{text}" for text in conversation.failures]
    else:
        lines.append("  没找到跟 MMB 有关的对话记录")
    if digest.notes:
        lines += ["", "说明"]
        lines += [f"  {note}" for note in digest.notes]
    return "\n".join(lines)
