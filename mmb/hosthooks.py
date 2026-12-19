"""把监工装进各 AI 软件：写进它们的钩子配置，卸载时拆掉，自检时查。

合并进会员已有的设置，不覆盖；改之前先备份；读不懂的文件不碰；只认、只改 MMB 自己写的那几条。
Claude Code 读 ~/.claude/settings.json，Codex 读 ~/.codex/hooks.json，里面都是 hooks → 事件 → 若干组。
Codex 的钩子在 Windows 上默认由 PowerShell 执行（pwsh 优先，其次 powershell.exe，最后才退回 cmd.exe）。
"""

from __future__ import annotations

import ctypes
import json
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from . import harnesses as harness_table
from .links import BACKUP_ROOT, copy_to_backup, reason, show
from .report import Problem, Report

# MMB 写进 AI 软件里的监工长这样：别的钩子命令里不会出现「install.py watch」。
MMB_WATCH = re.compile(r"install\.py[\"']?\s+watch\b")


@dataclass(frozen=True)
class HookHome:
    """一个装得了监工的 AI 软件：它的钩子配置在哪，装好之后会员还要知道什么。"""

    key: str  # 宿主的短名
    name: str  # 会员看到的名字
    file: Path  # 钩子配置文件，相对会员主目录
    after: str  # 装好之后还要会员做一步时，说清那一步；不用就留空


TRUST_IN_CODEX = "下次打开 Codex 时它会问「Hooks need review」——选「Trust all and continue」，监工才会生效"

HOOK_HOMES: tuple[HookHome, ...] = (
    HookHome("claude-code", "Claude Code", Path(".claude") / "settings.json", ""),
    HookHome("codex", "Codex", Path(".codex") / "hooks.json", TRUST_IN_CODEX),
)

EVERYWHERE = tuple(home.key for home in HOOK_HOMES)  # 每个 AI 软件都装得进的监工，不用一个个写


@dataclass(frozen=True)
class Hook:
    """写进 AI 软件的一条监工：挂在哪个事件上、带什么参数、最多等它几秒、装进哪些 AI 软件。"""

    event: str
    args: str  # install.py 后面的参数；{harness} 换成宿主的短名
    timeout: int
    probed: bool = True  # 安装时试不试运行：会联网的那条不试，安装不该替会员去问 GitHub
    homes: tuple[str, ...] = EVERYWHERE  # 同一个事件在各个 AI 软件里规矩不一样，不是哪儿都装


HOOKS: tuple[Hook, ...] = (
    # 每收到会员的一句话：只看一句话的字眼，用不了多久（Claude Code 默认等 30 秒）
    Hook("UserPromptSubmit", "watch --harness {harness}", 5),
    # 新开一次对话：顺手问一句 GitHub 有没有新版本，要联网，多等一会儿
    Hook("SessionStart", "watch --event start", 20, probed=False),
    # 一轮对话结束时：最后的话像是没做成，就拦一下，让 AI 先诊断、把问题解决了再收尾。
    # 两个宿主都装。Codex 0.174.0 的 Stop 输出认 decision: block + reason
    # （见 docs/research/2026-12-13-宿主适配补充核实.md）。改这条时三条规矩不能破：
    # 1. Stop 分支不能输出纯文字——Codex 会判成失败，只在拦的时候输出那个 JSON；
    # 2. 不能加 hookSpecificOutput / additionalContext / 别的字段——Codex 整段解析失败；
    # 3. stop_hook_active 的检查必须留着——Codex 没有连续拦截上限，它是唯一的护栏。
    Hook("Stop", "watch --event stop", 5, homes=("claude-code", "codex")),
)

# 装上监工时跟会员说清楚它看什么、不存什么。
WHAT_IT_DOES = (
    "监工看什么：你在 MMB 目录里说的话、或者提到了 MMB 的话，会先被看一眼像不像卡住了、是不是觉得结果不对（只看字眼，不保存）；"
    "别的话不看。另外每天新开对话时最多问一次 GitHub 有没有新版本，有就提醒你。"
)

# 装了「一轮对话结束时」那条监工的 AI 软件，还要跟会员说清楚它会拦一下。
STOPS_TURN = "一轮对话结束时，如果最后的话像是没做成或者报错了，会拦一下、让 AI 先调用诊断把问题解决了再收尾（同一轮只拦一次）。"

CODEX_CONFIG = Path(".codex") / "config.toml"

NO_COMMAND = "MMB 的目录或 Python 的路径里有空格或特殊字符，写不成一条谁都能跑的命令"

# 试运行那条命令时最多等这么久。
PROBE_SECONDS = 30


def short_name(path: str) -> str:
    """Windows 的短文件名（8.3）：不带空格。拿不到就原样返回。"""
    kernel = getattr(ctypes, "windll").kernel32
    size = kernel.GetShortPathNameW(path, None, 0)
    if not size:
        return path
    buffer = ctypes.create_unicode_buffer(size)
    kernel.GetShortPathNameW(path, buffer, size)
    return buffer.value


# Windows 上这条命令会被 Git Bash、PowerShell、cmd 中的某一个执行：写成不带引号、不带空格、用正斜杠的样子，谁都能跑。
PLAIN_SAFE = re.compile(r"^[A-Za-z]:/[^ \"'`$&|<>^();,{}\[\]*?!]+$")


def shell_plain(path: str) -> str:
    """Windows 上给各种 shell 看的路径。有空格就先换成短文件名；换不掉、或带着特殊字符，就返回空字符串。"""
    if " " in path:
        path = short_name(path)
    plain = path.replace("\\", "/")
    return plain if PLAIN_SAFE.match(plain) else ""


def watch_command(repo: Path, args: str) -> str:
    """交给 AI 软件去跑的那条监工命令；用的 Python 就是现在运行安装命令的这个。

    写不成一条谁都能跑的命令时返回空字符串。
    """
    python, entry = sys.executable, str(repo / "install.py")
    if sys.platform != "win32":
        return f"{shlex.quote(python)} {shlex.quote(entry)} {args}"
    python, entry = shell_plain(python), shell_plain(entry)
    return f"{python} {entry} {args}" if python and entry else ""


def hooks_for(harness: str) -> tuple[Hook, ...]:
    """这个 AI 软件里该有的那几条监工。"""
    return tuple(hook for hook in HOOKS if harness in hook.homes)


def wanted(repo: Path, harness: str) -> dict[str, dict[str, Any]]:
    """这个 AI 软件里该有的全部监工：事件 → 写进它配置里的那一条。"""
    return {
        hook.event: {"type": "command", "command": watch_command(repo, hook.args.format(harness=harness)), "timeout": hook.timeout}
        for hook in hooks_for(harness)
    }


def probe_shells(command: str, platform: str | None = None) -> list[list[str]]:
    """试运行这条命令时要依次交给哪些 shell。

    返回全部候选；probe() 按顺序逐个试，这台电脑上找不到的跳过，找得到却跑不通就算失败。
    Windows 上 Codex 默认用 PowerShell（pwsh 优先，其次 powershell.exe，最后才退回 cmd.exe），
    所以候选是 cmd → powershell → pwsh 三条；别处是 sh -c。
    """
    if (platform or sys.platform) == "win32":
        return [
            ["cmd.exe", "/C", command],
            ["powershell", "-NoProfile", "-Command", command],
            ["pwsh", "-NoProfile", "-Command", command],
        ]
    return [["sh", "-c", command]]


def probe(command: str) -> str:
    """把这条命令照 AI 软件的做法交给 shell 试跑一遍（不递输入）。正常时它安静地返回 0。

    返回「为什么不正常」；正常返回空字符串。
    """
    for prefix in probe_shells(command):
        if shutil.which(prefix[0]) is None:
            continue  # 这台电脑上没有这种 shell
        try:
            done = subprocess.run([*prefix], input=b"", capture_output=True, timeout=PROBE_SECONDS, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"这条命令试运行没有跑完（{type(error).__name__}）"
        if done.returncode != 0:
            return f"这条命令试运行的退出码是 {done.returncode}"
    return ""


def trouble_with(should: Mapping[str, Mapping[str, Any]], harness: str) -> str:
    """该试运行的那几条命令里头一条跑不通的，为什么不通；都通返回空字符串。

    should 是 wanted 给这个 AI 软件算出的那几条。不试的那条跟它们用的是同一个 Python、
    同一个入口，只是参数不同：那几条跑得通，它就跑得通。
    """
    for hook in hooks_for(harness):
        command = str(should[hook.event]["command"])
        if not hook.probed and command:
            continue
        trouble = probe(command) if command else NO_COMMAND
        if trouble:
            return trouble
    return ""


def load(path: Path) -> dict[str, Any]:
    """读一份 JSON 设置。读不懂、或最外层不是对象，抛 ValueError。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("最外层不是一个对象")
    return data


def ensure_hooks(data: dict[str, Any]) -> dict[str, Any]:
    """设置里的 hooks 那一块；没有就补上一块空的。结构不认识时抛 ValueError——那就不能动会员的文件。"""
    hooks = data.get("hooks")
    if hooks is None:
        hooks = data["hooks"] = {}
    if not isinstance(hooks, dict):
        raise ValueError("hooks 不是对象")
    for event, groups in hooks.items():
        if not isinstance(groups, list) or not all(
            isinstance(group, dict) and isinstance(group.get("hooks", []), list) for group in groups
        ):
            raise ValueError(f"hooks 里 {event} 的结构不认识")
    return hooks


def ensure_groups(hooks: dict[str, Any], event: str) -> list[dict[str, Any]]:
    """某个事件下的那些组；这个事件还没有组就补上一列空的。形状 hooks_of 已经核过。"""
    groups = hooks.get(event)
    if groups is None:
        groups = hooks[event] = []
    return groups


def hooks_in(group: dict[str, Any]) -> list[dict[str, Any]]:
    """一组里的那些钩子；这一组没写就是空的。"""
    hooks = group.get("hooks")
    return hooks if isinstance(hooks, list) else []


def is_ours(hook: Any) -> bool:
    return isinstance(hook, dict) and MMB_WATCH.search(str(hook.get("command", ""))) is not None


def ours_in(spot: Path) -> dict[str, list[dict[str, Any]]]:
    """这份设置里属于 MMB 的监工：事件 → 那几条。"""
    block = ensure_hooks(load(spot))
    return {event: [hook for group in ensure_groups(block, event) for hook in hooks_in(group) if is_ours(hook)] for event in block}


def already_current(spot: Path, should: Mapping[str, Mapping[str, Any]]) -> bool:
    """这份设置里每一条监工都跟现在该有的一模一样：那就用不着再试运行、再写一遍（git pull 之后每次都会走到这里）。"""
    if not spot.is_file():
        return False
    try:
        found = ours_in(spot)
        return all(found.get(event) == [entry] for event, entry in should.items())
    except (OSError, ValueError):
        return False


def put(data: dict[str, Any], should: Mapping[str, Mapping[str, Any]]) -> bool:
    """把监工写进这份设置：每条各归各的事件；已有的 MMB 监工换成现在的命令（仓库挪过位置就跟上），没有就加一组。

    返回有没有改动。
    """
    block = ensure_hooks(data)
    changed = False
    for event, entry in should.items():
        found = False
        for group in ensure_groups(block, event):
            for index, hook in enumerate(hooks_in(group)):
                if is_ours(hook):
                    found = True
                    if hook != entry:
                        group["hooks"][index] = dict(entry)
                        changed = True
        if not found:
            ensure_groups(block, event).append({"hooks": [dict(entry)]})
            changed = True
    return changed


def remove_ours(data: dict[str, Any]) -> bool:
    """把 MMB 的监工从这份设置里拿掉：只拿自己写的那几条，被拿空的组、被拿空的事件一并拿掉。返回有没有改动。"""
    if not isinstance(data.get("hooks"), dict):
        return False
    block = ensure_hooks(data)
    changed = False
    for event in list(block):
        groups = block[event]
        emptied = False
        for group in groups:
            if isinstance(group, dict):
                before = hooks_in(group)
                keep = [hook for hook in before if not is_ours(hook)]
                if len(keep) != len(before):
                    group["hooks"] = keep
                    emptied = True
        if emptied:
            block[event] = [group for group in groups if isinstance(group, dict) and hooks_in(group)]
            if not block[event]:
                del block[event]
            changed = True
    return changed


def rewrite(path: Path, change: Callable[[dict[str, Any]], bool]) -> str:
    """读、改、写回一份设置。change 返回有没有改动：没改动就不写。返回 new（这次新建的）/ changed / same。"""
    created = not path.exists()
    data: dict[str, Any] = {} if created else load(path)
    if not change(data):
        return "same"
    if not created:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        copy_to_backup(path, Path.home() / BACKUP_ROOT / stamp)  # 改之前先留一份原件；留不成就不改
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return "new" if created else "changed"


def read_codex_config() -> str:
    try:
        config = Path.home() / CODEX_CONFIG
        return config.read_text(encoding="utf-8") if config.is_file() else ""
    except OSError:
        return ""


def codex_hooks_off(text: str) -> bool:
    """会员有没有在 Codex 的 config.toml 里把钩子功能关掉。"""
    table = re.search(r"(?ms)^\[features\][ \t]*$(.*?)(?=^\[|\Z)", text)
    return table is not None and re.search(r"(?m)^\s*hooks\s*=\s*false", table.group(1)) is not None


def set_up(repo: Path, present: set[str], report: Report) -> None:
    """装完 skill 之后调用：把监工写进会员在用的、装得了监工的 AI 软件。

    present 是这次安装之前会员就装了的 AI 软件的短名；没在用的不去动它。
    """
    touched = False
    for home in HOOK_HOMES:
        if home.key not in present:
            continue
        spot = Path.home() / home.file
        should = wanted(repo, home.key)
        if already_current(spot, should):
            continue
        trouble = trouble_with(should, home.key)
        if trouble:
            from .usage import entry_command  # 只为这一处提示；这个文件另有一张票在改别的区域

            report.problems.append(
                Problem(
                    f"{home.name}：监工没装上——{trouble}",
                    f"不影响别的功能；在 {home.name} 里用得不顺时，直接说「诊断」。也可以把这个情况反馈给我们"
                    f"（运行 {entry_command('feedback --install')}）。",
                )
            )
            continue
        try:
            state = rewrite(spot, partial(put, should=should))
        except (OSError, ValueError) as error:
            why = f"读不懂（{error}），没有动它" if isinstance(error, ValueError) else f"写不进去（{reason(error)}）"
            report.problems.append(
                Problem(
                    f"{home.name}：{show(spot)} {why}，监工没装上",
                    "看看这个文件是不是完整的 JSON、有没有写入权限；处理之后重新运行一次安装命令。",
                )
            )
            continue
        if state != "same":
            touched = True
            report.changes.append(f"{home.name}：已装上监工")
            if home.after:
                report.notes.append(f"{home.name}：{home.after}")
            if "Stop" in should:
                report.notes.append(f"{home.name}：{STOPS_TURN}")
    if touched:
        report.notes.append(WHAT_IT_DOES)
        for home in HOOK_HOMES:
            if home.key not in present:
                report.notes.append(
                    f"{home.name}：这次没找到它的配置目录，监工没装；以后装了 {home.name}，运行一次安装命令就能把监工装上"
                )
        for harness in harness_table.HARNESSES:
            if harness.key not in {home.key for home in HOOK_HOMES}:
                report.notes.append(f"{harness.name}：这个 AI 软件里没有监工——用得不顺时可以直接叫「诊断」")
    if "codex" in present and codex_hooks_off(read_codex_config()):
        report.notes.append(
            "Codex：你的 Codex 把钩子功能关掉了（~/.codex/config.toml 里 features 下写着 hooks = false），监工不会生效。"
            "想用的话在终端运行：codex features enable hooks"
        )


def take_down(report: Report) -> None:
    """卸载时调用：把 MMB 的监工从各 AI 软件的钩子配置里拿掉。别的钩子、别的设置原样留着。"""
    for home in HOOK_HOMES:
        spot = Path.home() / home.file
        if not spot.is_file():
            continue
        try:
            state = rewrite(spot, remove_ours)
        except (OSError, ValueError) as error:
            why = f"读不懂（{error}）" if isinstance(error, ValueError) else f"写不进去（{reason(error)}）"
            report.problems.append(
                Problem(
                    f"{home.name}：{show(spot)} {why}，监工没拆掉",
                    "可以手工打开这个文件，删掉命令里带着 install.py watch 的那几条；它们只负责提醒 AI 调用诊断、查更新。",
                )
            )
            continue
        if state == "changed":
            report.changes.append(f"{home.name}：已移除监工")


def trusted_tail(text: str, tail: str) -> bool:
    """config.toml 里有没有这条监工的信任记录。

    Codex 0.174.0 起，新加的钩子要会员本人在「Hooks need review」里信任了才会跑；
    信任的记录写在 [hooks.state."file:<hooks.json 的位置>:<事件>:<第几组>:<组里第几个>"] 下，
    Codex 自己写的时候可能是表写法，也可能是点号写法，两种都认。
    """
    as_table = re.search(r"(?ms)^\[hooks\.state\.[^\n]*" + re.escape(tail) + r'"\][ \t]*$(.*?)(?=^\[|\Z)', text)
    if as_table is not None and re.search(r"(?m)^\s*trusted_hash\s*=", as_table.group(1)) is not None:
        return True
    return re.search(r"(?m)^\s*hooks\.state\.[^\n]*" + re.escape(tail) + r'"\.trusted_hash\s*=', text) is not None


def codex_side(spot: Path, found: Mapping[str, list[dict[str, Any]]]) -> str:
    """Codex 那边的状态：会员把该有的监工都信任了没有。

    把 hooks_for("codex") 里每个事件都查一遍：装了 Stop 以后，会员在「Hooks need review」里
    可能只信任其中一条，只看第一条会误报「已信任」。一条都还没装时返回空字符串。
    """
    text = read_codex_config()
    if codex_hooks_off(text):
        return "Codex 的钩子功能被关掉了——想用监工，在终端运行：codex features enable hooks"
    installed = [(hook.event, where_ours(spot, hook.event)) for hook in hooks_for("codex") if found.get(hook.event)]
    if not installed:
        return ""
    untrusted = [
        event
        for event, where in installed
        if where is None or not trusted_tail(text, f":{event_label(event)}:{where[0]}:{where[1]}")
    ]
    if not untrusted:
        return "Codex 那边已信任它"
    return f"Codex 那边还有 {len(untrusted)} 条没信任（{TRUST_IN_CODEX}）"


def event_label(event: str) -> str:
    """Codex 给这个事件起的名字：UserPromptSubmit → user_prompt_submit。"""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()


def where_ours(spot: Path, event: str) -> tuple[int, int] | None:
    """某个事件上 MMB 的监工在配置里的位置：第几组、组里第几个。没装就返回 None。"""
    block = ensure_hooks(load(spot))
    for group_number, group in enumerate(ensure_groups(block, event)):
        for hook_number, hook in enumerate(hooks_in(group)):
            if is_ours(hook):
                return group_number, hook_number
    return None


def status_lines(repo: Path) -> list[str]:
    """自检用：每个 AI 软件一行，说清监工在不在。只是告知，不算安装问题。"""
    lines: list[str] = []
    homes = {home.key: home for home in HOOK_HOMES}
    for harness in harness_table.HARNESSES:
        home = homes.get(harness.key)
        if home is None:
            lines.append(f"监工（{harness.name}）：这个 AI 软件里没有监工——用得不顺时可以直接叫「诊断」")
            continue
        label = f"监工（{home.name}）"
        spot = Path.home() / home.file
        if not spot.is_file():
            lines.append(f"{label}：没装——运行一次安装命令就会装上；不装也能自己叫「诊断」")
            continue
        try:
            found = ours_in(spot)
        except (OSError, ValueError):
            lines.append(f"{label}：{show(spot)} 读不懂，说不清在不在")
            continue
        should = wanted(repo, home.key)
        installed = any(found.values())
        current = installed and all(found.get(event) == [entry] for event, entry in should.items())
        if not installed:
            line = f"{label}：没装——运行一次安装命令就会装上；不装也能自己叫「诊断」"
        elif current:
            line = f"{label}：已装上"
        else:
            line = f"{label}：装过，但跟现在这份 MMB 对不上（仓库挪过位置，或者还是老版本的监工）——运行一次安装命令就会更新"
        if home.key == "codex" and installed:
            side = codex_side(spot, found)
            if side:
                # 跟现在这份 MMB 对不上时保留那句提示，不要把「缺了哪条」盖掉
                line = f"{label}：已在配置里；{side}" if current else f"{line}；{side}"
        lines.append(line)
    return lines
