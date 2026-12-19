"""git pull 之后的自动同步：往这份 clone 里写一个 post-merge 钩子，拉取之后自动重新链接。

别人的钩子不碰：那个位置上已经有不是 MMB 写的钩子时只说明，不覆盖。
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import REPO
from .links import reason, show
from .report import Report
from .usage import entry_command

# git pull 之后自动同步用的钩子。靠 MARKER 认出「这是 MMB 写的」，别人的钩子不碰。
HOOK_NAME = "post-merge"
HOOK_MARKER = "# mmb:post-merge"


def git(repo: Path, *args: str) -> str | None:
    """在这个仓库里运行一条 git 命令并返回输出；没有 git、或这里不是 git 仓库时返回 None。"""
    try:
        done = subprocess.run(
            ["git", "-C", os.fspath(repo), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


@dataclass(frozen=True)
class HookSpot:
    """自动同步钩子该写在哪。path 为 None 表示写不了，blocked 说明原因。"""

    path: Path | None
    blocked: str = ""


def hook_spot(repo: Path = REPO) -> HookSpot:
    """找到这个仓库 clone 的 post-merge 钩子文件。"""
    hooks = git(repo, "rev-parse", "--git-path", "hooks")
    if hooks is None:
        return HookSpot(None, "这台机器上没有 git，或者这个目录不是 git 仓库（比如解压出来的副本）")
    if git(repo, "config", "--get", "core.hooksPath") is not None:
        # 那是所有仓库共用的钩子目录，往里写会让每次 git pull 都跑 MMB 的命令
        return HookSpot(None, "这台机器的 git 把钩子统一放在别的目录（core.hooksPath），为了不影响你的其它仓库，没有往那里写")
    path = Path(hooks)
    if not path.is_absolute():
        path = repo / path
    return HookSpot(path / HOOK_NAME, "")


def quote(text: str) -> str:
    """按 sh 的单引号规则包起来，路径里有空格也不会被拆开。"""
    return "'" + text.replace("'", "'\\''") + "'"


def hook_command(overrides: dict[str, Path]) -> str:
    """钩子里那一行命令：用装它时的那个 Python，跑这个仓库的 link --quiet，带上当时的 --target。"""
    command = f"{quote(Path(sys.executable).as_posix())} {quote((REPO / 'install.py').as_posix())} link --quiet"
    for key, path in overrides.items():
        command += f" --target {quote(f'{key}={Path(path).as_posix()}')}"
    return command


def hook_text(command: str) -> str:
    """钩子文件的内容。"""
    return (
        "#!/bin/sh\n"
        f"{HOOK_MARKER} —— Make Money Buddy 自动同步：git pull 之后，把新增、下架、改名的 skill 同步到各宿主。\n"
        "# 由 install.py 写入。运行 install.py unlink 会连同链接一起移除它；手工删掉本文件只是关闭自动同步。\n"
        f'{command} || echo "Make Money Buddy：git pull 之后没能自动同步 skill 链接。'
        f'请到仓库目录手动运行：{entry_command()}"\n'
    )


@dataclass(frozen=True)
class HookStatus:
    """自动同步钩子现在的状态。"""

    on: bool
    detail: str  # 需要会员知道的一句话；没有则空


def read_hook_status(spot: HookSpot) -> HookStatus:
    """看自动同步钩子现在是什么情况。"""
    if spot.path is None:
        return HookStatus(False, f"{spot.blocked}。以后更新仓库之后，请手动运行一次安装命令")
    if not os.path.lexists(spot.path):
        return HookStatus(False, "运行一次安装命令即可开启")
    try:
        is_ours = HOOK_MARKER in spot.path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        is_ours = False
    if not is_ours:
        return HookStatus(
            False,
            f"仓库里已经有一个不是 MMB 写的 {HOOK_NAME} 钩子（{show(spot.path)}），没有覆盖它。"
            "以后 git pull 之后，请手动运行一次安装命令",
        )
    return HookStatus(True, "")


def set_up_hook(command: str, report: Report, repo: Path = REPO) -> None:
    """在这个仓库的 clone 里开启 git pull 后的自动同步。"""
    spot = hook_spot(repo)
    status = read_hook_status(spot)
    if spot.path is None or (not status.on and os.path.lexists(spot.path)):
        # 写不了，或者那个位置上已经是别人的钩子：只说明，不硬来
        report.notes.append(f"自动同步没开启：{status.detail}")
        return
    current = spot.path.read_text(encoding="utf-8", errors="replace") if status.on else ""
    wanted = hook_text(command)
    if current == wanted:
        return  # 已经是最新的
    try:
        spot.path.parent.mkdir(parents=True, exist_ok=True)
        spot.path.write_text(wanted, encoding="utf-8", newline="\n")
        spot.path.chmod(0o755)
    except OSError as error:
        report.notes.append(
            f"自动同步没开启：钩子文件 {show(spot.path)} 写不进去（{reason(error)}）。"
            "以后 git pull 之后，请手动运行一次安装命令"
        )
        return
    if status.on:
        report.changes.append("已更新自动同步钩子")
    else:
        report.changes.append("已开启自动同步：以后 git pull 之后，新增或下架的 skill 会自动同步，不用重复运行本命令")
