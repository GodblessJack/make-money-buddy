"""把监工装进各 AI 软件。只测对外行为——运行安装命令之后，它们的配置里多了什么、会员原有的设置还在不在、卸载之后剩什么。

会员的设置文件照真实形状造：Claude Code 是 ~/.claude/settings.json，Codex 是 ~/.codex/hooks.json，
里面都是 hooks → 事件 → 若干组 {hooks: [{type, command, timeout}]}。
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from helpers import RunResult

CLAUDE_SETTINGS = Path(".claude") / "settings.json"
CODEX_HOOKS = Path(".codex") / "hooks.json"
CODEX_CONFIG = Path(".codex") / "config.toml"
EVENT = "UserPromptSubmit"
STUCK = "怎么又不行了，一直报错"


def read(home: Path, relative: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((home / relative).read_text(encoding="utf-8"))
    return data


def mine(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """配置里属于 MMB 监工的那些钩子。"""
    return [hook for group in groups for hook in group.get("hooks", []) if " watch --" in str(hook.get("command", ""))]


def theirs(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [hook for group in groups for hook in group.get("hooks", []) if " watch --" not in str(hook.get("command", ""))]


def through_shell(command: str, payload: bytes) -> subprocess.CompletedProcess[bytes]:
    """照测试所在平台的做法，把这条命令交给 shell 跑一遍（Windows 上用 cmd；Codex 实际默认是 PowerShell，见 mmb/hosthooks.py）。"""
    prefix: list[str] = ["cmd.exe", "/C", command] if sys.platform == "win32" else ["sh", "-c", command]
    return subprocess.run(prefix, input=payload, capture_output=True, check=False, timeout=60)


def command_parts(command: str) -> list[str]:
    """把写进配置的那条命令拆成一个个词。Windows 上它不带引号（见 mmb/hosthooks.py），别处带单引号。"""
    return command.split() if sys.platform == "win32" else shlex.split(command)


def test_运行安装命令后_Claude_Code_里有了监工_并且跟会员说了它是干什么的(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()  # 会员装了 Claude Code

    result = install()

    assert result.code == 0, result.output
    hooks = mine(read(home, CLAUDE_SETTINGS)["hooks"][EVENT])
    assert len(hooks) == 1, hooks
    assert hooks[0]["type"] == "command" and hooks[0]["timeout"] <= 10, hooks
    python, entry, *arguments = command_parts(str(hooks[0]["command"]))
    assert arguments == ["watch", "--harness", "claude-code"], hooks
    # 用的是这一次的 Python、这一份仓库的安装入口。比的是不是同一个文件：
    # Windows 上命令里的路径写成不带反斜杠的样子，路径里有空格还换成短文件名，不能拿字符串硬比。
    assert Path(python).samefile(sys.executable) and Path(entry).samefile(package / "install.py"), hooks
    assert "监工" in result.output and "不保存" in result.output, result.output  # 说清它看什么、不存什么


def test_这个_AI_软件没装时_不去动它的配置(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    install()

    assert not (home / CLAUDE_SETTINGS).exists() and not (home / CODEX_HOOKS).exists()


def test_写进配置的那条命令_交给_shell_原样跑一遍_该提醒时提醒_不递输入时安静(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()
    (home / ".codex").mkdir()

    install()

    commands = [hook["command"] for relative in (CLAUDE_SETTINGS, CODEX_HOOKS) for hook in mine(read(home, relative)["hooks"][EVENT])]
    assert len(commands) == 2, commands
    stuck = json.dumps({"session_id": "s1", "cwd": str(package), "prompt": STUCK}).encode("utf-8")
    for command in commands:
        quiet = through_shell(command, b"")
        assert quiet.returncode == 0 and quiet.stdout == b"", (command, quiet.stderr)
        loud = through_shell(command, stuck)
        assert loud.returncode == 0, (command, loud.stderr)
        assert "先把会员的问题解决".encode("utf-8") in loud.stdout, (command, loud.stdout)


def test_会员已有的设置原样保留_原有的钩子在前_改之前先备份(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    settings = home / CLAUDE_SETTINGS
    settings.parent.mkdir(parents=True)
    original: dict[str, Any] = {
        "model": "opus",
        "permissions": {"allow": ["Bash(ls:*)"]},
        "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "echo bye"}]}],
            "UserPromptSubmit": [{"matcher": "", "hooks": [{"type": "command", "command": "echo hi"}]}],
        },
    }
    settings.write_text(json.dumps(original, ensure_ascii=False, indent=2), encoding="utf-8")

    result = install()

    assert result.code == 0, result.output
    data = read(home, CLAUDE_SETTINGS)
    assert data["model"] == "opus" and data["permissions"] == original["permissions"]
    stop = data["hooks"]["Stop"]
    assert len(stop) == 2 and stop[0] == original["hooks"]["Stop"][0] and len(mine(stop)) == 1, stop  # 会员原有的那一组原样在前
    groups = data["hooks"][EVENT]
    assert len(groups) == 2 and groups[0] == original["hooks"][EVENT][0], groups  # 会员原有的那一组原样在前
    assert len(mine(groups)) == 1
    backups = list((home / ".mmb-backup").rglob("*.json"))
    assert len(backups) == 1, backups
    assert json.loads(backups[0].read_text(encoding="utf-8")) == original  # 改之前的原件留着


def test_设置文件读不懂时不动它_说清怎么回事(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    settings = home / CLAUDE_SETTINGS
    settings.parent.mkdir(parents=True)
    settings.write_text("{坏掉的", encoding="utf-8")

    result = install()

    assert result.code == 1, result.output
    assert "settings.json" in result.output and "没有动它" in result.output, result.output
    assert settings.read_text(encoding="utf-8") == "{坏掉的"


def test_重复运行不会装两遍_没有改动就不重复写_也不重复备份(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()

    install()
    first = (home / CLAUDE_SETTINGS).read_text(encoding="utf-8")
    again = install()

    assert again.code == 0, again.output
    assert (home / CLAUDE_SETTINGS).read_text(encoding="utf-8") == first
    assert len(mine(read(home, CLAUDE_SETTINGS)["hooks"][EVENT])) == 1
    assert not (home / ".mmb-backup").exists(), "新建的文件不用备份，没改动就不该再写一遍"


def test_卸载时只拆掉_MMB_自己的监工(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    settings = home / CLAUDE_SETTINGS
    settings.parent.mkdir(parents=True)
    keep_group = {"matcher": "", "hooks": [{"type": "command", "command": "echo hi"}]}
    stop_group = {"hooks": [{"type": "command", "command": "echo bye"}]}
    settings.write_text(json.dumps({"model": "opus", "hooks": {EVENT: [keep_group], "Stop": [stop_group]}}), encoding="utf-8")
    (home / ".codex").mkdir()
    (home / CODEX_HOOKS).write_text(
        json.dumps(
            {
                "description": "我自己的钩子",
                "hooks": {
                    "SessionStart": [{"hooks": [{"type": "command", "command": "echo start"}]}],
                    EVENT: [{"hooks": [{"type": "command", "command": "echo hi"}]}],
                },
            }
        ),
        encoding="utf-8",
    )

    install()
    assert len(mine(read(home, CLAUDE_SETTINGS)["hooks"][EVENT])) == 1 and len(mine(read(home, CODEX_HOOKS)["hooks"][EVENT])) == 1

    result = install("unlink")

    assert result.code == 0, result.output
    data = read(home, CLAUDE_SETTINGS)
    assert data["model"] == "opus"
    assert data["hooks"][EVENT] == [keep_group] and data["hooks"]["Stop"] == [stop_group], data
    codex = read(home, CODEX_HOOKS)
    assert codex["description"] == "我自己的钩子" and len(codex["hooks"]["SessionStart"]) == 1, codex
    assert codex["hooks"][EVENT] == [{"hooks": [{"type": "command", "command": "echo hi"}]}], codex
    assert "已移除监工" in result.output or "监工" in result.output, result.output


def test_自检会查监工在不在_没有监工的_AI_软件_如实说可以自己叫诊断(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()

    before = install("check")
    install()
    after = install("check")

    assert "监工（Claude Code）：没装" in before.output, before.output
    assert "监工（Claude Code）：已装上" in after.output, after.output
    assert "监工（WorkBuddy）：这个 AI 软件里没有监工" in after.output, after.output
    assert "叫「诊断」" in after.output, after.output


def codex_trust(home: Path, event: str, *, dotted: bool = False) -> str:
    """会员在 Codex 的「Hooks need review」里信任了某个事件上的监工：信任记录的一种写法。"""
    key = f"file:{home / CODEX_HOOKS}:{event}:0:0"
    if dotted:
        return f'hooks.state."{key}".trusted_hash = "sha256:abc"\n'
    return f'[hooks.state."{key}"]\ntrusted_hash = "sha256:abc"\n'


CODEX_EVENTS = ("user_prompt_submit", "session_start", "stop")


def test_Codex_里也装上监工_并告诉会员还要在_Codex_里点信任(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """Codex 0.174.0 起的规矩：新加的钩子要会员本人在启动时的「Hooks need review」里信任了才会跑。"""
    (home / ".codex").mkdir()

    result = install()

    assert result.code == 0, result.output
    hooks = mine(read(home, CODEX_HOOKS)["hooks"][EVENT])
    assert len(hooks) == 1 and "watch --harness codex" in hooks[0]["command"], hooks
    assert "Hooks need review" in result.output and "Trust all and continue" in result.output, result.output
    checked = install("check")
    assert "监工（Codex）：已在配置里" in checked.output and "还有 3 条没信任" in checked.output, checked.output


def test_Codex_那边信任过全部监工之后_自检如实说(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    (home / ".codex").mkdir()
    install()
    (home / CODEX_CONFIG).write_text(
        '[features]\nhooks = true\n\n' + "".join(codex_trust(home, event) for event in CODEX_EVENTS), encoding="utf-8"
    )

    checked = install("check")

    assert "已信任" in checked.output and "没信任" not in checked.output, checked.output


def test_Codex_只信任了一部分监工时_自检说清还有几条没信任(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """表写法与点号写法都认；不再只看第一条「每说一句话」的。"""
    (home / ".codex").mkdir()
    install()
    (home / CODEX_CONFIG).write_text(
        '[features]\nhooks = true\n\n'
        + codex_trust(home, "user_prompt_submit")
        + codex_trust(home, "session_start", dotted=True),
        encoding="utf-8",
    )

    checked = install("check")

    assert "还有 1 条没信任" in checked.output, checked.output
    assert "Hooks need review" in checked.output and "Trust all and continue" in checked.output, checked.output
    assert "已信任它" not in checked.output, checked.output


def test_Codex_的钩子功能被会员关掉时_如实说怎么打开(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    (home / ".codex").mkdir()
    (home / CODEX_CONFIG).write_text('[model = "x"]\n\n[features]\nhooks = false\n', encoding="utf-8")

    result = install()

    assert result.code == 0, result.output
    assert "codex features enable hooks" in result.output, result.output
    assert "被关掉了" in install("check").output


def test_新开对话那一次也挂上监工_用来顺手查更新_卸载时一并拆掉(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()
    (home / ".codex").mkdir()

    install()

    for relative in (CLAUDE_SETTINGS, CODEX_HOOKS):
        start = mine(read(home, relative)["hooks"]["SessionStart"])
        assert len(start) == 1 and "watch --event start" in start[0]["command"], start
        assert start[0]["timeout"] >= 15, start  # 它要联网问一句，得多等一会儿；但也不能没完没了
        checked = install("check")
        assert "已装上" in checked.output, checked.output

    install("unlink")

    for relative in (CLAUDE_SETTINGS, CODEX_HOOKS):
        assert "SessionStart" not in read(home, relative)["hooks"], relative  # 事件里只剩 MMB 的，就整项拿掉


def test_Claude_Code_里一轮对话结束时也挂上监工_跟会员说清楚_卸载时一并拆掉(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()

    result = install()

    assert result.code == 0, result.output
    stop = mine(read(home, CLAUDE_SETTINGS)["hooks"]["Stop"])
    assert len(stop) == 1 and "watch --event stop" in stop[0]["command"], stop
    assert stop[0]["type"] == "command" and stop[0]["timeout"] <= 10, stop
    assert "一轮对话结束时" in result.output and "只拦一次" in result.output, result.output  # 说清它会拦一下
    assert "监工（Claude Code）：已装上" in install("check").output

    install("unlink")

    assert "Stop" not in read(home, CLAUDE_SETTINGS)["hooks"]  # 事件里只剩 MMB 的，就整项拿掉


def test_Codex_里一轮对话结束时也挂上监工_跟会员说清楚_卸载时一并拆掉(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """Codex 0.174.0 的 Stop 输出认 decision: block + reason，和 Claude Code 一样拦一下。"""
    (home / ".claude").mkdir()
    (home / ".codex").mkdir()

    result = install()

    assert result.code == 0, result.output
    for relative in (CLAUDE_SETTINGS, CODEX_HOOKS):
        stop = mine(read(home, relative)["hooks"]["Stop"])
        assert len(stop) == 1 and "watch --event stop" in stop[0]["command"], (relative, stop)
        assert stop[0]["type"] == "command" and stop[0]["timeout"] <= 10, (relative, stop)
    assert "一轮对话结束时" in result.output and "只拦一次" in result.output, result.output  # 说清它会拦一下
    assert "监工（Codex）：已在配置里" in install("check").output

    install("unlink")

    for relative in (CLAUDE_SETTINGS, CODEX_HOOKS):
        assert "Stop" not in read(home, relative)["hooks"], relative  # 事件里只剩 MMB 的，就整项拿掉


def test_会员的_Codex_里已有一个别家的_Stop_钩子时_MMB_另加一组_不动它的(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".codex").mkdir()
    theirs = {"hooks": [{"type": "command", "command": "echo 会员自己的收尾提醒"}]}
    (home / CODEX_HOOKS).write_text(json.dumps({"hooks": {"Stop": [theirs]}}, ensure_ascii=False), encoding="utf-8")

    result = install()

    assert result.code == 0, result.output
    stop = read(home, CODEX_HOOKS)["hooks"]["Stop"]
    assert len(stop) == 2 and stop[0] == theirs and len(mine(stop)) == 1, stop  # 会员原有的那一组原样在前


def test_写进两个宿主的一轮结束时那条命令_交给_shell_跑_拦的时候输出的正是要的那个_JSON(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()
    (home / ".codex").mkdir()
    install()
    commands = [mine(read(home, relative)["hooks"]["Stop"])[0]["command"] for relative in (CLAUDE_SETTINGS, CODEX_HOOKS)]
    ended = {"session_id": "s1", "cwd": str(package), "last_assistant_message": "安装失败了，还是报错。"}

    for command in commands:
        blocked = through_shell(command, json.dumps(ended).encode("utf-8"))
        once_more = through_shell(command, json.dumps({**ended, "stop_hook_active": True}).encode("utf-8"))

        assert blocked.returncode == 0, blocked.stderr
        assert json.loads(blocked.stdout.decode("utf-8"))["decision"] == "block", blocked.stdout  # 标准输出上只有这一个 JSON
        assert once_more.returncode == 0 and once_more.stdout == b"", once_more  # 同一轮的第二回：什么都不说


def test_Codex_还是旧版的那两条时_自检说对不上_不拿信任状态盖掉它(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """老版本只有「每说一句话」和「新开对话」两条；没重跑安装命令时，自检要指出少了「一轮结束」那条。"""
    (home / ".codex").mkdir()
    install()
    hooks = read(home, CODEX_HOOKS)
    del hooks["hooks"]["Stop"]
    (home / CODEX_HOOKS).write_text(json.dumps(hooks, ensure_ascii=False), encoding="utf-8")
    (home / CODEX_CONFIG).write_text(
        "[features]\nhooks = true\n\n"
        + codex_trust(home, "user_prompt_submit")
        + codex_trust(home, "session_start"),
        encoding="utf-8",
    )

    checked = install("check")

    line = next(row for row in checked.output.splitlines() if "监工（Codex）" in row)
    assert "装过，但跟现在这份 MMB 对不上" in line, line


def test_Windows_上试运行命令时_依次试_cmd_powershell_pwsh() -> None:
    """Codex 在 Windows 上默认用 PowerShell（pwsh 优先）；票里允许把候选列表抽成纯函数来测。"""
    from mmb import hosthooks

    windows = hosthooks.probe_shells("py install.py watch", platform="win32")
    assert [shell[0] for shell in windows] == ["cmd.exe", "powershell", "pwsh"], windows
    assert windows[2][1:] == ["-NoProfile", "-Command", "py install.py watch"], windows
    assert hosthooks.probe_shells("python3 install.py watch", platform="linux") == [["sh", "-c", "python3 install.py watch"]]


def test_这次没看到某个_AI_软件时_提醒以后装了再运行一次安装命令(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (home / ".claude").mkdir()  # 只装了 Claude Code，还没装 Codex

    result = install()

    assert "以后装了 Codex，运行一次安装命令就能把监工装上" in result.output, result.output


def test_已经装上的_AI_软件不会被提醒以后装了再跑(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    (home / ".claude").mkdir()
    (home / ".codex").mkdir()

    result = install()

    assert "以后装了 Codex" not in result.output, result.output
    assert "以后装了 Claude Code" not in result.output, result.output


def test_监工没装上时_回传提示按平台写_Windows_上是_py(
    package: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mmb import hosthooks
    from mmb.report import Report

    (home / ".claude").mkdir()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(hosthooks, "probe", lambda command: "试运行没跑通")
    report = Report()

    hosthooks.set_up(package, {"claude-code"}, report)

    fixes = "\n".join(problem.fix for problem in report.problems)
    assert "py install.py feedback --install" in fixes, fixes
