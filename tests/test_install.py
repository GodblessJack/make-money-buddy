"""安装命令的对外行为：会员在仓库里运行 python3 install.py 之后，各宿主目录里出现什么。"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import (
    AGENTS_SKILLS,
    CAIFANG,
    CLAUDE_SKILLS,
    WORKBUDDY_SKILLS,
    RunResult,
    add_installer,
    is_junction,
    make_link,
    remove_link,
    run_python,
    write_package,
)


def test_运行安装命令后_Claude_Code_的目录出现指向仓库里那个_skill_的链接(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    result = install()

    assert result.code == 0, result.output
    link = home / CLAUDE_SKILLS / CAIFANG.name
    assert os.path.samefile(link, package / CAIFANG.relative)


def test_Codex_与_DeepSeek_Harness_共用一个目录_WorkBuddy_另有自己的目录(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    result = install()

    assert result.code == 0, result.output
    for skills_dir in (AGENTS_SKILLS, WORKBUDDY_SKILLS):
        assert os.path.samefile(home / skills_dir / CAIFANG.name, package / CAIFANG.relative)


def test_链接是活的_仓库里更新的内容不用重新安装就能在宿主目录里看到(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    # 模拟 git pull 之后仓库里多了一个文件
    (package / CAIFANG.relative / "新参考.md").write_text("拉取之后才有的内容\n", encoding="utf-8")

    seen = home / CLAUDE_SKILLS / CAIFANG.name / "新参考.md"
    assert seen.read_text(encoding="utf-8") == "拉取之后才有的内容\n"


def test_重复运行不会报错_也不碰已经是最新的链接(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    link = home / CLAUDE_SKILLS / CAIFANG.name
    before = os.lstat(link)

    result = install()

    assert result.code == 0, result.output
    after = os.lstat(link)
    assert (after.st_ino, after.st_ctime_ns) == (before.st_ino, before.st_ctime_ns)
    assert os.path.samefile(link, package / CAIFANG.relative)


def test_会员目录里已有的真实目录不会被删_而是挪到备份处再建链接(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    existing = home / CLAUDE_SKILLS / CAIFANG.name
    existing.mkdir(parents=True)
    (existing / "我自己的笔记.md").write_text("会员自己的东西\n", encoding="utf-8")

    result = install()

    assert result.code == 0, result.output
    assert os.path.samefile(existing, package / CAIFANG.relative)
    backups = list((home / ".mmb-backup").rglob("我自己的笔记.md"))
    assert len(backups) == 1, result.output
    assert backups[0].read_text(encoding="utf-8") == "会员自己的东西\n"
    assert ".mmb-backup" in result.output


@pytest.mark.skipif(
    sys.platform == "win32" or getattr(os, "geteuid", lambda: 1)() == 0,
    reason="这台机器上没法用权限位挡住删除",
)
def test_旧链接换不掉时_说清楚_不崩_其余宿主照常链接(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    assert install().code == 0
    # 这个位置上是一个指向别处的旧链接，而且目录改不动了
    skills_dir = home / CLAUDE_SKILLS
    elsewhere = tmp_path / "搬家前的仓库"
    elsewhere.mkdir()
    remove_link(skills_dir / CAIFANG.name)
    make_link(elsewhere, skills_dir / CAIFANG.name)
    skills_dir.chmod(0o555)
    try:
        result = install()
    finally:
        skills_dir.chmod(0o755)

    assert result.code == 1, result.output
    assert "Traceback" not in result.output, result.output
    assert "Claude Code" in result.output and "mmb-caifang" in result.output, result.output
    assert "修复方法" in result.output, result.output
    assert os.path.samefile(home / AGENTS_SKILLS / CAIFANG.name, package / CAIFANG.relative)


def test_已有的真实目录挪不进备份处时_说清楚_不动会员的目录_其余宿主照常链接(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    existing = home / CLAUDE_SKILLS / CAIFANG.name
    existing.mkdir(parents=True)
    (existing / "我自己的笔记.md").write_text("会员自己的东西\n", encoding="utf-8")
    # 备份处被一个普通文件占着，目录挪不进去
    (home / ".mmb-backup").write_text("占位\n", encoding="utf-8")

    result = install()

    assert result.code == 1, result.output
    assert "Traceback" not in result.output, result.output
    assert "Claude Code" in result.output and "mmb-caifang" in result.output, result.output
    assert "修复方法" in result.output, result.output
    assert (existing / "我自己的笔记.md").read_text(encoding="utf-8") == "会员自己的东西\n"
    assert os.path.samefile(home / AGENTS_SKILLS / CAIFANG.name, package / CAIFANG.relative)


def test_指向别处的旧链接直接改指当前仓库_链接不是会员的数据_不进备份(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    # 会员以前在另一个目录装过，链接还指向那里
    old_repo = tmp_path / "旧仓库" / "make-money-buddy"
    old_repo.mkdir(parents=True)
    write_package(old_repo)
    add_installer(old_repo)
    assert run_python(old_repo / "install.py", cwd=old_repo).code == 0

    result = install()

    assert result.code == 0, result.output
    assert os.path.samefile(home / CLAUDE_SKILLS / CAIFANG.name, package / CAIFANG.relative)
    assert (old_repo / CAIFANG.relative).is_dir()  # 旧仓库里的东西没被碰
    assert not (home / ".mmb-backup").exists(), result.output


def test_下架的_skill_旧链接会被清掉_会员自己的真实目录不动(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    # 会员目录里另有一个自己建的真实目录，名字也像 MMB 的 skill
    mine = home / CLAUDE_SKILLS / "mmb-my-own"
    mine.mkdir()
    (mine / "SKILL.md").write_text("会员自己写的\n", encoding="utf-8")
    # 新版本里采访下架了：清单里不再有它，目录也挪走了
    write_package(package, ())
    shutil.rmtree(package / CAIFANG.relative)

    result = install()

    assert result.code == 0, result.output
    assert not os.path.lexists(home / CLAUDE_SKILLS / CAIFANG.name)
    assert (mine / "SKILL.md").read_text(encoding="utf-8") == "会员自己写的\n"


def test_某个宿主的目录建不出来时不崩_说清是哪个宿主和怎么修_其余宿主照常链接(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    blocked = home / CLAUDE_SKILLS
    blocked.parent.mkdir(parents=True)
    blocked.write_text("这个位置被一个普通文件占着\n", encoding="utf-8")

    result = install()

    assert result.code == 1
    assert "Claude Code" in result.output, result.output
    assert "修复方法" in result.output, result.output
    assert os.path.samefile(home / AGENTS_SKILLS / CAIFANG.name, package / CAIFANG.relative)


def test_清单里有但仓库里没有的_skill_不建悬空链接_并说明仓库可能不完整(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    shutil.rmtree(package / CAIFANG.relative)

    result = install()

    assert result.code == 1
    assert "mmb-caifang" in result.output, result.output
    assert "修复方法" in result.output, result.output
    assert not os.path.lexists(home / CLAUDE_SKILLS / CAIFANG.name)


def test_会员可以用_target_把某个宿主指到别的目录(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    custom = home / "我自己的位置" / "skills"

    result = install("--target", f"workbuddy={custom}")

    assert result.code == 0, result.output
    assert os.path.samefile(custom / CAIFANG.name, package / CAIFANG.relative)
    assert not (home / WORKBUDDY_SKILLS).exists()
    assert os.path.samefile(home / CLAUDE_SKILLS / CAIFANG.name, package / CAIFANG.relative)


def test_target_写了不认识的宿主名_直接说明有哪些可选(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    result = install("--target", "unknown-harness=/tmp/x")

    assert result.code == 2
    assert "claude-code" in result.output, result.output
    assert "workbuddy" in result.output, result.output
    assert not (home / CLAUDE_SKILLS).exists()


def test_清单文件读不出来时_说清原因和修复方法(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    (package / ".claude-plugin" / "plugin.json").unlink()

    result = install()

    assert result.code == 1
    assert "plugin.json" in result.output, result.output
    assert "修复方法" in result.output, result.output
    assert not (home / CLAUDE_SKILLS).exists()


def test_清单里出现看不懂的路径时_不链接_并说明该怎么写(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    manifest = package / ".claude-plugin" / "plugin.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["skills"] = ["../别的地方/mmb-caifang"]
    manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    result = install()

    assert result.code == 1
    assert "../别的地方/mmb-caifang" in result.output, result.output
    assert "修复方法" in result.output, result.output
    assert not (home / CLAUDE_SKILLS).exists()


def test_还没有已发布_skill_时如实说明_不沉默(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    write_package(package, ())
    shutil.rmtree(package / CAIFANG.relative)

    result = install()

    assert result.code == 0, result.output
    assert "还没有已发布的 skill" in result.output, result.output


def test_所有宿主的目录位置都核实过之后_安装不再提醒未核实(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """WorkBuddy 的路径这次由官方 FAQ 核实了；安装输出里不再有「未核实」的提醒。"""
    result = install()

    assert result.code == 0, result.output
    assert "未核实" not in result.output, result.output


# 让安装命令的那个进程建不了符号链接：解释器启动时会先加载 PYTHONPATH 里的这一份。
# 报错的样子照抄 Windows 没开开发者模式时系统的原话（WinError 1314）。
SITECUSTOMIZE_REFUSING_SYMLINK = """\
import os


def refuse(*args, **kwargs):
    raise OSError(1314, "客户端没有所需的特权。", None, 1314)


os.symlink = refuse
"""


@pytest.mark.skipif(
    sys.platform != "win32", reason="只有 Windows 上才有「建不了符号链接，改用目录联接」这回事"
)
def test_Windows_没开开发者模式建不了符号链接时_改用目录联接_安装自检卸载都照常(
    package: Path,
    home: Path,
    tmp_path: Path,
    install: Callable[..., RunResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """会员在 Windows 上多半没开开发者模式：系统不让建符号链接，安装命令要改用不需要权限的目录联接。"""
    spot = tmp_path / "没有符号链接"
    spot.mkdir()
    (spot / "sitecustomize.py").write_text(SITECUSTOMIZE_REFUSING_SYMLINK, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(spot))

    result = install()

    assert result.code == 0, result.output
    assert "修复方法" not in result.output, result.output
    places = [home / skills_dir / CAIFANG.name for skills_dir in (CLAUDE_SKILLS, AGENTS_SKILLS, WORKBUDDY_SKILLS)]
    for link in places:
        assert (link / "SKILL.md").read_bytes() == (package / CAIFANG.relative / "SKILL.md").read_bytes()
        # 装上的是目录联接，不是符号链接：符号链接被系统拒绝了，安装命令换用了目录联接
        assert is_junction(link), os.readlink(link)

    check = install("check")
    assert check.code == 0, check.output

    assert install("unlink").code == 0
    for link in places:
        assert not os.path.lexists(link), link
    assert (package / CAIFANG.relative / "SKILL.md").is_file()


def test_安装问题的回传提示按平台写_Windows_上是_py(monkeypatch: pytest.MonkeyPatch) -> None:
    from mmb import installer

    monkeypatch.setattr(sys, "platform", "win32")

    assert "py install.py feedback --install" in installer.send_install_problem()
