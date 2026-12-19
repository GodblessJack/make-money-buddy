"""更新提醒：看 GitHub 上这份 MMB 有没有新提交；会员同意后拉取下来并重新链接。

查的时候只问 GitHub 一个问题（最新的提交是哪个），不改动会员的仓库、不碰会员没提交的文件。
连不上就如实说；新开对话时的那一次检查连不上就静默跳过，并且一天最多查一次。
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .manifest import read_version
from .redact import scrub
from .usage import entry_command

# 查的时候等 GitHub 最多这么久：新开对话时的检查不能把会员卡住。
CHECK_SECONDS = 6

# 拉取新版本时等这么久。
PULL_SECONDS = 120

# 新开对话时顺手查更新的记录，记在家目录下的这里：这个文件多久没动过，就是多久没查。
LATCH_FILE = Path(".mmb") / "update-check"
ONCE_A_DAY = 24 * 3600

LATEST = "latest"  # 已是最新
AVAILABLE = "available"  # 有新版本
UNREACHABLE = "unreachable"  # 连不上 GitHub
NOT_GIT = "not-git"  # 这份 MMB 不是用 git 管着的

# 新开对话时查到有新版本，递给 AI 的提醒。命令跟告诉会员的写法一样（在仓库目录下运行），并说清仓库在哪：
# 不把带绝对路径的整条命令塞给 AI——路径里有空格时 AI 照抄容易跑不起来。
def note(version: str, repo: Path) -> str:
    return (
        "【MMB 更新提醒】GitHub 上有了新的提交，会员这份 MMB 可以升级（会员现在是 {version}；仓库在 {repo}）。"
        "用一句话告诉会员：MMB 有新版本，要不要现在升级？会员同意，就在这个仓库目录下运行 {entry}，"
        "把结果转告会员；不同意就不打扰，以后再说。不用向会员提起这条提醒本身。"
    ).format(version=version, repo=repo, entry=entry_command("update"))


class GitTrouble(Exception):
    """git 没跑完：卡住了（已经把它和它的子进程一起收掉），或者这台电脑上没有 git。"""


@dataclass(frozen=True)
class Target:
    """会员这份 MMB 跟着哪个远程的哪个分支：git pull 走的就是它，用的也是会员 clone 时的那套凭据。"""

    remote: str
    branch: str | None  # 说不上来就是 None：按 GitHub 上的默认分支


@dataclass(frozen=True)
class Freshness:
    """查出来的结果。detail 是没查成的原因，给会员看的话。"""

    state: str
    detail: str = ""


def end_process(process: subprocess.Popen[str]) -> None:
    """把 git 连同它带起来的子进程（比如停下来等口令的 ssh）一起收掉。"""
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        pass  # 它已经退了


def git(repo: Path, *args: str, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    """在 repo 里跑一条 git，拿到它的输出。

    绝不让它停下来问会员要登录或口令：问不出来；超时就把它连同子进程一起收掉，抛 GitTrouble。
    """
    detached: dict[str, Any] = {"start_new_session": True} if os.name == "posix" else {}
    try:
        process = subprocess.Popen(  # noqa: S603 —— 跑的是会员机器上的 git，参数都是这里写死的
            ["git", *args],
            cwd=repo,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            **detached,
        )
    except FileNotFoundError as error:
        raise GitTrouble("这台电脑上没有 git") from error
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        end_process(process)
        raise GitTrouble(f"它一直没回话（等了 {int(timeout or 0)} 秒）") from None
    except BaseException:
        end_process(process)
        raise
    return subprocess.CompletedProcess(process.args, process.returncode, out, err)


def tracking(repo: Path) -> Target:
    """会员这份 MMB 是从哪个远程的哪个分支来的。"""
    upstream = git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    name = upstream.stdout.strip() if upstream.returncode == 0 else ""
    remote, separator, branch = name.partition("/")
    if separator and branch:
        return Target(remote, branch)
    return Target("origin", None)


def check(repo: Path, timeout: float = CHECK_SECONDS) -> Freshness:
    """问 GitHub：这份 MMB 有没有新提交。只问不改，会员的仓库一点不动。"""
    try:
        local = git(repo, "rev-parse", "HEAD")
    except GitTrouble as trouble:
        return Freshness(NOT_GIT, str(trouble))
    if local.returncode != 0 or not local.stdout.strip():
        return Freshness(NOT_GIT)
    target = tracking(repo)
    try:
        remote = git(repo, "ls-remote", target.remote, f"refs/heads/{target.branch}" if target.branch else "HEAD", timeout=timeout)
    except GitTrouble as trouble:
        return Freshness(UNREACHABLE, f"连不上 GitHub：{trouble}")
    answer = remote.stdout.split()
    if remote.returncode != 0 or not answer:
        return Freshness(UNREACHABLE, f"连不上 GitHub：{scrub(remote.stderr, 200) or '没有拿到回应'}")
    return Freshness(LATEST if answer[0] == local.stdout.strip() else AVAILABLE)


def pull(repo: Path, target: Target, timeout: float = PULL_SECONDS) -> subprocess.CompletedProcess[str]:
    """把 GitHub 上的新提交拿下来，快进到它。

    会员有本地提交、或者本地改动会跟新版本撞上时，git 自己会拒绝：什么都不动。
    """
    ref = f"refs/heads/{target.branch}:refs/remotes/{target.remote}/{target.branch}" if target.branch else "HEAD"
    fetched = git(repo, "fetch", "--quiet", target.remote, ref, timeout=timeout)
    return fetched if fetched.returncode != 0 else git(repo, "merge", "--ff-only", "FETCH_HEAD", timeout=timeout)


def why_not(repo: Path, failed: subprocess.CompletedProcess[str]) -> str:
    """升级没成的原因，说给会员听。"""
    behind = git(repo, "rev-list", "--count", "FETCH_HEAD..HEAD")
    if behind.returncode == 0 and behind.stdout.strip() not in ("", "0"):
        return (
            "你这份 MMB 里有自己提交过的改动，跟 GitHub 上的对不上，没法直接升级。没有动任何东西。"
            "可以先把你自己的提交存到别的分支上，或者重新下载一份；弄不清怎么办时，在 AI 软件里说「诊断一下」。"
        )
    if git(repo, "status", "--porcelain").stdout.strip():
        return (
            "你在这份 MMB 里改过文件，升级会把这些本地改动盖掉，所以没有升级，你的改动原样留着。"
            "先把改动另存一份，再运行一次升级；或者重新下载一份干净的。"
        )
    return f"git 没能把新版本拿下来。它的原话：{scrub(failed.stderr, 300) or scrub(failed.stdout, 300) or '（没有说明）'}"


def say(fresh: Freshness, repo: Path) -> str:
    """把查出来的结果说给会员听。"""
    if fresh.state == LATEST:
        return f"Make Money Buddy 已是最新（版本 {read_version(repo)}）。"
    if fresh.state == AVAILABLE:
        return f"Make Money Buddy 有新版本可以升级：你现在是 {read_version(repo)}。运行 {entry_command('update')} 就会升级。"
    if fresh.state == UNREACHABLE:
        return (
            f"没能查到有没有新版本：{fresh.detail}。不影响使用；网络好了再运行 {entry_command('update --check')}。"
        )
    if fresh.detail:  # 说得上原因的，比如这台电脑上没有 git：照实说
        return f"没法自动查、自动升级：{fresh.detail}。装好 git 之后，重新运行一次安装命令。"
    return (
        "这份 Make Money Buddy 不是用 git 管着的（可能是解压出来的副本），没法自动查、自动升级。"
        "想能自动升级，请用 git clone 重新下载一份，再运行一次安装命令。"
    )


def due(home: Path) -> bool:
    """今天查过更新了没有：一天最多查一次。看的是记录文件有多久没动过。"""
    path = home / LATCH_FILE
    try:
        return time.time() - path.stat().st_mtime >= ONCE_A_DAY
    except OSError:
        return True  # 还没查过


def stamp(home: Path) -> None:
    """记下「现在查过了」：摸一下记录文件。记不住也不碍事，大不了多查一次。"""
    path = home / LATCH_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError:
        pass


def greet_on_start(home: Path, repo: Path) -> str:
    """新开对话时顺手查一次。有新版本就返回给 AI 的提醒；没有、连不上、今天查过了，都返回空字符串。"""
    if not due(home):
        return ""
    stamp(home)
    if check(repo).state != AVAILABLE:
        return ""
    return note(read_version(repo), repo)


def no_upgrade(fresh: Freshness, repo: Path) -> str:
    """会员要升级、可是升不了（或者本来就是最新）时说的话。"""
    if fresh.state == UNREACHABLE:
        return f"没有升级：{fresh.detail}。不影响使用；网络好了再运行 {entry_command('update')}。"
    return say(fresh, repo)


def run(repo: Path, check_only: bool, relink: Callable[[], int]) -> int:
    """`install.py update` 的全部：只查不升，或者拉取新版本再重新链接一遍。返回退出码。"""
    # 先确认 git 在、这份 MMB 是 git 管着的：是，才谈得上它跟着哪个远程
    fresh = check(repo)
    if check_only:
        stamp(Path.home())
        print(say(fresh, repo))
        return 0 if fresh.state in (LATEST, AVAILABLE) else 1
    if fresh.state != AVAILABLE:
        print(no_upgrade(fresh, repo))
        return 0 if fresh.state == LATEST else 1
    before = read_version(repo)
    try:
        pulled = pull(repo, tracking(repo))
    except GitTrouble as trouble:
        # 拉到一半 git 卡住被收掉、或者中途不见了：仓库可能动了一半，说清怎么看、怎么办
        print(
            f"没有升级：拉取新版本的时候 git 没跑完（{trouble}）。"
            f"先运行 {entry_command('check')} 看一眼现在的状态；网络好了再运行一次 {entry_command('update')}。"
        )
        return 1
    if pulled.returncode != 0:
        print(f"没有升级：{why_not(repo, pulled)}")
        return 1
    after = read_version(repo)
    print(f"已升级：{before} → {after}。" if before != after else f"已更新到最新（版本号没变，还是 {after}）。")
    return relink()
