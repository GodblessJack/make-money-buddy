"""测试辅助：造出「会员手里的仓库」，以及运行命令行入口的方式。

安装命令的测试一律走真实入口——在会员的 clone 里用子进程运行 `python3 install.py`，
不看内部实现，只看目录里出现了什么、退出码是几、输出了什么。
"""

from __future__ import annotations

import json
import os
import runpy
import shutil
import stat
import subprocess
import sys
import textwrap
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

# 真身仓库的根目录：测试从这里把安装器拷进「会员的 clone」。
REPO_ROOT = Path(__file__).resolve().parents[1]

# 11 个桶：前 8 个是职能桶（其中的 skill 随包发布），后 3 个是生命周期桶（不发布）。
# 这里写死，不从实现里导入——测试自己持有对规则的期望。
FUNCTION_BUCKETS = (
    "rukou",
    "xuanti",
    "chaijie",
    "xiegao",
    "zhizuo",
    "jianji",
    "fupan",
    "yunying",
)
LIFECYCLE_BUCKETS = ("in-progress", "personal", "deprecated")
ALL_BUCKETS = FUNCTION_BUCKETS + LIFECYCLE_BUCKETS

# 会员的 clone 里承载安装命令的文件与目录。
INSTALLER_FILES = ("install.py", "mmb")


@dataclass(frozen=True)
class SampleSkill:
    """夹具里的一个 skill。"""

    bucket: str
    name: str
    title: str  # SKILL.md 第一行的中文本名

    @property
    def relative(self) -> str:
        """仓库里指向它的相对路径，例如 skills/rukou/mmb-caifang。"""
        return f"skills/{self.bucket}/{self.name}"


CAIFANG = SampleSkill("rukou", "mmb-caifang", "采访")
XUANTI = SampleSkill("xuanti", "mmb-xuanti", "选题")

# 各宿主的 skills 目录（相对会员主目录）。
CLAUDE_SKILLS = Path(".claude") / "skills"
AGENTS_SKILLS = Path(".agents") / "skills"
WORKBUDDY_SKILLS = Path(".workbuddy") / "skills"


@dataclass(frozen=True)
class RunResult:
    """一次命令行运行的结果：退出码与合并后的输出。"""

    code: int
    output: str


def run_python(script: Path, *args: str, cwd: Path | None = None, input_bytes: bytes | None = None) -> RunResult:
    """用子进程运行一个 Python 脚本，返回退出码与输出。input_bytes 是递给它的标准输入（模拟宿主调用监工）。

    子进程统一离线（MMB_DEPS_OFFLINE=1）：依赖只探测不安装，测试绝不碰网络。
    """
    env = {**os.environ, "MMB_DEPS_OFFLINE": "1"}
    try:
        completed = subprocess.run(
            [sys.executable, str(script), *args],
            cwd=cwd,
            input=input_bytes,
            capture_output=True,
            env=env,
            timeout=180,
        )
    except subprocess.TimeoutExpired as error:
        # 挂死要立刻变成说得清的失败，不能让整套测试干等（服务起错端口就是这类）
        out = (error.stdout or b"").decode("utf-8", errors="replace") if isinstance(error.stdout, bytes) else str(error.stdout or "")
        err = (error.stderr or b"").decode("utf-8", errors="replace") if isinstance(error.stderr, bytes) else str(error.stderr or "")
        raise AssertionError(f"子进程超过 180 秒没结束：{script} {' '.join(args)}；已经输出：{out}{err}") from error
    output = completed.stdout.decode("utf-8", errors="replace") + completed.stderr.decode("utf-8", errors="replace")
    return RunResult(completed.returncode, output)


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """在 cwd 下运行一条 git 命令（带临时的提交身份）。"""
    return subprocess.run(
        ["git", "-c", "user.name=测试", "-c", "user.email=测试@example.com", *args],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def skill_md(skill: SampleSkill) -> str:
    """一份合规的 SKILL.md：有 name 与 description，正文第一行是中文本名，写清了更新提醒怎么处理。"""
    return (
        f"---\n"
        f"name: {skill.name}\n"
        f"description: {skill.title}：示例说明，写在这里是为了通过命名规范检查。\n"
        f"---\n\n"
        f"# {skill.title}\n\n"
        "正文。\n\n"
        "- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，"
        "收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。\n"
    )


def write_package(
    repo: Path,
    skills: Sequence[SampleSkill] = (CAIFANG,),
) -> None:
    """在 repo 下写出一个最小、合规的包骨架，并放入给定的 skill。

    可以重复调用：清单与 README 会被重写，已有的 skill 目录不会被删。
    """
    plugin_dir = repo / ".claude-plugin"
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "marketplace.json").write_text(
        json.dumps(
            {
                "name": "mmb-fixture",
                "owner": {"name": "夹具"},
                "description": "测试用的单插件市场",
                "plugins": [{"name": "mmb-fixture", "source": "./", "description": "测试用的包"}],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    promoted = [skill for skill in skills if skill.bucket in FUNCTION_BUCKETS]
    (plugin_dir / "plugin.json").write_text(
        json.dumps(
            {
                "name": "mmb-fixture",
                "version": "0.0.1",
                "description": "测试用的包",
                "author": {"name": "夹具"},
                "skills": [f"./{skill.relative}" for skill in promoted],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (repo / "AGENTS.md").write_text("# 测试包的约定\n\n真身约定文件。\n", encoding="utf-8")
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    readme = ["# 测试包\n", "\n", "## 已发布 skill\n", "\n"]
    readme += [f"- [{skill.name}]({skill.relative}/SKILL.md) — {skill.title}\n" for skill in promoted]
    (repo / "README.md").write_text("".join(readme), encoding="utf-8")

    for bucket in ALL_BUCKETS:
        bucket_dir = repo / "skills" / bucket
        bucket_dir.mkdir(parents=True, exist_ok=True)
        (bucket_dir / "README.md").write_text(f"# {bucket}\n\n桶说明。\n", encoding="utf-8")
    for skill in skills:
        skill_dir = repo / skill.relative
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(skill_md(skill), encoding="utf-8")


def add_installer(repo: Path) -> None:
    """把真身仓库里的安装器拷进会员的 clone。"""
    for name in INSTALLER_FILES:
        source = REPO_ROOT / name
        if not source.exists():
            raise AssertionError(f"真身仓库里还没有 {name}，安装命令不存在")
        target = repo / name
        if source.is_dir():
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
        else:
            shutil.copy2(source, target)


def remove_link(path: Path) -> None:
    """在测试里删掉一个链接本身（模拟会员或别的工具动了它）。"""
    if sys.platform == "win32":
        os.rmdir(path)  # Windows 上是目录符号链接或目录联接
    else:
        os.unlink(path)


def make_link(source: Path, target: Path) -> None:
    """在测试里造一个指向 source 的链接（Windows 上用目录联接，不需要额外权限）。"""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(source), str(target))
    else:
        os.symlink(source, target)


def is_junction(path: Path) -> bool:
    """path 是不是一个目录联接（不是符号链接）。只有 Windows 上才有，别的系统上一律 False。"""
    if sys.platform != "win32":
        return False
    return os.lstat(path).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT


# ---- 假的 lark-cli：测试里放在 PATH 上的一个真脚本，不是 mock；绝不调用这台电脑上真装着的那个 ----

# lark-cli 读一份不存在的文档时回的东西（照 lark-cli 1.0.98 的真实返回抄的）。
LARK_NOT_FOUND: dict[str, object] = {
    "ok": False,
    "identity": "user",
    "error": {
        "type": "api",
        "subtype": "unknown",
        "code": 3380002,
        "message": "Invalid document_id or document not found. Verify the document_id exists and accessible.",
        "log_id": "2026121300000000000000000000000",
        "troubleshooter": "排查建议查看(Troubleshooting suggestions): https://open.feishu.cn/search?keyword=3380002",
    },
}


def lark_ok(content: str, document_id: str, revision_id: int | str = 123) -> dict[str, object]:
    """lark-cli 读到一份文档时回的东西：正文、文档 ID、版本号（照真实返回的形状）。"""
    return {
        "ok": True,
        "identity": "user",
        "data": {"document": {"content": content, "document_id": document_id, "revision_id": revision_id}},
    }


# 假的 lark-cli 本体。它只认 MMB 该用的那一条命令——
#   lark-cli docs +fetch --doc <链接或 token> --doc-format markdown --as user
# 别的写法照真 CLI 的样子报用法错误。回什么看同目录的 replies.json（按 --doc 后面那一项找），
# 没登记过的照飞书的样子回「文档不存在」。环境变量 MMB_FAKE_LARK_MODE 摆出几种出事的情形：
# hang（一直不回话，回话前等 MMB_FAKE_LARK_HANG 秒，默认 300）、
# garbage（回 MMB_FAKE_LARK_SAYS 那段不是 JSON 的文字，退出码还是 0）、
# blank-stdout（标准输出只有空白，话写在错误输出里）、
# stderr（把说明写到错误输出，退出码不是 0）。
FAKE_LARK = """import json
import os
import pathlib
import sys
import time


def _emit(stream, text):
    # Windows GBK/cp1252 控制台下 print 中文会炸编码；直接按 UTF-8 写字节，MMB 那边也按 UTF-8 读。
    stream.buffer.write(text.encode("utf-8"))
    stream.buffer.flush()


def _out(text):
    _emit(sys.stdout, text)


def _err(text):
    _emit(sys.stderr, text)


NOT_FOUND = __NOT_FOUND__

here = pathlib.Path(__file__).resolve().parent
mode = os.environ.get("MMB_FAKE_LARK_MODE", "")
args = sys.argv[1:]
options = {"--doc": None, "--doc-format": None, "--as": None}
extra = []
if args[:2] == ["docs", "+fetch"]:
    rest = args[2:]
    while rest:
        if rest[0] in options and options[rest[0]] is None and len(rest) > 1:
            options[rest[0]] = rest[1]
            rest = rest[2:]
        else:
            extra.append(rest[0])
            rest = rest[1:]
if args[:2] != ["docs", "+fetch"] or extra or None in options.values():
    _err("Usage: lark-cli docs +fetch --doc <doc> --doc-format <format> --as <identity>\\n")
    raise SystemExit(2)
if options["--doc-format"] != "markdown" or options["--as"] != "user":
    _err("unsupported options\\n")
    raise SystemExit(2)
if mode == "hang":
    time.sleep(float(os.environ.get("MMB_FAKE_LARK_HANG", "300")))
book = here / "replies.json"
replies = json.loads(book.read_text(encoding="utf-8")) if book.is_file() else {}
reply = replies.get(options["--doc"], NOT_FOUND)
if mode == "garbage":
    _out(os.environ.get("MMB_FAKE_LARK_SAYS", "lark-cli 1.0.98\\nSomething went wrong. 请稍后重试。") + "\\n")
    raise SystemExit(0)
if mode == "blank-stdout":
    _out("\\n  \\n")
    _err(os.environ.get("MMB_FAKE_LARK_SAYS", "Something went wrong."))
    raise SystemExit(0)
text = json.dumps(reply, ensure_ascii=False)
if mode == "stderr":
    _err(text)
    raise SystemExit(1)
_out(text + "\\n")
"""


def fake_lark(folder: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """把假的 lark-cli 放进 PATH 的最前面（挡住这台电脑上真装着的那个），返回它所在的目录。

    POSIX 上是一个可执行脚本，Windows 上用 .bat 转给 python。
    """
    folder.mkdir(parents=True, exist_ok=True)
    script = FAKE_LARK.replace("__NOT_FOUND__", repr(LARK_NOT_FOUND))
    if sys.platform == "win32":
        (folder / "lark_cli.py").write_text(script, encoding="utf-8")
        (folder / "lark-cli.bat").write_text(
            f'@echo off\r\n"{sys.executable}" "%~dp0lark_cli.py" %*\r\n', encoding="utf-8"
        )
    else:
        entry = folder / "lark-cli"
        entry.write_text("#!/usr/bin/env python3\n" + script, encoding="utf-8")
        entry.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder) + os.pathsep + os.environ.get("PATH", ""))
    # 双保险：万一垫片里还有没走 _out/_err 的打印，子进程也按 UTF-8 出字。
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
    return folder


def write_lark_replies(folder: Path, replies: Mapping[str, object]) -> None:
    """假的 lark-cli 对各个 --doc 各回什么（登记在它的目录里的 replies.json）。"""
    (folder / "replies.json").write_text(json.dumps(replies, ensure_ascii=False), encoding="utf-8")


def lark_mode(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    """让假的 lark-cli 出一种事：hang / garbage / stderr。"""
    monkeypatch.setenv("MMB_FAKE_LARK_MODE", mode)


def no_lark(folder: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """让这次运行里找不到 lark-cli：PATH 只指向一个空目录（真装着的那个也一并挡在外面）。"""
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PATH", str(folder))
    return folder


def write_executable(path: Path, source: str) -> Path:
    """写出一个假的可执行命令（shebang 指向 Python），冒充 ffmpeg / ffprobe / node / npx。只在非 Windows 的测试里用。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env python3\n" + textwrap.dedent(source).lstrip("\n"), encoding="utf-8")
    path.chmod(0o755)
    return path


def c_locale_env(extra_path: Path | None = None) -> dict[str, str]:
    """模拟「系统代码页不是 UTF-8」的运行环境（Windows 的 cp936 就属于这一类）：在 Linux / macOS 上用 C locale。

    extra_path 会放在 PATH 最前面，让被测命令优先找到测试造的假工具。
    """
    env = dict(os.environ)
    env.update({"LC_ALL": "C", "LANG": "C", "LC_CTYPE": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0"})
    if extra_path is not None:
        env["PATH"] = str(extra_path) + os.pathsep + env.get("PATH", "")
    return env


def run_script(path: Path) -> dict[str, Any]:
    """用 runpy 取一个 skill 脚本里的纯函数；跑完把 sys.path / sys.modules 还原，不污染 pytest 进程。"""
    saved_path = list(sys.path)
    try:
        return runpy.run_path(str(path))
    finally:
        sys.path[:] = saved_path
        sys.modules.pop("kit", None)
