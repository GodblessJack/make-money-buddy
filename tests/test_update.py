"""更新提醒：查 GitHub 上有没有新提交、升级（拉取并重新链接）、每次新开对话时顺手查一次。

只测对外行为：运行命令之后会员的仓库变成什么样、听到什么。用一个本地的裸仓库当「GitHub」：
会员从它 clone，团队往它推新提交——不发真的网络请求。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest

from helpers import CAIFANG, CLAUDE_SKILLS, REPO_ROOT, RunResult, SampleSkill, XUANTI, add_installer, run_git, run_python, write_package

MANIFEST = Path(".claude-plugin") / "plugin.json"
LATCH = Path(".mmb") / "update-check"
DIAGNOSE_SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-zhenduan" / "scripts" / "diagnose.py"


def entry(rest: str = "") -> str:
    """这台测试机器上安装命令的写法：Windows 是 py，其它系统是 python3。"""
    return f"{'py' if sys.platform == 'win32' else 'python3'} install.py{f' {rest}' if rest else ''}"


class Site:
    """一个最小的发布现场：origin 是「GitHub」，seed 是团队的仓库，member 是会员手里的那一份。"""

    def __init__(self, folder: Path) -> None:
        self.origin = folder / "origin.git"
        run_git(folder, "init", "--bare", "-b", "main", str(self.origin))
        self.seed = folder / "团队的仓库"
        self.seed.mkdir()
        write_package(self.seed)
        add_installer(self.seed)
        run_git(self.seed, "init", "-b", "main")
        run_git(self.seed, "add", "-A")
        run_git(self.seed, "commit", "-m", "第一版")
        run_git(self.seed, "remote", "add", "origin", str(self.origin))
        run_git(self.seed, "push", "-q", "-u", "origin", "main")
        self.member = folder / "make-money-buddy"
        run_git(folder, "clone", "-q", str(self.origin), str(self.member))

    def install(self, *args: str) -> RunResult:
        return run_python(self.member / "install.py", *args, cwd=self.member)

    def session_start(self) -> RunResult:
        """模拟 AI 软件在新开对话时调用监工。"""
        return run_python(
            self.member / "install.py", "watch", "--event", "start", cwd=self.member, input_bytes=b'{"source": "startup"}'
        )

    def publish(self, version: str = "0.0.2", skills: Sequence[SampleSkill] | None = None) -> None:
        """团队发一个新版本：可以只改版本号，也可以换一批已发布的 skill。"""
        if skills is not None:
            write_package(self.seed, skills)
        manifest = self.seed / MANIFEST
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["version"] = version
        manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        run_git(self.seed, "add", "-A")
        run_git(self.seed, "commit", "-m", f"发 {version}")
        run_git(self.seed, "push", "-q", "origin", "main")

    def version(self) -> str:
        return str(json.loads((self.member / MANIFEST).read_text(encoding="utf-8"))["version"])

    def head(self) -> str:
        return run_git(self.member, "rev-parse", "HEAD").stdout.strip()


@pytest.fixture
def site(tmp_path: Path) -> Iterator[Site]:
    yield Site(tmp_path)


def test_只查不升_有新版本时如实说_会员的仓库一点没动(home: Path, site: Site) -> None:
    site.install()
    site.publish("0.0.2")
    head, manifest = site.head(), (site.member / MANIFEST).read_text(encoding="utf-8")

    result = site.install("update", "--check")

    assert result.code == 0, result.output
    assert "有新版本" in result.output and "0.0.1" in result.output, result.output  # 会员现在是哪一版
    assert entry("update") in result.output, result.output  # 说清怎么升
    assert site.head() == head and (site.member / MANIFEST).read_text(encoding="utf-8") == manifest


def test_已是最新时如实说(home: Path, site: Site) -> None:
    site.install()

    result = site.install("update", "--check")

    assert result.code == 0, result.output
    assert "已是最新" in result.output and "0.0.1" in result.output, result.output


def test_升级_把新版本拉下来_并且重新链接好(home: Path, site: Site) -> None:
    assert site.install().code == 0
    site.publish("0.0.2")

    result = site.install("update")

    assert result.code == 0, result.output
    assert "已升级" in result.output and "0.0.1" in result.output and "0.0.2" in result.output, result.output
    assert site.version() == "0.0.2"
    assert site.head() == run_git(site.seed, "rev-parse", "HEAD").stdout.strip()  # 跟 GitHub 上是同一个提交
    checked = site.install("check")
    assert checked.code == 0 and "全部正常" in checked.output, checked.output  # 升级完还是链接好的
    assert "已是最新" in site.install("update", "--check").output


def test_升级后按新版本的清单重新链接_新增的_skill_链上_下架的拆掉(home: Path, site: Site) -> None:
    """重新链接认的是升级之后的清单，不是升级之前读的那一份。"""
    (home / ".claude").mkdir()
    assert site.install().code == 0  # 装的是 mmb-caifang
    site.publish(skills=(CAIFANG, XUANTI))  # 新版本多了一个 skill

    added = site.install("update")

    assert added.code == 0, added.output
    assert sorted(path.name for path in (home / CLAUDE_SKILLS).iterdir()) == [CAIFANG.name, XUANTI.name]
    assert "2 个已发布 skill" in added.output, added.output
    assert "全部正常" in site.install("check").output

    shutil.rmtree(site.seed / CAIFANG.relative)  # 再下一个版本下架了一个 skill
    site.publish("0.0.3", skills=(XUANTI,))

    removed = site.install("update")

    assert removed.code == 0, removed.output
    assert [path.name for path in (home / CLAUDE_SKILLS).iterdir()] == [XUANTI.name]
    assert "找不到" not in removed.output and "Traceback" not in removed.output, removed.output
    assert "全部正常" in site.install("check").output


def test_会员改过文件_升级会把改动盖掉时_不升级_说清怎么办_改动还在(home: Path, site: Site) -> None:
    site.install()
    manifest = site.member / MANIFEST
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["description"] = "会员自己改的说明"
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    head = site.head()
    site.publish("0.0.2")

    result = site.install("update")

    assert result.code == 1, result.output
    assert "没有升级" in result.output and "本地改动" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert "会员自己改的说明" in manifest.read_text(encoding="utf-8")  # 会员的改动原样在
    assert site.head() == head and site.version() == "0.0.1"


def test_会员自己提交过_跟_GitHub_上对不上时_不升级_说清怎么办(home: Path, site: Site) -> None:
    site.install()
    readme = site.member / "README.md"
    readme.write_text("# 我自己改的\n", encoding="utf-8")
    run_git(site.member, "add", "-A")
    run_git(site.member, "commit", "-m", "会员自己的提交")
    head = site.head()
    site.publish("0.0.2")

    result = site.install("update")

    assert result.code == 1, result.output
    assert "没有升级" in result.output and "自己提交过" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    # 那条命令只发「安装时」记下的问题，报不了升级这件事：不能把会员往那儿指
    assert "feedback --install" not in result.output, result.output
    assert site.head() == head


def test_连不上_GitHub_时_只查与升级都如实说_不甩_traceback_什么都不动(home: Path, site: Site) -> None:
    site.install()
    run_git(site.member, "remote", "set-url", "origin", str(site.member.parent / "不存在的地址.git"))
    head = site.head()

    checked = site.install("update", "--check")
    upgraded = site.install("update")

    assert checked.code == 1 and upgraded.code == 1
    for result in (checked, upgraded):
        assert "连不上" in result.output, result.output
        assert "Traceback" not in result.output, result.output
    assert site.head() == head


@pytest.mark.skipif(sys.platform == "win32", reason="这个测试用一个 shell 脚本冒充卡住的 git")
def test_GitHub_一直不回话时_等一小会儿就放弃_不把会员卡住(
    home: Path, site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_git = shutil.which("git")
    assert real_git is not None
    fake = tmp_path / "冒充的git"
    fake.mkdir()
    (fake / "git").write_text(f'#!/bin/sh\ncase "$*" in *ls-remote*) sleep 120 ;; *) exec "{real_git}" "$@" ;; esac\n', encoding="utf-8")
    (fake / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    site.install()

    started = time.time()
    result = site.install("update", "--check")

    assert time.time() - started < 40, "不该等 git 那么久"
    assert result.code == 1, result.output
    assert "连不上" in result.output and "Traceback" not in result.output, result.output


@pytest.mark.skipif(sys.platform == "win32", reason="这个测试用一个 shell 脚本冒充中途出事的 git")
def test_拉取新版本的时候_git_出了事_不甩_traceback_如实说怎么办(
    home: Path, site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """查得到、拉到一半 git 却出了事（卡住被收掉、中途不见了）：也不能把 traceback 甩给会员。"""
    real_git = shutil.which("git")
    real_rm = shutil.which("rm")
    assert real_git is not None and real_rm is not None
    site.install()
    site.publish("0.0.2")
    fake = tmp_path / "半路的git"
    fake.mkdir()
    remove = f'"{real_rm}" -f "$0"'  # 路径上只剩这一个 git，rm 也得写全位置
    (fake / "git").write_text(f'#!/bin/sh\ncase "$*" in *ls-remote*) {remove} ;; esac\nexec "{real_git}" "$@"\n', encoding="utf-8")
    (fake / "git").chmod(0o755)
    monkeypatch.setenv("PATH", str(fake))  # 路径上只有这一个 git：问完 GitHub 它就没了

    result = site.install("update")

    assert result.code == 1, result.output
    assert "没有升级" in result.output and "Traceback" not in result.output, result.output
    assert site.version() == "0.0.1"


def test_不是用_git_管着的那一份_如实说没法自动升级(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    for result in (install("update", "--check"), install("update")):
        assert result.code == 1, result.output
        assert "不是用 git 管着的" in result.output and "Traceback" not in result.output, result.output


def test_这台电脑上找不到_git_时_照实说_不甩_traceback(
    home: Path, site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """说清是「找不到 git」，不能含糊地说成「这份 MMB 不是用 git 管着的」。"""
    site.install()
    empty = tmp_path / "空的"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    for result in (site.install("update", "--check"), site.install("update")):
        assert result.code == 1, result.output
        assert "没有 git" in result.output and "Traceback" not in result.output, result.output
        assert "不是用 git 管着的" not in result.output, result.output


def a_day_passes(home: Path) -> None:
    """把「上次查更新」的记录改成一天多以前：相当于过了一天。"""
    yesterday = time.time() - 24 * 3600 - 60
    os.utime(home / LATCH, (yesterday, yesterday))


def test_新开对话时顺手查一次_有新版本就提醒_AI_问会员要不要现在升级(home: Path, site: Site, gates_done: None) -> None:
    site.install()
    site.publish("0.0.2")

    result = site.session_start()

    assert result.code == 0, result.output
    assert "有新版本" in result.output and "要不要现在升级" in result.output, result.output
    # 会员同意之后 AI 运行的那一条：跟告诉会员的写法一样（在仓库目录下运行），说清仓库在哪。
    # 不把带绝对路径的整条命令塞给 AI：Windows 上没有 python3，路径里有空格时 AI 照抄容易跑不起来。
    assert entry("update") in result.output and str(site.member) in result.output, result.output
    assert str(site.member / "install.py") not in result.output, result.output
    assert site.version() == "0.0.1"  # 只是提醒：会员没同意就不升级

    a_day_passes(home)
    assert "有新版本" in site.session_start().output  # 会员这次没升：过了一天新开对话还会再提

    assert site.install("update").code == 0
    a_day_passes(home)
    assert site.session_start().output == ""  # 升过级了：什么都不说


def test_提示里的命令按平台写_Windows_上是_py(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from mmb import update

    repo = tmp_path / "repo"
    (repo / ".claude-plugin").mkdir(parents=True)
    (repo / ".claude-plugin" / "plugin.json").write_text('{"version": "0.0.1"}', encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "win32")

    assert "py install.py update" in update.say(update.Freshness(update.AVAILABLE), repo)
    assert "py install.py update" in update.no_upgrade(update.Freshness(update.UNREACHABLE, "连不上"), repo)
    note = update.note("0.0.1", repo)
    assert "py install.py update" in note and "python3" not in note


def test_一天最多查一次_手动运行不受这个限制(home: Path, site: Site, gates_done: None) -> None:
    site.install()
    site.session_start()  # 今天查过了（当时已是最新）
    site.publish("0.0.2")

    assert site.session_start().output == ""  # 同一天里不再查

    a_day_passes(home)

    assert "有新版本" in site.session_start().output  # 过了一天再查

    assert "有新版本" in site.install("update", "--check").output  # 会员自己运行：每次都查


def test_新开对话时连不上_GitHub_静默跳过_不挡会员(home: Path, site: Site, gates_done: None) -> None:
    site.install()
    run_git(site.member, "remote", "set-url", "origin", str(site.member.parent / "不存在的地址.git"))

    result = site.session_start()

    assert result.code == 0, result.output
    assert result.output == "", result.output


def test_没有监工的_AI_软件里_诊断开始干活时也顺手查一次更新_一天最多一次(home: Path, site: Site) -> None:
    """WorkBuddy、DeepSeek Harness 里没有监工：更新提醒靠 MMB 的功能自己，在开始干活时查。"""
    site.install()
    script = site.member / "skills" / "rukou" / "mmb-zhenduan" / "scripts" / "diagnose.py"
    script.parent.mkdir(parents=True)
    shutil.copy2(DIAGNOSE_SCRIPT, script)
    site.publish("0.0.2")

    first = run_python(script, cwd=site.member)
    again = run_python(script, cwd=site.member)

    assert first.code == 0, first.output
    assert "MMB 诊断用的本机记录" in first.output and "要不要现在升级" in first.output, first.output
    assert "Traceback" not in first.output, first.output
    assert "要不要现在升级" not in again.output, again.output  # 一天最多一次；诊断本身照常
    assert "MMB 诊断用的本机记录" in again.output, again.output
    assert site.version() == "0.0.1"  # 只是提醒：会员没同意就不升级


def test_新开对话时监工读不到输入_或输入不认识_也安静退出(home: Path, site: Site) -> None:
    site.install()
    site.publish("0.0.2")
    for raw in (b"", "不是 JSON".encode("utf-8"), b"{}"):
        result = run_python(site.member / "install.py", "watch", "--event", "start", cwd=site.member, input_bytes=raw)

        assert result.code == 0, (raw, result.output)
        assert "Traceback" not in result.output, (raw, result.output)
