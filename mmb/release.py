"""发版：把后台仓库里的发布包同步到公开仓库。

公开仓库是货架，会员从那里克隆；后台仓库是真身，开发只在这里进行（ADR-0010）。两边靠版本号对上：
公开仓库每多一条提交就是一个版本，提交里注明来自后台仓库的哪一次提交。
推上去之前先假装自己是会员：把这一版克隆下来，装一遍、自检一遍、卸载一遍，走通了才推——发出去的东西收不回来。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from . import REPO, usage
from .installer import configure_stdio
from .manifest import BUCKETS, PLUGIN_JSON, PackageError, read_manifest, read_manifest_skills
from .redact import scrub
from .update import GitTrouble, end_process, git

# 发版配置：公开仓库的地址。它在 mmb/ 下，但不带给会员。
CONFIG_FILE = Path("mmb") / "release.json"

# 发布包里原样带走的顶层文件与目录；清单里列出的 skill 另算。
ROOT_FILES = ("install.py", "README.md", ".gitignore")
ROOT_DIRS = ("mmb", ".claude-plugin")

# mmb/ 里给维护者用的三样，不带给会员：发版的两样，和校验命令的逻辑——
# 会员要跑的代码一处都不用它们（监工要读问问的路由表，所以 routes.py 随包走）。
NOT_SHIPPED = ("mmb/release.py", "mmb/release.json", "mmb/verify.py")

# README.md 里从这一行起只留给后台仓库看（交接资料、维护者入口），发版时不带出去。
README_CUT = "<!-- 后台仓库：从这一行起只留在后台，发版时不带出去 -->"

# 公开仓库的分支名；版本标签是清单里的版本号前面加一个 v。
BRANCH = "main"

# 测试快照推去的分支：生成物，每次发版整体覆盖——只有这一条分支允许覆盖推送，别的分支不行。
# 它触发公开仓库里的三系统自动测试（公开仓库的标准运行器不计费）；会员与官网都不经过它。
CI_BRANCH = "ci"

# 测试快照比发布包多带的：测试与校验命令要用的东西。README 仍只带分界标记之前给会员看的部分。
CI_PATHS = ("tests", "requirements-dev.txt", "pyproject.toml", "release.py", "verify.py", "acceptance.py")

# 发布包里故意不带的维护者模块，测试却要用（根上的 release.py 与 verify.py 也依赖它们）。
CI_MAINTENANCE = ("mmb/release.py", "mmb/verify.py", "mmb/routes.py")

# 校验命令要读的约定文件与每个桶的说明：快照里现生成最小的一份，不把后台仓库的原文放上公开的 ci 分支。
CI_STUBS = {
    "AGENTS.md": "# 测试快照\n\n这是发版时生成的测试快照，不是后台仓库本身。\n",
    "CLAUDE.md": "@AGENTS.md\n",
}

# 测试快照里那份给 ci 分支用的工作流；它由发版命令写出来，后台仓库里没有这个长期文件。
CI_WORKFLOW_PATH = ".github/workflows/ci.yml"

# 在快照里跑一遍全部测试最多等这么久；超时就当没跑绿，不推。
# 初始化三道闸之后安装会自动跑依赖与扫描，整套测试在本机要约 15–40 分钟：给足 45 分钟。
SNAPSHOT_SECONDS = 2700

# pytest 在管道里也可能带着颜色控制符；读它的输出前先抹掉。
ANSI_COLOR = re.compile(r"\x1b\[[0-9;]*m")

# 给 ci 分支用的工作流。写在发版命令里而不是后台仓库里：后台仓库不用长期多一个 workflows 文件，
# 发布包里也不会出现它。触发条件就是 ci 这条分支本身，不再带后台仓库那个 MMB_HOSTED_CI 开关。
CI_WORKFLOW = """\
# 由发版命令生成在公开仓库的 ci 分支上：这是测试快照，不是给会员的发布包。
# 公开仓库的 main 分支只放发布包；这条分支每次发版整体覆盖。
# 三系统各跑一遍全部测试与「安装 → 自检 → 卸载」，Ubuntu 上另跑类型检查与约定检查。

name: 三系统测试

on:
  push:
    branches: [ci]
  workflow_dispatch:

permissions:
  contents: read

env:
  # 告诉测试「这是发版生成的测试快照」：后台仓库专属的那几条测试在这里跳过。
  MMB_CI_SNAPSHOT: '1'

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

jobs:
  checks:
    name: 约定与类型（Ubuntu，Python 3.10）
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v7

      - uses: actions/setup-python@v7
        with:
          python-version: '3.10'

      - name: 装开发依赖
        run: python -m pip install -r requirements-dev.txt

      - name: 全部测试
        run: python -m pytest

      - name: 类型检查（strict）
        run: python -m mypy

      - name: 不变量与命名规范
        run: python verify.py

      - name: 清单文件
        run: |
          npm install -g @anthropic-ai/claude-code
          claude plugin validate .claude-plugin/marketplace.json --strict

  matrix:
    name: 三系统测试（${{ matrix.os }}）
    runs-on: ${{ matrix.os }}
    timeout-minutes: 40
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, macos-latest, windows-latest]
    defaults:
      run:
        shell: bash
    steps:
      - uses: actions/checkout@v7

      - uses: actions/setup-python@v7
        with:
          python-version: '3.14'

      - name: 装开发依赖
        run: python -m pip install -r requirements-dev.txt

      # 用镜像里已有的包管理器装 ffmpeg；装不上不致命——缺 ffmpeg 的测试会跳过并在日志里写明。
      - name: 装 ffmpeg（macOS）
        if: runner.os == 'macOS'
        continue-on-error: true
        run: brew install ffmpeg

      - name: 装 ffmpeg（Windows）
        if: runner.os == 'Windows'
        continue-on-error: true
        run: choco install ffmpeg -y

      - name: 全部测试
        run: python -m pytest

      # 运行器是一次性的：也不碰它自己的家目录，用一个临时家目录走一遍安装、自检、卸载。
      - name: 在临时家目录里走一遍：安装 → 自检 → 卸载
        run: |
          export HOME="$(mktemp -d)"
          if [ "$RUNNER_OS" = "Windows" ]; then
            export USERPROFILE="$(cygpath -w "$HOME")"
            py install.py
            py install.py check
            py install.py unlink
          else
            export USERPROFILE="$HOME"
            python3 install.py
            python3 install.py check
            python3 install.py unlink
          fi
"""

# 连 GitHub（克隆、推送）最多等这么久；假装会员装一遍时每一步最多等这么久，收掉它之后最多再等这么久把它的残话说完。
NETWORK_SECONDS = 120
STEP_SECONDS = 300
WRAP_UP_SECONDS = 5

# 各种协议默认的端口：地址里把它写出来了，也不算另一个地址。
DEFAULT_PORTS = {"https": "443", "http": "80", "ssh": "22"}

# 同一个地方的另一个名字：22 端口被挡住时，GitHub 的 ssh 走这个地址。
HOST_ALIASES = {"ssh.github.com": "github.com"}

USAGE = (
    "用法：python3 release.py              发版：把发布包发到公开仓库（先列出来，输入「发版」才发）\n"
    "      python3 release.py --dry-run    只列不发：看会带出去哪些文件\n"
    "      python3 release.py --check      只检查不发：假装会员装一遍\n"
    "      python3 release.py --yes        不问直接发\n"
    "\n"
    "在后台仓库的根目录里运行。发的是已经提交的内容；工作区里还有没提交的改动、发布包里还有没提交的文件时它不肯发。\n"
    "公开仓库的地址写在 mmb/release.json 的 repo 里。几个选项同时写时，按「只列不发」优先、其次「只检查不发」。\n"
    "发版还会把一份测试快照推到公开仓库的 ci 分支（三系统测试在那里跑，不发给会员）；ci 推不上去不影响发版。\n"
    "\n"
    "选项：\n"
    "  --dry-run           只列不发\n"
    "  --check             只做发版前的检查，不推上去\n"
    "  --yes               不问「确认发版」，直接发\n"
    "  -h, --help          看这份用法说明\n"
)


class ReleaseError(Exception):
    """发不了版。消息是给维护者看的中文，写明该怎么改。"""


def parse(argv: list[str] | None) -> argparse.Namespace:
    """发版命令的参数；用法说明与写错参数时的提示都是中文的。"""
    parser = usage.Parser(prog="python3 release.py", usage_text=USAGE, entry="python3 release.py")
    parser.add_argument("--dry-run", action="store_true", help="只列不发")
    parser.add_argument("--check", action="store_true", help="只做发版前的检查，不推上去")
    parser.add_argument("--yes", action="store_true", help="不问直接发")
    return parser.parse_args(argv)


def read_config(repo: Path) -> str:
    """读发版配置：公开仓库的地址。"""
    shown = CONFIG_FILE.as_posix()
    how = '在里面写上公开仓库的地址：{"repo": "https://github.com/<账号>/<仓库>.git"}'
    try:
        data = json.loads((repo / CONFIG_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ReleaseError(f"找不到发版配置 {shown}。{how}。") from error
    except (OSError, ValueError) as error:
        raise ReleaseError(f"发版配置 {shown} 读不出来（{error}）。{how}。") from error
    where = data.get("repo") if isinstance(data, dict) else None
    if not isinstance(where, str) or not where.strip():
        raise ReleaseError(f"发版配置 {shown} 里要有一项 repo，写公开仓库的地址。{how}。")
    return where.strip()


def peeled(address: str) -> tuple[str, str]:
    """把一个仓库地址拆成（协议，其余部分），顺手统一大小写、把反斜杠当斜杠。

    没写协议的 ssh 简写——git@主机:甲/乙.git、主机:甲/乙.git——把用户名后面（或主机名后面）那个冒号当成路径的分隔。
    Windows 的盘符（c:）里没有点，不会被当成主机名。
    """
    text = address.strip().replace("\\", "/").lower()
    scheme, separator, rest = text.partition("://")
    if separator:
        return scheme, rest
    first = text.partition("/")[0]
    if "@" in first or "." in first.partition(":")[0]:
        user, at, tail = text.partition("@")
        return "", tail.replace(":", "/", 1) if at else text.replace(":", "/", 1)
    return "", text


def plain_address(address: str) -> str:
    """把一个仓库地址归成「主机/路径」的样子，好认出写法不同、其实是同一个仓库的地址。

    认得这几种写法：https://github.com/甲/乙.git、https://用户@github.com/甲/乙、git@github.com:甲/乙.git、
    github.com:甲/乙.git、ssh://git@github.com/甲/乙.git、file:///某个目录/乙.git，还有本地的绝对路径。
    大小写、用户名、斜杠的多与少、.git 后缀、写出来的默认端口、GitHub 的 ssh 别名，都不算区别。宁可多拦：
    认不出来的照原样比（比如本地的相对路径跟绝对路径认不成同一个）。
    """
    scheme, rest = peeled(address)
    host, _, path = rest.partition("/")
    host = host.partition("@")[2] if "@" in host else host
    default_port = DEFAULT_PORTS.get(scheme)
    if default_port and host.endswith(f":{default_port}"):
        host = host[: -len(default_port) - 1]
    name, _, port = host.partition(":")
    if scheme and (not port or port == "443"):  # 22 端口被挡住时，GitHub 的 ssh 走的是 ssh.github.com:443
        host = HOST_ALIASES.get(name, host)
    return f"{host}/{tidy(path)}"


def tidy(path: str) -> str:
    """路径：斜杠的多与少、.git 后缀都不算区别（甲//乙/、甲/乙.git、甲/乙 是同一个）。"""
    return "/".join(part for part in path.split("/") if part).removesuffix(".git")


def same_place(left: str, right: str) -> bool:
    """两个仓库地址指的是不是同一个仓库。"""
    return plain_address(left) == plain_address(right)


def shown_address(address: str) -> str:
    """给维护者看的地址：里面带着的账号、口令不显示。"""
    scheme, separator, rest = address.partition("://")
    if not separator:  # git@主机:甲/乙.git 这种 ssh 简写：里面只有用户名，没有口令，原样给人看
        return address  # （去过一遍抹钥匙的规则，反而会把主机名当成「有人报的账号」吃掉）
    user, at, tail = rest.partition("@")
    if at and "/" not in user:  # 第一个斜杠之前的「@」隔开的是用户名（可以带着口令），不是路径里的字符
        rest = tail
    return scrub(scheme + separator + rest, 300)


def actions_page(address: str) -> str:
    """公开仓库的 Actions 页地址；认不出是 GitHub 上的仓库就给空字符串，只说「公开仓库的 Actions 页」。"""
    host, _, path = plain_address(address).partition("/")
    parts = [part for part in path.split("/") if part]
    if host == "github.com" and len(parts) == 2:
        return f"https://github.com/{parts[0]}/{parts[1]}/actions"
    return ""


def own_remotes(repo: Path) -> list[str]:
    """后台仓库自己各个远端的地址（拉取的和推送的都算）；一个远端都没配就是空列表。"""
    found: list[str] = []
    for name in lines(repo, "读后台仓库的远端没读成", "remote"):
        # 拉取地址、推送地址各读一次；哪一种没配（比如只配了推送地址的远端），git 会报错，那就当它没有这一种地址
        for flags in ((), ("--push",)):
            found += git(repo, "remote", "get-url", "--all", *flags, name).stdout.split()
    return found


def numbers(version: str) -> tuple[int, ...]:
    """把「0.1.0」变成 (0, 1, 0)，用来比新旧。"""
    parts = version.strip().split(".")
    if not version.strip() or not all(part.isascii() and part.isdigit() for part in parts):
        raise ReleaseError(f"版本号「{version}」看不懂：应该写成数字加点，例如 0.1.0。")
    return tuple(int(part) for part in parts)


def said_by_git(done: subprocess.CompletedProcess[str], address: str = "") -> str:
    """git 说了什么：压成一行、截短、抹掉钥匙。address 是这次用到的仓库地址——它原样出现在 git 的话里时，
    换成不带账号口令的写法。"""
    said = done.stderr.strip() or done.stdout.strip() or "git 什么都没说"
    return scrub(said.replace(address, shown_address(address)) if address else said, 300)


def must(where: Path, complaint: str, *args: str, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    """在 where 里跑一条 git；没做成就把 complaint 那句话连同 git 说的一起说——发版的每一步都不能悄悄跳过去。"""
    done = git(where, *args, timeout=timeout)
    if done.returncode != 0:
        raise ReleaseError(f"{complaint}（{said_by_git(done)}）。")
    return done


def lines(where: Path, complaint: str, *args: str) -> list[str]:
    """在 where 里跑一条只读的 git，拿回它输出的一行行。没跑成就说 complaint——检查用的查询不能悄悄当成「什么都没有」。"""
    return [line for line in must(where, complaint, *args).stdout.splitlines() if line.strip()]


def package_paths(repo: Path) -> list[str]:
    """发布包在后台仓库里的路径：顶层的几样、mmb/、清单目录、清单里列出的 skill。"""
    paths = [name for name in ROOT_FILES if (repo / name).exists()] + list(ROOT_DIRS)
    return paths + [skill.relative.as_posix() for skill in read_manifest_skills(repo)]


def ci_paths(repo: Path) -> list[str]:
    """测试快照在后台仓库里取的路径：发布包，再加上测试与校验命令要用的东西。

    约定文件与 11 个桶的说明不从这里取——它们在快照里现生成最小的一份（见 CI_STUBS 与 snapshot_for_ci），
    不把后台仓库的原文放上公开的 ci 分支。
    """
    return package_paths(repo) + list(CI_PATHS) + list(CI_MAINTENANCE)


def committed(repo: Path) -> str:
    """后台仓库当前提交的编号。发版发的是已经提交的内容。"""
    done = git(repo, "rev-parse", "--verify", "HEAD")
    if done.returncode != 0 or not done.stdout.strip():
        raise ReleaseError("这个目录还没有提交过（或者不是 git 仓库）：发版发的是已经提交的内容，先提交。")
    return done.stdout.strip()


def uncommitted(repo: Path) -> list[str]:
    """已经跟踪、但还没提交的改动（文件名里有中文也照原样写）。"""
    status = lines(repo, "查后台仓库里有没有没提交的改动没查成", "-c", "core.quotepath=false", "status", "--porcelain", "--untracked-files=no")
    return [line[3:].strip() for line in status]


def loose_files(repo: Path, paths: list[str]) -> list[str]:
    """发布包的目录里还没提交进仓库的文件（被 .gitignore 忽略的缓存不算）。

    发版只带已提交的内容，这些文件会被悄悄落下——比如往 skill 里新加了一份参考资料却忘了 git add，会员拿到的就是缺的。
    """
    return lines(repo, "查发布包里有没有没提交的文件没查成", "-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard", "--", *paths)


def in_head(repo: Path, paths: list[str]) -> list[str]:
    """paths 里在后台仓库当前提交中有文件的那些。一个文件都没有的不返回（比如整个 skill 目录还没 git add）——
    抽快照时带上它们，git 会直接报错。"""
    names = must(repo, "读后台仓库当前提交里的文件清单没读成", "ls-tree", "-r", "--name-only", "-z", "HEAD").stdout.split("\0")
    return [path for path in paths if path in names or any(name.startswith(path.rstrip("/") + "/") for name in names)]


def snapshot(repo: Path, paths: list[str]) -> bytes:
    """后台仓库当前提交里发布包的一份快照（tar）。只取已经提交的内容。"""
    try:
        done = subprocess.run(  # noqa: S603 —— 跑的是这台电脑上的 git，参数都是这里拼出来的
            ["git", "archive", "HEAD", "--", *paths],
            cwd=repo,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except OSError as error:
        raise GitTrouble("这台电脑上没有 git") from error
    if done.returncode != 0:
        why = scrub(done.stderr.decode("utf-8", errors="replace"), 300)
        raise ReleaseError(f"从后台仓库里取发布包没取成（{why}）。多半是发布包里有文件还没提交进仓库。")
    return done.stdout


def inside(name: str) -> bool:
    """快照里的路径是不是规规矩矩地待在包里（不是绝对路径，也不往上跑）。"""
    return not name.startswith(("/", "\\")) and ".." not in name.replace("\\", "/").split("/")


def files_in(data: bytes, keep: tuple[str, ...] = ()) -> list[tuple[str, bytes]]:
    """快照里的文件：名字与内容，按名字排好。给维护者用的那几样（NOT_SHIPPED）不在里面，
    除非在 keep 里点了名——测试快照要带上其中几样，测试才跑得动。"""
    found: list[tuple[str, bytes]] = []
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for entry in tar.getmembers():
            if not entry.isfile() or (entry.name in NOT_SHIPPED and entry.name not in keep) or not inside(entry.name):
                continue
            stream = tar.extractfile(entry)
            if stream is not None:  # 刚确认过是文件，取不到内容的只能是快照坏了
                found.append((entry.name, stream.read()))
    return sorted(found)


def snapshot_for_ci(repo: Path) -> list[tuple[str, bytes]]:
    """测试快照里的文件：发布包 + 测试与校验要用的东西，再加上现生成的最小约定文件、桶说明与工作流。

    它是生成物，每次发版整体覆盖推到公开仓库的 ci 分支——三系统测试在那里跑，会员与官网都不经过它。
    """
    files = files_in(snapshot(repo, in_head(repo, ci_paths(repo))), keep=CI_MAINTENANCE)
    files += [(name, text.encode("utf-8")) for name, text in CI_STUBS.items()]
    files += [
        (f"skills/{bucket}/README.md", f"# {bucket}\n\n测试快照里的桶说明。\n".encode("utf-8")) for bucket in BUCKETS
    ]
    files.append((CI_WORKFLOW_PATH, CI_WORKFLOW.encode("utf-8")))
    return sorted(files)


def readme_for_members(data: bytes) -> bytes:
    """给会员看的说明：README.md 里分界标记之前的部分。没有标记就不发——宁可不发，也不把只留给后台的东西带出去。"""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ReleaseError("README.md 不是 UTF-8 编码，读不出来。把它另存为 UTF-8，再发版。") from error
    head, separator, _ = text.partition(README_CUT)
    if not separator:
        raise ReleaseError(f"README.md 里找不到这一行分界标记：{README_CUT}。它后面的内容只留在后台仓库。")
    return (head.rstrip() + "\n").encode("utf-8")


def unpack(files: list[tuple[str, bytes]], folder: Path) -> None:
    """把发布包摊开到 folder 里（先清空，只留 .git）。README 只带分界标记之前的部分。"""
    for child in folder.iterdir():
        if child.name == ".git":
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
    for name, data in files:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(readme_for_members(data) if name == "README.md" else data)


def identity(repo: Path) -> list[str]:
    """公开仓库里那条提交用什么身份：跟后台仓库的一样；后台仓库没设，就用 MMB 自己的名字。"""

    def setting(key: str) -> str:
        done = git(repo, "config", "--get", key)
        return done.stdout.strip() if done.returncode == 0 else ""

    return [
        "-c",
        f"user.name={setting('user.name') or 'Make Money Buddy'}",
        "-c",
        f"user.email={setting('user.email') or 'make-money-buddy@users.noreply.github.com'}",
    ]


def act_as_member(clone: Path, home: Path) -> tuple[str, str] | None:
    """假装自己是会员，把这一版装一遍：安装、自检、卸载。哪一步没走通就返回（哪一步，它说了什么）；都通了返回 None。

    用的是一个临时家目录，维护者自己的家目录里不会多出任何东西。哪一步卡住不结束，等够 STEP_SECONDS 秒就把它
    连同它带起来的子进程一起收掉，卡住之前说过的话照带给维护者。
    """
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "PYTHONDONTWRITEBYTECODE": "1"}
    home.mkdir()
    detached: dict[str, Any] = {"start_new_session": True} if os.name == "posix" else {}
    for step, args in (("安装", []), ("自检", ["check"]), ("卸载", ["unlink"])):
        try:
            process = subprocess.Popen(  # noqa: S603 —— 跑的是发布包里的安装命令，参数都是这里写死的
                [sys.executable, "install.py", *args],
                cwd=clone,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                **detached,
            )
        except OSError as error:
            return step, f"安装命令没跑起来（{error}）"
        timed_out = False
        try:
            out, err = process.communicate(timeout=STEP_SECONDS)
        except subprocess.TimeoutExpired:
            end_process(process)  # 它带上来的子进程（比如停下来等口令的 git）也一起收掉
            try:
                out, err = process.communicate(timeout=WRAP_UP_SECONDS)
            except subprocess.TimeoutExpired:
                out, err = b"", b""  # Windows 上只收得掉它自己：它带起来的进程还握着输出管道，不等了
            timed_out = True
        except BaseException:
            end_process(process)  # 等不下去了（比如维护者按了 Ctrl-C）：把它带上来的进程也收掉
            raise
        said = (out + err).decode("utf-8", errors="replace").strip()
        if timed_out:
            return step, (said + "\n\n" if said else "") + f"（这一步等了 {STEP_SECONDS} 秒还没结束，已经把它收掉了）"
        if process.returncode != 0:
            return step, said
    return None


def published_version(pub: Path) -> str:
    """公开仓库里现在那一版的版本号；还没有清单（仓库刚建）就是空字符串。清单坏了就说清——多半是有人在里面放了别的东西。"""
    if not (pub / PLUGIN_JSON).is_file():
        return ""
    try:
        return str(read_manifest(pub).get("version", "")).strip()
    except PackageError as error:
        raise ReleaseError(f"公开仓库里的清单读不出来（{error}）里面是不是被放了发布包以外的东西？") from error


def released_tags(pub: Path) -> list[tuple[str, tuple[int, ...]]]:
    """公开仓库里已经发过的版本：标签 v<版本号>。不是这个样子的标签（别人手工打的）不算。"""
    found: list[tuple[str, tuple[int, ...]]] = []
    for name in lines(pub, "读公开仓库里已经打过的标签没读成", "tag", "-l"):
        try:
            found.append((name, numbers(name[1:])))
        except ReleaseError:
            continue  # 不是「v 加版本号」的样子，跟发版无关
    return found


def too_old(pub: Path, version: str, fresh: tuple[int, ...]) -> str:
    """这一版的版本号发得发不得：不比公开仓库里的新、或者同名标签已经有了，就返回一句说明；发得返回空字符串。"""
    bump = "先递增 .claude-plugin/plugin.json 里的 version，提交，再发版。"
    earlier = published_version(pub)
    if earlier:
        try:
            old = numbers(earlier)
        except ReleaseError:
            raise ReleaseError(f"公开仓库里的清单写的版本号「{earlier}」看不懂：应该写成数字加点。") from None
        if fresh <= old:
            return f"版本号 {version} 不比公开仓库里的 {earlier} 新。{bump}"
    history = released_tags(pub)
    if any(tag == f"v{version}" for tag, _ in history):
        return f"公开仓库里已经有 v{version} 这个标签了。{bump}"
    highest_name, highest = max(history, key=lambda pair: pair[1], default=("", ()))
    if highest >= fresh:
        return f"版本号 {version} 不比公开仓库里已经发过的最高版本 {highest_name} 新。{bump}"
    return ""


def clone(where: Path, address: str, into: Path, complaint: str) -> None:
    """克隆一个仓库到 into；连不上就把 complaint 那句话连同 git 的话一起说。"""
    done = git(where, "clone", "--quiet", address, str(into), timeout=NETWORK_SECONDS)
    if done.returncode != 0:
        raise ReleaseError(f"{complaint}（{said_by_git(done, address)}）。")


def push(pub: Path, branch: str, tag: str, address: str) -> None:
    """分支和标签一起推：要么全都进去、要么全都不进——免得分支被拒了、标签却落进了公开仓库。"""
    done = git(pub, "push", "--atomic", "--quiet", "origin", branch, tag, timeout=NETWORK_SECONDS)
    if done.returncode == 0:
        return
    if any(word in done.stderr for word in ("non-fast-forward", "fetch first", "stale info")):
        # 从克隆公开仓库到推上去中间有几十秒，这会儿别人推了提交，git 就会拒（不是快进）
        raise ReleaseError("公开仓库在发版的这会儿被别人改动过了，这一版没有推上去——再运行一次发版命令，它从公开仓库现在的样子重新来。")
    raise ReleaseError(f"推不上去——确认这台电脑上的 git 有公开仓库的推送权限（{said_by_git(done, address)}）。")


def prepare_snapshot(room: Path, files: list[tuple[str, bytes]], who: list[str], version: str, source: str) -> Path:
    """把测试快照摊到 room/ci 里、提交成一个只有一条提交的仓库。返回那个目录。"""
    ci = room / "ci"
    ci.mkdir()
    unpack(files, ci)
    must(ci, "初始化测试快照的仓库", "init", "--quiet", "-b", CI_BRANCH)
    must(ci, "把测试快照的文件加进去", *who, "add", "--all")
    must(ci, "提交测试快照", *who, "commit", "--quiet", "-m", f"测试快照 v{version}（来自后台仓库提交 {source[:7]}）")
    return ci


def pytest_tail(said: str) -> str:
    """pytest 说的话里，只留失败/出错的那几条与最后一行汇总；堆栈不应答给维护者看。"""
    plain = ANSI_COLOR.sub("", said)
    lines = [line.strip() for line in plain.splitlines() if line.strip()]
    picked = [line for line in lines if line.startswith(("FAILED ", "ERROR "))]
    if lines:
        picked.append(lines[-1])
    unique: list[str] = []
    for line in picked:
        if line not in unique:
            unique.append(line)
    return "\n".join(scrub(line, 300) for line in unique[-20:])


def rehearse(ci: Path) -> tuple[bool, str]:
    """在快照目录里用这台电脑上的环境跑一遍 pytest；返回（过没过，它说得最要紧的几行）。

    跟假装会员装一遍一样：哪一步卡住不结束，等够 SNAPSHOT_SECONDS 秒就连同它带起来的子进程一起收掉。
    """
    # 让快照里的 pytest 按 UTF-8 出字：Windows 的管道默认是 cp1252，中文文件名会变乱码，
    # 下面按 UTF-8 解就读不回来了。
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "MMB_CI_SNAPSHOT": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    }
    detached: dict[str, Any] = {"start_new_session": True} if os.name == "posix" else {}
    try:
        process = subprocess.Popen(  # noqa: S603 —— 跑的是这台电脑上的 Python 与 pytest，参数都是这里写死的
            [sys.executable, "-m", "pytest", "-q", "--color=no"],
            cwd=ci,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **detached,
        )
    except OSError as error:
        return False, f"pytest 没跑起来（{error}）。"
    timed_out = False
    try:
        out, err = process.communicate(timeout=SNAPSHOT_SECONDS)
    except subprocess.TimeoutExpired:
        end_process(process)
        try:
            out, err = process.communicate(timeout=WRAP_UP_SECONDS)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
        timed_out = True
    except BaseException:
        end_process(process)  # 等不下去了（比如维护者按了 Ctrl-C）：把它带上来的进程也收掉
        raise
    said = (out + err).decode("utf-8", errors="replace").strip()
    if timed_out:
        return False, f"等了 {SNAPSHOT_SECONDS} 秒还没跑完，已经把它收掉了。"
    return process.returncode == 0, pytest_tail(said)


def send_test_snapshot(room: Path, repo: Path, who: list[str], version: str, source: str, target: str) -> bool:
    """把测试快照推上公开仓库的 ci 分支；推成了返回 True。

    这一步在发布包已经推上去之后才做：这里出什么差错都只如实说，不让整次发版失败。
    """
    try:
        ci = prepare_snapshot(room, snapshot_for_ci(repo), who, version, source)
        green, said = rehearse(ci)
        if not green:
            print("测试快照没有推：在快照里先跑一遍 pytest 没跑绿。发布包已经发出去了；三系统测试这次没跑。")
            if said:
                print(said)
            return False
        added = git(ci, "remote", "add", "origin", target)
        if added.returncode != 0:
            raise ReleaseError(f"给测试快照配上公开仓库的地址没配上（{said_by_git(added, target)}）")
        done = git(ci, "push", "--force", "--quiet", "origin", f"HEAD:refs/heads/{CI_BRANCH}", timeout=NETWORK_SECONDS)
        if done.returncode != 0:
            print(f"测试快照没推上去（{said_by_git(done, target)}）：发布包已经发出去了，三系统测试这次没跑；下次发版会再推。")
            return False
        return True
    except KeyboardInterrupt:
        # 发布包这时候已经推出去了：再报「没有发版」就是假话。
        print("测试快照没推：这一步被中断了。发布包已经发出去了，三系统测试这次没跑。")
        return False
    except (ReleaseError, GitTrouble, OSError) as error:
        print(f"测试快照没推上去（{error}）：发布包已经发出去了，三系统测试这次没跑；下次发版会再推。")
        return False
    except Exception as error:  # noqa: BLE001 —— 发布包已经推出去了：没料到的错也不能回头说「没有发版」
        print(
            f"测试快照没推上去（{type(error).__name__}: {scrub(str(error), 300)}）："
            "发布包已经发出去了，三系统测试这次没跑；下次发版会再推。"
        )
        return False


def list_them(names: list[str]) -> None:
    """提醒「还有没提交的」时一行一个地列出来；太多就只列前十个。"""
    for name in names[:10]:
        print(f"  {name}")
    if len(names) > 10:
        print(f"  ……还有 {len(names) - 10} 个")


def reply(question: str) -> str:
    """把问题说出口，读一行回答；没人回答、按了 Ctrl-C（比如不是在终端里运行）就是空字符串。

    标准输入按 UTF-8 读：Windows 上从管道递进来的回答默认按系统编码解析（英文系统是 cp1252），「发版」会被读坏。
    读不懂的回答不会被当成同意。
    """
    print(question)
    try:
        reconfigure = getattr(sys.stdin, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        pass  # 改不了就按它本来的样子读
    try:
        return input().strip()
    except KeyboardInterrupt:
        print()  # Ctrl-C 之后终端上缺的那个换行
        return ""
    except (EOFError, OSError, ValueError):
        return ""


def carry_out(args: argparse.Namespace) -> int:
    """发版的全部：取快照、列出来、问一句、摊进公开仓库、假装会员装一遍、推上去。"""
    target = read_config(REPO)
    source = committed(REPO)
    paths = package_paths(REPO)
    # 发版只带已经提交的内容：这两样都会被悄悄落下，所以列出来、不肯发
    left_behind = (
        ("后台仓库里还有没提交的改动", uncommitted(REPO)),
        ("发布包的目录里还有没提交进仓库的文件", loose_files(REPO, paths)),
    )
    version = str(read_manifest(REPO).get("version", "")).strip()
    fresh = numbers(version)  # 看不懂就别往下走
    files = files_in(snapshot(REPO, in_head(REPO, paths)))

    print(f"这一版是 {version}，会带出去 {len(files)} 个文件，发到 {shown_address(target)}：")
    for name, _ in files:
        print(f"  {name}")
    if args.dry_run:
        ci = snapshot_for_ci(REPO)
        print(f"测试快照会另外推到公开仓库的 {CI_BRANCH} 分支，带出去 {len(ci)} 个文件（只给三系统测试用，不发给会员）：")
        for name, _ in ci:
            print(f"  {name}")
        for title, names in left_behind:
            if names:
                print(f"注意：{title}。上面列的是已经提交的内容，没带上它们；真要发版时它不肯发，先提交。")
                list_them(names)
        print("只列不发（--dry-run）。")
        return 0
    if any(names for _, names in left_behind):
        print("没有发版：发版发的是已经提交的内容，下面这些还没提交——先提交，再运行一次：")
        for title, names in left_behind:
            if names:
                print(f"{title}：")
                list_them(names)
        return 1
    own = own_remotes(REPO)
    if any(same_place(address, target) for address in own):
        raise ReleaseError(f"公开仓库的地址（{shown_address(target)}）跟后台仓库自己的是同一个。先把后台仓库改名，再建一个同名的公开仓库，最后改 mmb/release.json。")
    if not args.yes and not args.check and reply("确认发版请输入「发版」，别的都不发：") != "发版":
        print("没有发版。")
        return 1

    with tempfile.TemporaryDirectory(prefix="mmb-release-") as name:
        room = Path(name)
        pub = room / "public"
        clone(room, target, pub, f"连不上公开仓库。先确认 {CONFIG_FILE.as_posix()} 里的地址写得对；第一次发版之前，要先建好一个空的公开仓库")
        if git(pub, "rev-parse", "--verify", "HEAD").returncode != 0:  # 空仓库：刚建的
            must(pub, "把公开仓库的分支定成 main", "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")
        else:
            complaint = too_old(pub, version, fresh)
            if complaint:
                raise ReleaseError(complaint)
        unpack(files, pub)
        who = identity(REPO)
        must(pub, "把发布包加进公开仓库", *who, "add", "--all")
        # git add 认 .gitignore：后台仓库里被忽略却又强制提交了的文件，这儿会加不进去——发出去的包就是缺的
        staged = set(lines(pub, "读公开仓库里加进去的文件没读成", "-c", "core.quotepath=false", "ls-files"))
        blocked = [name for name, _ in files if name not in staged]
        if blocked:
            shown = "、".join(scrub(name, 200) for name in blocked[:10]) + ("……" if len(blocked) > 10 else "")
            raise ReleaseError(f"发布包里有 {len(blocked)} 个文件被 .gitignore 挡住了，没加进公开仓库的提交：{shown}。先改后台仓库的 .gitignore，提交，再发版。")
        must(pub, "在公开仓库里提交", *who, "commit", "--quiet", "-m", f"v{version}：发版（来自后台仓库提交 {source[:7]}）")

        smoke = room / "smoke"
        clone(room, str(pub), smoke, "发版前的检查没做成：把这一版克隆下来时出了问题")
        print("发版前的检查：假装会员把这一版装一遍（安装、自检、卸载）……")
        trouble = act_as_member(smoke, room / "smoke-home")
        if trouble:
            step, said = trouble
            print(f"没有发版：{step}这一步没走通。安装命令是这么说的：")
            print(said or "（它什么都没说）")
            print("先在后台仓库里修好，提交，再发版。")
            return 1
        print("安装、自检、卸载都正常。")
        if args.check:
            ci = snapshot_for_ci(REPO)
            print(f"测试快照会另外推到公开仓库的 {CI_BRANCH} 分支，带出去 {len(ci)} 个文件（只给三系统测试用）：")
            for name, _ in ci:
                print(f"  {name}")
            print("在快照里用这台电脑上的环境跑一遍 pytest……")
            ci_dir = prepare_snapshot(room, ci, who, version, source)
            green, said = rehearse(ci_dir)
            if green:
                print("快照里的 pytest 跑绿了。")
            else:
                # 真发版时发布包照发，只是这份快照不会推上去；检查到这里如实说，不假装拦住了发版。
                print("快照里的 pytest 没跑绿——真发版时发布包照发，但这部分测试不会推上去：")
                if said:
                    print(said)
            print("只检查不发（--check）。")
            return 0

        must(pub, "打版本标签", "tag", f"v{version}")
        branch = git(pub, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() or BRANCH
        push(pub, branch, f"v{version}", target)
        landed = git(pub, "rev-parse", "HEAD").stdout.strip()
        print(f"已发版 {version}：{len(files)} 个文件，公开仓库的提交 {landed[:7]}（来自后台仓库提交 {source[:7]}）。")
        print(f"接着把测试快照推到公开仓库的 {CI_BRANCH} 分支（三系统测试在那边跑）……")
        if send_test_snapshot(room, REPO, who, version, source, target):
            page = actions_page(target)
            print(f"测试快照也推上去了。三系统测试的结果看公开仓库的 Actions 页{f'：{page}' if page else ''}。")
            print("那里有这次 ci 分支的运行，就看三个系统各自绿没绿；那里没有这次运行，说明 GitHub 因为账号状态没跑起来——推是推上去了，测试没跑。")
    return 0


def main(argv: list[str] | None = None) -> int:
    """发版命令的入口：返回退出码。出了什么事都说清楚是哪一步、该怎么办，不甩 traceback。"""
    configure_stdio()
    args = parse(argv)
    try:
        return carry_out(args)
    except (ReleaseError, PackageError) as error:
        print(f"没有发版：{error}")
        return 1
    except GitTrouble as trouble:
        print(f"没有发版：git 没跑完（{trouble}）。")
        return 1
    except KeyboardInterrupt:
        print("\n没有发版。")
        return 1
    except OSError as error:
        print(f"没有发版：读写文件出了问题（{error}）。")
        return 1
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，也不把一大段 traceback 甩出来
        print(f"没有发版：出了没料到的错（{type(error).__name__}: {scrub(str(error), 300)}）。")
        return 1
